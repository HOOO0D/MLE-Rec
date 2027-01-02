"""Bounded BPR score data. Also loaded by path in isolated torch workers."""
import hashlib
import json
import math
from types import MethodType

VERSION = "bpr-score-v1"
FILE = "score.json"
MODEL = "bpr_mf.py"
DOT = {"version": VERSION, "tree": ["sum", ["mul", "i", "u"]]}
LIMITS = dict(depth=7, nodes=21, abs_scalar=4, element_ops=160_000_000,
              tensor_bytes=768 * 2**20)


def check(ok, message):
    if not ok:
        raise ValueError(message)


def encode(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def sha(obj):
    return hashlib.sha256(encode(obj)).hexdigest()


def contract(parent):
    return dict(version=VERSION, parent=parent, limits=dict(LIMITS),
                cost="units=pairs*D*(nodes+4), ops/bytes per unit 8/48 train, 1/8 rank. "
                     "pairs=batch_size train, up to 64*items rank. Count scale constants as nodes.",
                inputs="float32 u,i: [B,D] pairs or [B,1,D],[B,N,D] catalog. Use both.",
                output="float32 [B] or [B,N]. Reduce last axis once at root.",
                grammar="JSON prefix arrays [op,...]. Root sum/mean(vector). Vector leaves u,i. "
                        "Unary tanh/square, binary add/sub/mul on vectors, scale(number,vector), "
                        "0 < abs(number) <= 4, number != 1.",
                change="One score.json / score / {version,tree} or bpr_mf.py / DIM (int 1..256) "
                       "or INIT_STD (0,1]. State risk in uncertainty. No code.")


def normalize(spec):
    check(type(spec) is dict and set(spec) == {"version", "tree"} and spec["version"] == VERSION,
          "invalid score version or fields")
    count = 0
    used = set()

    def visit(x, depth):
        nonlocal count
        count += 1
        check(depth <= LIMITS["depth"] and count <= LIMITS["nodes"], "score tree limit exceeded")
        if depth > 1 and x in ("u", "i"):
            used.add(x)
            return x
        check(type(x) is list and len(x) in (2, 3) and type(x[0]) is str, "invalid score node")
        op = x[0]
        if depth == 1:
            check(op in ("sum", "mean") and len(x) == 2, "expected scalar score reduction")
        elif op == "scale":
            check(len(x) == 3 and type(x[1]) in (float, int)
                  and 0 < abs(x[1]) <= LIMITS["abs_scalar"] and x[1] != 1, "invalid scale")
            count += 1
            return [op, float(x[1]), visit(x[2], depth+1)]
        elif op in ("add", "sub", "mul"):
            check(len(x) == 3, "invalid binary arity")
            a, b = (visit(v, depth+1) for v in x[1:])
            check(op != "sub" or a != b, "zero difference")
            return [op, a, b] if op == "sub" else [op, *sorted((a, b), key=encode)]
        else:
            check(op in ("square", "tanh") and len(x) == 2, "unknown operator or dimension")
        return [op, visit(x[1], depth+1)]

    tree = visit(spec["tree"], 1)
    check(used == {"u", "i"}, "both inputs required")
    return dict(version=VERSION, tree=tree), count


def bound(nodes, pairs, dim, training):
    # Worst case materializes each node at full broadcast size. Include both
    # branches of the margin, saved tensors, temporary buffers and backward.
    units = pairs * dim * (nodes + 4)
    check(1 <= dim <= 256 and pairs > 0 and
          units * (8 if training else 1) <= LIMITS["element_ops"] and
          units * 4 * (12 if training else 2) <= LIMITS["tensor_bytes"],
          "score resource limit exceeded")


def validate(spec, settings, config):
    canonical, nodes = normalize(spec)
    dim, std = settings["DIM"], settings["INIT_STD"]
    check(type(dim) is int and type(std) in (float, int) and 0 < std <= 1, "invalid BPR settings")
    bound(nodes, config["batch_size"], dim, True)
    bound(nodes, min(64, config["n_users"]) * config["n_items"], dim, False)
    return canonical


def unpack(checkpoint, binding):
    check(isinstance(checkpoint, dict) and set(checkpoint) == {"binding", "weights"}
          and encode(checkpoint["binding"]) == encode(binding), "checkpoint structure mismatch")
    return checkpoint["weights"]


def change_for(change, settings, parent, config):
    name, var, value = (change[k] for k in ("file", "variable", "value"))
    if (name, var) == (FILE, "score"):
        value = validate(value, settings, config)
        check(value != parent, "unchanged score")
    else:
        check(name == MODEL and var in ("DIM", "INIT_STD"), "forbidden BPR change")
        check(value != settings[var], "unchanged setting")
        validate(parent, dict(settings, **{var: value}), config)
        if var == "INIT_STD":
            value = float(value)
    return dict(file=name, variable=var, value=value)


def compile_score(spec):
    import torch
    spec, nodes = normalize(spec)

    def build(x):
        if x == "u":
            return lambda u, i: u
        if x == "i":
            return lambda u, i: i
        op = x[0]
        right = build(x[-1])
        if op == "scale":
            return lambda u, i: x[1] * right(u, i)
        if op in ("sum", "mean"):
            reduce = torch.sum if op == "sum" else torch.mean
            return lambda u, i: reduce(right(u, i), dim=-1)
        if op in ("tanh", "square"):
            unary = torch.tanh if op == "tanh" else torch.square
            return lambda u, i: unary(right(u, i))
        left = build(x[1])
        binary = {"mul": torch.mul, "add": torch.add, "sub": torch.sub}[op]
        return lambda u, i: binary(left(u, i), right(u, i))

    compute = build(spec["tree"])

    def score(u, i):
        check(u.dtype == i.dtype == torch.float32 and u.device.type == i.device.type == "cpu",
              "expected CPU float32")
        check((i.ndim == 2 and u.shape == i.shape) or
              (i.ndim == 3 and u.shape == (i.size(0), 1, i.size(2))), "invalid embedding shape")
        bound(nodes, math.prod(i.shape[:-1]), i.size(-1), torch.is_grad_enabled())
        result = compute(u, i)
        check(result.shape == i.shape[:-1] and result.dtype == torch.float32
              and torch.isfinite(result).all().item(), "invalid or non-finite scores")
        return result
    return score


def bind(model, spec):
    """Both BPRMF.forward and score_candidates dispatch through this one method."""
    compute = compile_score(spec)

    def score(self, users, items):
        return compute(self.user_embedding(users), self.item_embedding(items))

    model.score = MethodType(score, model)


def witness(model):
    import torch
    with torch.inference_mode():
        users = torch.arange(min(model.user_embedding.num_embeddings, 4))
        items = torch.arange(1, min(model.item_embedding.num_embeddings, 17)).expand(len(users), -1)
        return sha(model.score_candidates(users, None, items).tolist())
