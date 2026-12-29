"""Isolated source copies and a campaign-local Git object store."""
from __future__ import annotations

import ast
import json
import os
import subprocess
from pathlib import Path
from uuid import uuid4

from .schemas import Record, TaskSpec, fingerprint, number, require
from .mutation import FILE, MutationPolicy, PatchValidator
from . import sampling, scoring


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


def git_environment():
    """Repository snapshots are local operations. Do not pass provider or user settings."""
    keys = ("PATH", "SYSTEMROOT", "WINDIR", "TEMP", "TMP", "TMPDIR", "PATHEXT", "COMSPEC")
    return dict({k: os.environ[k] for k in keys if k in os.environ},
                GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull,
                GIT_TERMINAL_PROMPT="0", GIT_ALLOW_PROTOCOL="file")


class Workspace:
    def __init__(self, root: Path, task: TaskSpec):
        self.root, self.task = root, task
        self.files = [*task.allowed_modifications, *task.protected_files]
        self.policy = MutationPolicy.parse(task)
        self.generated = task.mutation_mode == scoring.VERSION
        self.sampling = task.mutation_mode == sampling.VERSION
        if self.sampling:
            self.files.append(sampling.FILE)
        if self.generated:
            self.files.append(scoring.FILE)
        if self.policy.level != "L0":
            self.files.append(FILE)

    def manifest(self, source: Path) -> dict[str, str]:
        result = {}
        for name in self.files:
            if name == sampling.FILE and self.sampling and source == Path(self.task.source_dir):
                result[name] = sampling.sha(sampling.artifact(sampling.DEFAULT))
                continue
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
        env = git_environment()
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
        if self.generated:
            if parent:
                self.check_change(experiment, parent)
            else:
                require(self.score_spec(base) == scoring.DOT, "expected dot baseline")
        source = self.root / experiment["experiment_id"] / uuid4().hex / "source"
        source.mkdir(parents=True)
        before = self.manifest(base)
        for name in self.files:
            target = source / name
            target.parent.mkdir(parents=True, exist_ok=True)
            content = (sampling.artifact(sampling.DEFAULT) if self.sampling and name == sampling.FILE and not parent
                       else (base / name).read_bytes())
            if name != scoring.FILE and not (self.sampling and name == sampling.FILE):
                compile(content, name, "exec")
            target.write_bytes(content)
        self.verify(source, before)
        if self.sampling and change and change["file"] == sampling.FILE:
            (source / sampling.FILE).write_bytes(sampling.artifact(self.method(experiment, parent)))
        elif self.generated and change and change["file"] == scoring.FILE:
            (source / scoring.FILE).write_bytes(scoring.encode(change["value"]) + b"\n")
        elif change and self.policy.level != "L0":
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
        result = dict(source=str(source), manifest=manifest, git_commit=commit,
                      code_diff=diff, changed_files=changed)
        if self.sampling:
            spec = self.method(experiment, parent)
            result.update(method=spec, method_sha256=sampling.method_hash(spec))
            if change and change["variable"] == "score":
                result["parent_score_spec"] = sampling.score_spec(parent["method"])
        if self.generated:
            spec = self.score_spec(source)
            result.update(score_spec=spec, score_sha256=scoring.sha(spec))
        return result

    def method(self, row, parent):
        if parent is None:
            require(not row["iteration"] and not row.get("change"), "expected sampling baseline")
            return sampling.DEFAULT.copy()
        sampling.verify_method(Path(parent["source"]),parent["method"],parent["method_sha256"])
        require(row["parent_commit"]==parent["git_commit"] and
                row["parent_method_sha256"]==parent["method_sha256"], "parent method integrity")
        from . import ablation
        require(row.get("research_space") == parent.get("research_space"), "parent research space drift")
        if row.get("research_space") == ablation.BPR_SPACE:
            change = row["change"]
            require(sampling.encode(row["structured_proposal"]["change"]) == sampling.encode(change),
                    "BPR change integrity")
            return ablation.transition(change, parent["method"], parent["numeric_settings"],
                                       parent["sampling_contrast"], self.task.training_config)
        expected = sampling.change_for(row["structured_proposal"]["change"],parent["method"])
        require(parent["sampling_contrast"] and sampling.encode(row["change"])==sampling.encode(expected),
                "sampling change integrity")
        return dict(version=sampling.VERSION, exponent=expected["value"])

    def check_method(self, row, parent):
        require(self.method(row,parent)==row["method"], "inherited method integrity")
        if (row.get("change") or {}).get("variable") == "score":
            require(row["parent_score_spec"] == sampling.score_spec(parent["method"]), "score parent drift")
        sampling.verify_method(Path(row["source"]),row["method"],row["method_sha256"])

    def score_spec(self, source):
        settings = self.structure(source)[scoring.MODEL]["editable"]
        raw = json.loads((source / scoring.FILE).read_bytes())
        return scoring.validate(raw, settings, self.task.training_config)

    def check_change(self, row, parent):
        base = Path(parent["source"])
        self.verify(base, parent["manifest"])
        spec = self.score_spec(base)
        require(row["parent_commit"] == parent["git_commit"] and spec == parent["score_spec"] == row["parent_score_spec"]
                and row["parent_score_sha256"] == parent["score_sha256"] == scoring.sha(spec),
                "parent score integrity")
        raw = row["structured_proposal"]
        require(scoring.sha(raw) == row["proposal_sha256"], "proposal integrity")
        settings = self.structure(base)[scoring.MODEL]["editable"]
        expected = scoring.change_for(raw["change"], settings, spec, self.task.training_config)
        require(scoring.encode(expected) == scoring.encode(row["change"]), "change integrity")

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
