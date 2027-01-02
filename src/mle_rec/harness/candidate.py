"""Enforce one submission, validate its provenance and enter G0 through G2."""
from __future__ import annotations

import hashlib
from pathlib import Path

from .. import actions, campaign, feedback, literature, scoring, sources, verification as V
from ..mutation import FILE, PatchValidator, digest, registered_patch
from ..novelty import novelty
from ..schemas import Record, dump, fingerprint, require, write


def check_inputs(manager, r: Record) -> None:
    try:
        require(manager.task.inputs() == manager.state["inputs"], "fixed inputs changed")
        for name, sha in manager.state.get("profile_files", {}).items():
            require(fingerprint(manager.root / name) == sha, "dataset profile changed")
        if r.get("source"):
            manager.workspace.verify(Path(r["source"]), r["manifest"])
            if manager.workspace.sampling:
                parent = manager.db.get(r["parent_iteration"]) if r["iteration"] else None
                manager.workspace.check_method(r, parent)
            if manager.workspace.generated:
                spec = manager.workspace.score_spec(Path(r["source"]))
                require(spec == r["score_spec"] and scoring.sha(spec) == r["score_sha256"],
                        "score integrity")
                if r["parent_iteration"] is not None:
                    manager.workspace.check_change(r, manager.db.get(r["parent_iteration"]))
    except (ValueError, OSError, KeyError) as exc:
        raise V.GateError("G0", "integrity", V.PROTOCOL, str(exc)) from exc


def submit(manager, r: Record) -> None:
    r["novelty"] = novelty(r, manager.db.history()[:-1])
    if manager.workspace.generated:
        r["proposal_sha256"] = scoring.sha(r["structured_proposal"])
    if manager.workspace.policy.level != "L0":
        r["hypothesis_id"] = digest(r["structured_proposal"])
    manager.transition(r, "CANDIDATE")


def snapshot(manager, r: Record, parent: Record | None) -> None:
    s, t = manager.state, manager.task
    if parent:
        if actions.enabled(s):
            actions.verify(manager,r,parent)
        if sources.enabled(s):
            literature.verify(r, manager.root)
        change = r["change"]
        if manager.workspace.sampling:
            manager.check_inputs(parent)
            require(not r.get("source") and not r["git_commit"] and s["active"]==r["iteration"]
                    and manager.db.get(r["iteration"])["phase"]=="CANDIDATE", "second submission forbidden")
            manager.workspace.method(r,parent)
        elif manager.workspace.generated:
            manager.check_inputs(parent)
            require(r["parent_iteration"] == s["champion"], "parent integrity")
            saved = manager.db.get(r["iteration"])
            require(not r["git_commit"] and not r.get("source")
                    and saved["phase"] == "CANDIDATE" and saved["iteration"] == s["active"]
                    and saved["proposal_sha256"] == r["proposal_sha256"],
                    "second submission forbidden")
            manager.workspace.check_change(r, parent)
        elif manager.workspace.policy.level != "L0":
            manager.check_inputs(parent)
            require(r["hypothesis_id"] == digest(r["structured_proposal"]), "hypothesis integrity")
            if manager.workspace.policy.level == "L2":
                require(r.get("operation_results") or manager.budget.remaining()["calls"] >= 2,
                        "patch and reflection budget exhausted")
                patch = campaign.invoke(manager,r,"repair_patch" if r["repairs"] else "generate_patch",
                    lambda: manager.agent.generate_patch(parent, r, manager.budget.remaining(), t.context_bytes))
            else:
                patch = registered_patch(parent, r)
            r.update(patch=patch, patch_hash=digest(patch))
            folder = manager.root / r["experiment_id"] / f"patch-{r['provider_calls']}"
            folder.mkdir(parents=True, exist_ok=True)
            write(folder / "proposed.json", dump(patch))
            original = (Path(parent["source"])/FILE).read_bytes()
            (folder/"original.py").write_bytes(original)
            r["artifact_paths"].append(str(folder))
            content = PatchValidator(manager.workspace.policy).apply(parent, r, patch)
            (folder/"candidate.py").write_bytes(content)
            write(folder/"applied.json", dump(patch))
            if manager.workspace.policy.level == "L2":
                r["change"] = dict(change, value=hashlib.sha256(content).hexdigest())
            r["novelty"] = novelty(r, manager.db.history()[:-1])
        elif (not isinstance(change["file"], str) or change["variable"] not in
                t.allowed_modifications.get(change["file"], [])):
            raise V.GateError("G0", "allowed_modifications", V.PROTOCOL,
                              "unauthorized file or assignment")
    else:
        require(manager.workspace.manifest(Path(t.source_dir)) == s["original"], "source changed")
    r.update(manager.workspace.snapshot(r, parent, r.get("change")))
    r["numeric_settings"] = {path: info["editable"] for path, info in
                             manager.adapter.structure(Path(r["source"])).items()}
    r["artifact_paths"].append(r["source"])
    manager.transition(r, "VERIFICATION")


def verify(manager, r: Record, parent: Record | None) -> None:
    s, t = manager.state, manager.task
    if parent and actions.enabled(s):
        actions.verify(manager,r,parent)
    if parent and sources.enabled(s):
        literature.verify(r, manager.root)
    V.protocol(t, s, r, parent, manager.workspace, manager.budget.remaining())
    if manager.runtime and parent:
        from ..live_protocol import mechanism_review
        r["verification"]["G1"]["mechanism_review"] = mechanism_review(r, parent)
    duplicate_kind = "DUPLICATE_EXPERIMENT" if manager.runtime else V.PERFORMANCE
    if parent and (manager.workspace.generated or manager.workspace.sampling) and novelty(r, manager.db.history()[:-1])["status"] == "EXACT":
        raise V.GateError("G1", "duplicate", duplicate_kind, "duplicate on same Champion")
    if parent and feedback.blocked(t, r, manager.db.history()[:-1]):
        raise V.GateError("G1", "repeated_direction", duplicate_kind,
                          "same failed change on the same Champion and task")
    manager.run_job(r, "verify")
