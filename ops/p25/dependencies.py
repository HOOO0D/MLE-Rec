"""P25.3 read-only import inventory for the P24b development package. No app imports."""
import argparse
import ast
from hashlib import sha256
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PIN = "0392384ea6bd3832b3e3dc9485bc068b46e8823f7217a54a15635b6b3bcdabba"
SNAPSHOT = "docs/p25/imports.json"


def read(name, expected=None):
    path = ROOT / name
    if path.resolve() != path or not path.is_relative_to(ROOT) or not path.is_file():
        raise ValueError("non-local or invalid input")
    raw = path.read_bytes()
    if expected and sha256(raw).hexdigest() != expected:
        raise ValueError("source drift: " + name)
    return raw


def imports(tree, names):
    """Yield target, line, scope. Include sibling imports used by standalone workers."""
    def walk(node, local=False):
        if isinstance(node, ast.Import):
            targets = [item.name for item in node.names]
        elif isinstance(node, ast.ImportFrom):
            if node.level > 1:
                raise ValueError("unexpected parent import")
            base = node.module or ""
            if node.level == 1:
                targets = [base] if base else [item.name for item in node.names]
                if not set(targets) <= names:
                    raise ValueError("unmapped local import")
            elif base == "mle_rec":
                targets = [a.name if a.name in names else "__init__" for a in node.names]
            else:
                targets = [base]
        else:
            local = local or isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
            for child in ast.iter_child_nodes(node):
                yield from walk(child, local)
            return
        for target in targets:
            name = target.removeprefix("mle_rec.").split(".")[0]
            if name == "mle_rec":
                name = "__init__"
            if name in names:
                yield name, node.lineno, "function" if local else "module"

    yield from walk(tree)


def cycles(graph):
    """Collect non-trivial strongly connected components by mutual reachability."""
    def reachable(start):
        seen, todo = set(), [start]
        while todo:
            current = todo.pop()
            if current not in seen:
                seen.add(current)
                todo.extend(graph[current] - seen)
        return seen

    paths = {m: reachable(m) for m in graph}
    groups = {tuple(sorted(n for n in paths[m] if m in paths[n])) for m in graph}
    return [list(g) for g in sorted(groups) if len(g) > 1]


def build():
    files = json.loads(read("docs/p25/p24b.json", PIN))["files"]
    paths = {Path(k).stem: k for k in files
             if Path(k).parent == Path("src/mle_rec") and k.endswith(".py")}
    base = ROOT / "src/mle_rec"
    if base.resolve() != base or {p.stem for p in base.glob("*.py")} != set(paths):
        raise ValueError("unexpected package inventory")
    graphs = {scope: {m: set() for m in paths} for scope in ("module", "all")}
    modules = {}
    for name, path in sorted(paths.items()):
        raw = read(path, files[path])
        refs = {}
        for target, line, scope in sorted(imports(ast.parse(raw), paths.keys())):
            graphs["all"][name].add(target)
            if scope == "module":
                graphs["module"][name].add(target)
            refs.setdefault(target, {}).setdefault(scope, []).append(line)
        modules[name] = dict(lines=len(raw.splitlines()), imports=refs)
    stats = {scope: dict(edges=sum(map(len, graph.values())), cycles=cycles(graph))
             for scope, graph in graphs.items()}
    return dict(pin=PIN, count=len(paths), graphs=stats, modules=modules)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="compare with the P25.3 inventory")
    args = parser.parse_args()
    result = build()
    if args.check:
        if json.loads(read(SNAPSHOT)) != result:
            raise SystemExit("import inventory drift")
        print("P25.3 verified", result["count"], result["graphs"])
    else:
        print(json.dumps(result, sort_keys=True, indent=2))
