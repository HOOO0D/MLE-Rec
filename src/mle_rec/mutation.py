"""Frozen capabilities for the SASRec tensor seams. AST validation never executes a patch."""
from __future__ import annotations

import ast
import hashlib
from dataclasses import dataclass
from pathlib import Path

from .schemas import Record, dump, require
from . import sampling, scoring

FILE = "components.py"
CONTRACTS = ["shape", "dtype", "causal", "padding"]
GATES = ["G0", "G1", "G2", "G3", "G4"]
VARIANTS = {
    "attention": {"temperature": "logits * 0.8", "bounded": "torch.tanh(logits)"},
    "ffn": {"gelu": "torch.nn.functional.gelu(hidden)", "silu": "torch.nn.functional.silu(hidden)"},
    "embedding": {"weak_position": "item + 0.5 * position"},
    "residual": {"scaled": "skip + 0.5 * branch"},
    "normalization": {"bounded": "torch.tanh(normalized)"},
}
FUNCTIONS = ("torch.relu", "torch.tanh", "torch.sigmoid", "torch.abs", "torch.square",
             "torch.nn.functional.gelu", "torch.nn.functional.silu", "torch.nn.functional.relu",
             "torch.nn.functional.softsign", "torch.nn.functional.leaky_relu")


def digest(value) -> str:
    return hashlib.sha256((value if isinstance(value,str) else dump(value)).encode()).hexdigest()


@dataclass(frozen=True)
class MutationPolicy:
    level: str = "L0"
    components: tuple[str, ...] = ()
    max_bytes: int = 2048
    allow_constructors: bool = False

    @classmethod
    def parse(cls, task):
        raw = task.mutation_policy
        if getattr(task, "mutation_mode", None) in (scoring.VERSION, sampling.VERSION):
            require(raw == {} and task.adapter == "torch" and task.backbone_name == "BPR-MF"
                    and task.training_config.get("model") == "bpr-mf"
                    and task.training_config.get("device") == "cpu"
                    and task.context_mode == "ENHANCED_CONTEXT"
                    and task.allowed_modifications == {scoring.MODEL: ["DIM", "INIT_STD"]}
                    and task.protected_files == ["amazon.py"], "invalid BPR generation contract")
            return cls()
        require(isinstance(raw, dict) and set(raw) <= {"level", "components", "max_bytes", "allow_constructors"},
                "invalid mutation policy")
        level = raw.get("level", "L0")
        require(level in ("L0", "L1", "L2") and task.mutation_mode == (
            "NUMERIC_ONLY" if level == "L0" else "CONTROLLED_CODE_EVOLUTION"), "unsupported mutation level")
        require(raw.get("allow_constructors", False) is False, "constructors disabled")
        if level == "L0":
            return cls()
        components = raw.get("components", list(VARIANTS))
        require(isinstance(components, list) and components and set(components) <= VARIANTS.keys(),
                "invalid components")
        size = raw.get("max_bytes", 2048)
        require(type(size) is int and 64 <= size <= 4096, "invalid patch size")
        require(task.adapter == "torch" and task.training_config.get("model") == "sasrec"
                and task.training_config.get("modular") is True and task.context_mode == "ENHANCED_CONTEXT"
                and set(task.allowed_modifications) == {"sasrec.py"}
                and set(task.protected_files) == {"amazon.py", "modular.py"},
                "invalid modular SASRec contract")
        if level == "L2":
            require(task.training_config["device"] == "cpu", "L2 requires isolated CPU")
        return cls(level, tuple(components), size)

    @property
    def backend(self):
        return "isolated_code_patch" if self.level == "L2" else "trusted_local_numeric"


@dataclass(frozen=True)
class StructuredPatch:
    mutation_type: str
    parent_commit: str
    hypothesis_id: str
    target_component: str
    edits: list[Record]
    preserved_contracts: list[str]
    expected_behavior: list[str]
    required_verification: list[str]
    risk_assessment: str

    @classmethod
    def parse(cls, data):
        require(isinstance(data, dict) and set(data) == set(cls.__annotations__), "invalid patch schema")
        p = cls(**data)
        require(p.mutation_type == "code_patch" and isinstance(p.edits, list) and len(p.edits) == 1
                and isinstance(p.edits[0], dict) and set(p.edits[0]) == {
                    "file", "symbol", "operation", "expected_source_hash", "replacement_source"},
                "forbidden edit scope")
        require(p.preserved_contracts == CONTRACTS and p.required_verification == GATES,
                "forbidden contract change")
        require(isinstance(p.risk_assessment, str) and p.risk_assessment.strip() and
                isinstance(p.expected_behavior, list) and p.expected_behavior and
                all(isinstance(x, str) and x.strip() for x in p.expected_behavior), "missing patch rationale")
        return p


def target(source: str, component: str):
    matches = [n for n in ast.parse(source).body if isinstance(n, ast.FunctionDef) and n.name == component]
    require(len(matches) == 1, "forbidden symbol")
    fn = matches[0]
    return fn, ast.get_source_segment(source, fn)


def patch_template(parent, plan):
    symbol = plan["change"]["variable"]
    code = (Path(parent["source"])/FILE).read_text(encoding="utf-8")
    _, original = target(code, symbol)
    return dict(mutation_type="code_patch", parent_commit=parent["git_commit"],
                hypothesis_id=plan["hypothesis_id"], target_component=symbol,
                edits=[dict(file=FILE, symbol=symbol, operation="replace_function",
                            expected_source_hash=digest(original), replacement_source=original)],
                preserved_contracts=CONTRACTS, required_verification=GATES,
                expected_behavior=[plan["modification_summary"]], risk_assessment="bounded tensor transformation")


def expression_contract(template: Record) -> Record:
    fn = ast.parse(template["edits"][0]["replacement_source"]).body[0]
    return dict(inputs=[a.arg for a in fn.args.args], binary=["+","-","*","/"],
                unary=list(FUNCTIONS), max_absolute_constant=32, max_depth=8, max_nodes=24)


def render_expression(tree, inputs: list[str]) -> str:
    """Compile a bounded JSON tree into a return expression, never evaluate it."""
    used = set()
    count = 0

    def render(node, depth):
        nonlocal count
        count += 1
        require(depth <= 8 and count <= 24, "expression tree too large")
        if type(node) in (float,int):
            require(abs(node) <= 32, "constant outside contract")
            return repr(node)
        if isinstance(node,str):
            require(node in inputs, "invalid input reference")
            used.add(node)
            return node
        require(isinstance(node,list) and node, "expected prefix expression")
        op = node[0]
        if op in FUNCTIONS:
            require(len(node)==2, "unary operator requires one tensor")
            return f"{op}({render(node[1],depth+1)})"
        require(op in ("+","-","*","/") and len(node)==3, "invalid binary operator")
        return f"({render(node[1],depth+1)} {op} {render(node[2],depth+1)})"

    result = render(tree,1)
    require(used == set(inputs), "missing input")
    return result


def registered_patch(parent, plan):
    patch = patch_template(parent, plan)
    edit = patch["edits"][0]
    variant = plan["change"]["value"]
    require(variant in VARIANTS[edit["symbol"]], "forbidden variant")
    signature = edit["replacement_source"].splitlines()[0]
    edit["replacement_source"] = signature + "\n    return " + VARIANTS[edit["symbol"]][variant]
    return patch


class PatchValidator:
    def __init__(self, policy: MutationPolicy):
        self.policy = policy

    def apply(self, parent, plan, raw):
        patch = StructuredPatch.parse(raw)
        sym = patch.target_component
        e = patch.edits[0]
        require(self.policy.level in ("L1", "L2") and patch.parent_commit == parent["git_commit"]
                and patch.hypothesis_id == plan["hypothesis_id"] and sym in self.policy.components
                and sym == plan["change"]["variable"] == e["symbol"] and e["file"] == FILE
                and e["operation"] == "replace_function", "forbidden patch binding")
        if self.policy.level == "L1":
            require(raw == registered_patch(parent, plan), "forbidden unregistered variant")
        source = (Path(parent["source"])/FILE).read_text(encoding="utf-8")
        before, text = target(source, sym)
        require(e["expected_source_hash"] == digest(text), "forbidden stale symbol")
        replacement = e["replacement_source"]
        require(isinstance(replacement, str) and len(replacement.encode()) <= self.policy.max_bytes
                and replacement.isascii() and "#" not in replacement, "forbidden patch size or directive")
        tree = ast.parse(replacement)
        require(len(tree.body) == 1 and isinstance(tree.body[0], ast.FunctionDef), "forbidden AST scope")
        after = tree.body[0]
        require(after.name == sym and not after.decorator_list and after.returns is None
                and not getattr(after, "type_params", ())
                and ast.dump(before.args) == ast.dump(after.args), "function signature mismatch")
        require(len(after.body) == 1 and isinstance(after.body[0], ast.Return), "forbidden function body")
        names = {a.arg for a in before.args.args}
        used = set()

        def expression(node):
            if isinstance(node, ast.Name) and node.id in names:
                used.add(node.id)
            elif isinstance(node, ast.Constant) and type(node.value) in (int,float) and abs(node.value) <= 32:
                return
            elif isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub):
                expression(node.operand)
            elif isinstance(node, ast.BinOp) and isinstance(node.op, (ast.Add,ast.Sub,ast.Mult,ast.Div)):
                expression(node.left)
                expression(node.right)
            elif (isinstance(node, ast.Call) and ast.unparse(node.func) in FUNCTIONS
                  and len(node.args) == 1 and not node.keywords):
                expression(node.args[0])
            else:
                raise ValueError("forbidden tensor expression")
        require(sum(1 for _ in ast.walk(tree)) <= 96, "forbidden AST size")
        expression(after.body[0].value)
        require(names == used, "input participation mismatch")
        require(ast.dump(before) != ast.dump(after), "unchanged implementation")
        # Canonicalize the single allowed function. No imports, trivia or new symbols survive.
        lines = source.splitlines(keepends=True)
        lines[before.lineno-1:before.end_lineno] = [ast.unparse(after)+"\n"]
        result = "".join(lines)
        compile(result, FILE, "exec")
        return result.encode("utf-8")
