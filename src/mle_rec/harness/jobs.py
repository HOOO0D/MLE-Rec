"""Run one authorized worker stage and persist its verified measurements."""
from __future__ import annotations

import json

from .. import actions, verification as V
from ..schemas import Record, fingerprint, require
from . import budget


def _authorize(manager, r: Record, stage: str) -> str:
    confirmation_job = stage == "confirm" if manager.runtime else bool(r["trials"])
    gate = "G2" if stage == "verify" else ("G4" if confirmation_job else "G3")
    if gate == "G2":
        V.require_pass(r, "G0")
    else:
        V.require_pass(r, "G0", "G1", "G2")
        if gate == "G4":
            V.require_pass(r, "G3")
            if manager.runtime:
                from ..live_protocol import search_eligibility
                search_eligibility(manager.task, r, manager.champion())
    manager.check_inputs(r)
    if stage == "verify" and not r["iteration"] and actions.diagnostic_mode(manager.state):
        from ..observations import profile
        profile(manager, r)
    return gate


def run_job(manager, r: Record, stage: str) -> None:
    gate = _authorize(manager, r, stage)
    job = budget.reserve_worker(manager, r, stage)
    operation = {"verify": manager.adapter.verify, "train": manager.adapter.train,
                 "evaluate": manager.adapter.evaluate, "confirm": manager.adapter.evaluate}[stage]
    receipt = operation(job, r)
    directory = budget.settle_worker(manager, r, job, receipt, gate)
    if receipt["status"] != "OK":
        _raise_failure(manager, stage, gate, directory, receipt["status"])
    output = _read_output(manager, r, stage, gate, directory, job, receipt)
    resources = _resources(manager, r, gate, output)
    _record_result(manager, r, stage, gate, job, directory, output, resources, receipt["seconds"])


def _raise_failure(manager, stage, gate, directory, status):
    if status in ("TIMEOUT", "INTERRUPTED"):
        manager.state["reason"] = "worker " + status.lower()
    error = directory / "error.json"
    detail = f"{stage} {status}"
    info = {}
    if error.exists():
        info = json.loads(error.read_text(encoding="utf-8"))
        detail += f" {info['type']}: {info['message']}"
    key = stage
    if manager.runtime and stage == "verify":
        if status in ("TIMEOUT", "INTERRUPTED"):
            key = status.lower()
        elif info.get("probe_stage") in ("import", "initialization", "binding"):
            key = info["probe_stage"]
    raise V.GateError(gate, key, V.classify(gate, detail), detail)


def _read_output(manager, r, stage, gate, directory, job, receipt):
    manager.check_inputs(r)
    if manager.workspace.generated or manager.workspace.sampling:
        require(fingerprint(directory / "output.json") == receipt["output_sha256"],
                "worker output integrity")
    output = json.loads((directory / "output.json").read_text(encoding="utf-8"))
    if manager.runtime:
        from .. import worker_guard
        require(output.get("worker_guard") == worker_guard.VERSION, "worker guard integrity")
        budget.check_worker_time(manager, job, receipt["seconds"], gate)
    if manager.workspace.sampling:
        require(receipt["method_sha256"]==output["method_sha256"]==r["method_sha256"]
                and receipt["request_sha256"]==fingerprint(directory/"request.json"),
                "sampling receipt integrity")
        if stage=="verify":
            r["sampling_contrast"] = output["sampling_witness"]["contrast"]
        elif stage=="train":
            require(fingerprint(directory/"weights.pt")==receipt["weights_sha256"],
                    "training checkpoint integrity")
            r.setdefault("sampling_witnesses",{})[str(job["seed"])] = output["sampling_witness"]
    if manager.workspace.generated and stage != "verify":
        proof = output["score_witness"]
        proofs = r.setdefault("score_witnesses", {}).setdefault(str(job["seed"]), {})
        require(stage == "train" or proofs.get("train") == proof, "reconstruction integrity")
        proofs[stage] = proof
    if manager.workspace.policy.level == "L2":
        require(output.get("isolation", {}).get("blocked") is True, "isolation proof missing")
        r.setdefault("isolation", []).append(dict(stage=stage, seed=job["seed"], **output["isolation"]))
    if manager.task.collect_diagnostics and stage in ("train", "evaluate"):
        diag = r.setdefault("diagnostics", {}).setdefault(str(job["seed"]), {})
        diag.update(output.get("diagnostics", {}))
        path = directory / "diagnostics.json"
        if path.exists():
            key = "train_artifact" if stage == "train" else "eval_artifact"
            diag[key] = path.relative_to(manager.root).as_posix()
            diag[key+"_sha256"] = fingerprint(path)
        if stage == "train":
            diag["training_time"] = output["training_time"]
    return output


def _resources(manager, r, gate, output):
    report = r["verification"][gate]
    resources = manager.adapter.resources(output)
    r["parameters"] = resources.get("parameters", r["parameters"])
    peak = resources.get("peak_gpu_memory", 0)
    usage = report["resource_usage"]
    usage["peak_gpu_memory_mb"] = max(usage["peak_gpu_memory_mb"], peak)
    r["peak_gpu_memory"] = max(r["peak_gpu_memory"], peak)
    r["training_time"] += resources.get("training_time", 0)
    manager.policy.check_resources(r)
    if manager.budget.remaining()["seconds"] < 0:
        raise V.GateError(gate, "campaign_budget", V.RESOURCE, "campaign budget exceeded")
    return resources


def _record_result(manager, r, stage, gate, job, directory, output, resources, elapsed):
    if stage == "verify":
        V.verify_probe(r, output, elapsed)
        V.require_pass(r, "G1", "G2")
        manager.transition(r, "TRAINING")
    elif stage == "train":
        file = directory / "weights.pt"
        r.update(checkpoint=str(file), checkpoint_hash=fingerprint(file))
        if actions.diagnostic_mode(manager.state):
            from ..observations import bind
            bind(manager.state, r, job["seed"])
        V.check(r, gate, f"training_seed_{job['seed']}", V.PASS, resources)
        manager.transition(r, "EVALUATION")
    elif stage == "confirm":
        metrics = manager.evaluator.metrics(output)
        r["confirmation"].append(dict(seed=job["seed"], metrics=metrics))
        manager.db.save(manager.state, r, "confirmation_evaluated", seed=job["seed"])
    else:
        metrics = manager.evaluator.metrics(output)
        r["trials"].append(dict(seed=job["seed"], metrics=metrics,
                                checkpoint=r["checkpoint"], checkpoint_hash=r["checkpoint_hash"]))
        if actions.diagnostic_mode(manager.state):
            from ..observations import bind
            bind(manager.state, r, job["seed"])
        if gate == "G3":
            if manager.runtime:
                if len(r["trials"]) == len(manager.task.random_seeds):
                    from ..live_protocol import complete_search
                    complete_search(manager.task, r, manager.champion())
            else:
                V.preliminary(manager.task, r, manager.champion())
        manager.transition(r, "CONFIRMATION")
