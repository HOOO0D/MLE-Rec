"""Isolated source copies and a campaign-local Git object store."""
from __future__ import annotations

import ast
import os
import subprocess
from pathlib import Path
from uuid import uuid4

from .schemas import Record, TaskSpec, fingerprint, number, require
from .mutation import FILE, MutationPolicy, PatchValidator


def fields(code: str) -> dict[str, ast.expr]:
    nodes = {}
    for item in ast.parse(code).body:
        if isinstance(item, ast.Assign) and len(item.targets) == 1:
            target = item.targets[0]
        elif isinstance(item, ast.AnnAssign) and item.value is not None:
            target = item.target
        else:
            continue
        if isinstance(target, ast.Name):
            require(target.id not in nodes, "ambiguous module assignment")
            nodes[target.id] = item.value
    return nodes


def edit(code: bytes, name: str, value: float) -> bytes:
    node = fields(code.decode("utf-8")).get(name)
    require(node and node.lineno == node.end_lineno, "expected single-line assignment")
    old = ast.literal_eval(node)
    require(number(old) and number(value) and old != value, "expected changed finite literal")
    require(not isinstance(old, int) or type(value) is int, "integer field required")
    # CPython AST offsets are UTF-8 byte offsets.
    lines = code.splitlines(keepends=True)
    line = lines[node.lineno - 1]
    lines[node.lineno - 1] = line[:node.col_offset] + repr(value).encode() + line[node.end_col_offset:]
    result = b"".join(lines)
    compile(result, "<candidate>", "exec")
    return result


class Workspace:
    def __init__(self, root: Path, task: TaskSpec):
        self.root, self.task = root, task
        self.files = [*task.allowed_modifications, *task.protected_files]
        self.policy = MutationPolicy.parse(task)
        if self.policy.level != "L0":
            self.files.append(FILE)

    def manifest(self, source: Path) -> dict[str, str]:
        result = {}
        for name in self.files:
            path = source / name
            require(path.resolve() == path.absolute() and path.is_file(), "invalid source file")
            require(path.resolve() not in (Path(self.task.train_entrypoint),
                                           Path(self.task.evaluation_entrypoint)), "entrypoint overlap")
            result[name] = fingerprint(path)
        return result

    def verify(self, source: Path, manifest: Record) -> None:
        require(self.manifest(source) == manifest, "source integrity violation")
        require(all(not p.is_symlink() and (p.is_dir() or p.relative_to(source).as_posix()
                                            in self.files) for p in source.rglob("*")),
                "unexpected source content")

    def git(self, source: Path, *args: str) -> str:
        env = {k: v for k, v in os.environ.items() if not k.startswith(("GIT_", "MLE_REC_"))}
        env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull)
        command = ["git", "-c", "user.name=MLE-Rec", "-c", "user.email=harness@localhost",
                   "-c", "core.autocrlf=false", "--git-dir", str(self.root / "versions.git"),
                   "--work-tree", str(source), *args]
        proc = subprocess.run(command, cwd=source, env=env, capture_output=True, timeout=30)
        if proc.returncode:
            raise RuntimeError(proc.stderr.decode(errors="replace")[:500])
        return proc.stdout.decode("utf-8").rstrip("\n")

    def snapshot(self, experiment: Record, parent: Record | None, change: Record | None) -> Record:
        base = Path(self.task.source_dir) if not parent else Path(parent["source"])
        if parent:
            self.verify(base, parent["manifest"])
        source = self.root / experiment["experiment_id"] / uuid4().hex / "source"
        source.mkdir(parents=True)
        before = self.manifest(base)
        for name in self.files:
            target = source / name
            target.parent.mkdir(parents=True, exist_ok=True)
            content = (base / name).read_bytes()
            compile(content, name, "exec")
            target.write_bytes(content)
        self.verify(source, before)
        if change and self.policy.level != "L0":
            content = PatchValidator(self.policy).apply(parent, experiment, experiment["patch"])
            (source / FILE).write_bytes(content)
        elif change:
            name, variable = change["file"], change["variable"]
            require(variable in self.task.allowed_modifications.get(name, []), "forbidden edit")
            target = source / name
            target.write_bytes(edit(target.read_bytes(), variable, change["value"]))
        manifest = self.manifest(source)
        changed = [f for f in before if before[f] != manifest[f]]
        require(not parent or changed == [change["file"]], "invalid change set")
        if not parent:
            self.git(source, "init", "--quiet")
        self.git(source, "read-tree", "--empty")
        self.git(source, "add", "-f", "--", *self.files)
        tree = self.git(source, "write-tree")
        parents = ["-p", parent["git_commit"]] if parent else []
        commit = self.git(source, "commit-tree", tree, *parents, "-m", source.parent.name)
        self.git(source, "update-ref", "refs/heads/snapshot-" + source.parent.name, commit)
        diff = self.git(source, "diff", parent["git_commit"], commit) if parent else ""
        return dict(source=str(source), manifest=manifest, git_commit=commit,
                    code_diff=diff, changed_files=changed)

    def structure(self, source: Path) -> Record:
        result = {}
        for key, names in self.task.allowed_modifications.items():
            code = (source / key).read_text(encoding="utf-8")
            variables = fields(code)
            values = {n: ast.literal_eval(variables[n]) for n in names}
            require(all(number(v) for v in values.values()), "numeric assignment required")
            result[key] = {"source": code, "editable": values}
        if self.policy.level != "L0":
            return {FILE: {"source": (source/FILE).read_text(encoding="utf-8"),
                           "editable": dict.fromkeys(self.policy.components)}}
        return result
