"""Deterministic gate reports and failure routing. No provider dependency."""
from __future__ import annotations

import hashlib
import time
from dataclasses import asdict
from pathlib import Path
from statistics import fmean

from .schemas import Record, TaskSpec, dump
from .workspace import Workspace, edit
from .mutation import FILE, PatchValidator, digest
from . import scoring

PASS, FAIL, NV = "PASS", "FAIL", "NOT_VERIFIABLE"
PROTOCOL = "PROTOCOL_FAILURE"
SEMANTIC = "SEMANTIC_FAILURE"
EXECUTION = "EXECUTION_FAILURE"
TRAINING = "TRAINING_FAILURE"
PERFORMANCE = "PERFORMANCE_FAILURE"
RESOURCE = "RESOURCE_FAILURE"
INFRA = "INFRASTRUCTURE_FAILURE"


class GateError(RuntimeError):
    def __init__(self, gate: str, key: str, kind: str, message: str):
        super().__init__(message)
        self.gate, self.key, self.kind = gate, key, kind


def reports(eid: str) -> Record:
    return {g: dict(gate_id=g, experiment_id=eid, status=NV, checks={}, failed_checks=[],
                    evidence={}, error_message="not reached", execution_time=0.0,
                    resource_usage={"worker_seconds": 0.0, "peak_gpu_memory_mb": 0.0})
            for g in ("G0", "G1", "G2", "G3", "G4")}


def check(r: Record, gate: str, key: str, status: str, detail) -> None:
    report = r["verification"][gate]
    report["checks"][key] = status
    report["evidence"][key] = detail
    if status == FAIL:
        if key not in report["failed_checks"]:
            report["failed_checks"].append(key)
        report.update(status=FAIL, error_message=str(detail))
    elif report["status"] == NV:
        report["error_message"] = "incomplete"


def finish(r: Record, gate: str) -> None:
    report = r["verification"][gate]
    if report["failed_checks"] or PASS not in report["checks"].values():
        raise GateError(gate, "completion", PROTOCOL, "no successful mandatory checks")
    report.update(status=PASS, error_message="")


def require_pass(r: Record, *gates: str) -> None:
    for gate in gates:
        if r["verification"][gate]["status"] != PASS:
            raise GateError(gate, "enforcement", PROTOCOL, f"{gate} approval missing")


def classify(gate: str, detail: str) -> str:
    text = detail.lower()
    if any(word in text for word in ("outofmemory", "out of memory", "memoryerror", "oom",
                                     "timeout", "budget", "limit exceeded", "gpu_memory")):
        return RESOURCE
    if any(word in text for word in ("no space left", "filenotfound", "permissionerror",
                                     "interrupted", "modulenotfound", "oserror")):
        return INFRA
    if any(word in text for word in ("nan", "inf check", "non-finite", "finite scalar")):
        return EXECUTION if gate in ("G1", "G2") else TRAINING
    return {"G0": PROTOCOL, "G1": SEMANTIC, "G2": EXECUTION,
            "G3": TRAINING, "G4": TRAINING}[gate]


def protocol(t: TaskSpec, s: Record, r: Record, parent: Record | None,
             workspace: Workspace, remaining: Record) -> None:
    start = time.perf_counter()
    key = "task"
    try:
        TaskSpec(**asdict(t))
        contract = hashlib.sha256(dump([s["inputs"], asdict(t), s["environment"]]).encode()).hexdigest()
        if contract != s["protocol_hash"] or contract != r["protocol_hash"]:
            raise ValueError("task or protocol hash mismatch")
        check(r, "G0", key, PASS, contract)
        if workspace.policy.level != "L0":
            key = "mutation_policy"
            frozen = (workspace.root/"mutation_policy.json").read_text(encoding="utf-8")
            if frozen != dump(asdict(workspace.policy)):
                raise ValueError("mutation policy changed")
            check(r, "G0", key, PASS, digest(frozen))
        key = "parent"
        source = Path(r["source"])
        if parent:
            if (r["parent_experiment_id"] != parent["experiment_id"] or
                    r["parent_commit"] != parent["git_commit"] or
                    parent["protocol_hash"] != contract or parent["iteration"] != s["champion"] or
                    workspace.git(source, "rev-parse", r["git_commit"] + "^") != parent["git_commit"]):
                raise ValueError("wrong Champion or parent commit")
            workspace.verify(Path(parent["source"]), parent["manifest"])
        elif r["iteration"] or r["parent_commit"] or r["parent_experiment_id"]:
            raise ValueError("missing parent")
        check(r, "G0", key, PASS, r["parent_commit"] or "original")
        key = "protected_files"
        actual = workspace.manifest(source)
        if any(actual[p] != s["original"][p] for p in t.protected_files):
            raise ValueError("protected file changed")
        check(r, "G0", key, PASS, t.protected_files)
        key = "authorized_diff"
        workspace.verify(source, r["manifest"])
        expected = dict(parent["manifest"] if parent else s["original"])
        if workspace.sampling:
            from . import sampling
            workspace.check_method(r, parent)
            check(r, "G0", "sampling_method", PASS, r["method_sha256"])
        if workspace.generated:
            spec = workspace.score_spec(source)
            if spec != r["score_spec"] or scoring.sha(spec) != r["score_sha256"]:
                raise ValueError("score integrity")
            check(r, "G0", "score_sha256", PASS, r["score_sha256"])
            if parent:
                workspace.check_change(r, parent)
        if parent:
            change = r["change"]
            path, var = change["file"], change["variable"]
            if r["changed_files"] != [path]:
                raise ValueError("edit outside whitelist")
            if workspace.sampling and path == sampling.FILE:
                data = sampling.artifact(r["method"])
            elif workspace.generated and path == scoring.FILE:
                data = scoring.encode(change["value"]) + b"\n"
            elif workspace.policy.level != "L0":
                if (path != FILE or digest(r["patch"]) != r["patch_hash"]
                        or digest(r["structured_proposal"]) != r["hypothesis_id"]
                        or r["structured_proposal"]["change"]["variable"] != var):
                    raise ValueError("patch integrity mismatch")
                data = PatchValidator(workspace.policy).apply(parent, r, r["patch"])
                check(r, "G0", "patch_hash", PASS, r["patch_hash"])
            else:
                if var not in t.allowed_modifications.get(path, []):
                    raise ValueError("edit outside whitelist")
                data = edit((Path(parent["source"]) / path).read_bytes(), var, change["value"])
            expected[path] = hashlib.sha256(data).hexdigest()
        if actual != expected:
            raise ValueError("source differs from reconstructed patch")
        workspace.git(source, "diff", "--exit-code", r["git_commit"], "--", *workspace.files)
        check(r, "G0", key, PASS, actual)
        if workspace.policy.level != "L0":
            key = "execution_backend"
            if workspace.policy.level == "L2" and not s.get("isolation_proof"):
                raise ValueError("isolation unavailable")
            check(r, "G0", key, PASS, workspace.policy.backend)
        key = "dataset_split_evaluator"
        if t.inputs() != s["inputs"]:
            raise ValueError("fixed inputs changed")
        check(r, "G0", "entrypoint_hashes", PASS, [s["inputs"][t.train_entrypoint],
                                                  s["inputs"][t.evaluation_entrypoint]])
        if t.adapter == "mock":
            check(r, "G0", "dataset_split", NV, "no training or validation dataset in scalar fixture")
        else:
            check(r, "G0", "dataset_split", PASS, [s["inputs"][t.dataset_path],
                                                   s["inputs"][t.validation_path]])
        if t.confirmation_path:
            check(r, "G0", "confirmation_hash", PASS, s["inputs"][t.confirmation_path])
        key = "budget"
        jobs = 3 + int(bool(t.confirmation_path)) if not parent else 3
        available = min(remaining["seconds"], t.gpu_budget["experiment_seconds"] - r["gpu_seconds"])
        if (available < jobs * t.minimum_job_seconds or remaining["iterations"] < 0 or
                (parent and remaining["calls"] < 1)):
            raise GateError("G0", key, RESOURCE, "insufficient budget for initial verification and trial")
        check(r, "G0", key, PASS, dict(remaining, available=available, minimum=jobs*t.minimum_job_seconds))
        finish(r, "G0")
        if parent and (s.get("study") or {}).get("comparison", {}).get("runtime", {}).get("intent_protocol"):
            from .decision import intent
            try:
                from .schemas import require
                require(r.get("intent_protocol") == intent.VERSION, "intervention protocol drift")
                r["candidate_binding"] = intent.candidate(r, parent)
            except (KeyError, TypeError, ValueError) as exc:
                raise GateError("G1", "intent", "RESEARCH_DESIGN_ERROR", "intervention mismatch") from exc
            check(r, "G1", "intent", PASS, r["candidate_binding"])
        check(r, "G1", "structured_plan", PASS, r.get("change", "baseline"))
    except GateError:
        raise
    except Exception as exc:
        raise GateError("G0", key, PROTOCOL, str(exc)[:400]) from exc
    finally:
        r["verification"]["G0"]["execution_time"] += time.perf_counter() - start


def verify_probe(r: Record, output: Record, elapsed: float) -> None:
    times = output["durations"]
    # The shared job is provisionally charged to G2 until diagnostics are available.
    # Reallocate before validating G1 so a short-circuit leaves G2 at zero.
    g2 = r["verification"]["G2"]
    g2["execution_time"] = 0.0
    g2["resource_usage"].update(worker_seconds=0.0, peak_gpu_memory_mb=0.0)
    for gate in ("G1", "G2"):
        report = r["verification"][gate]
        report["execution_time"] = times.get(gate, 0)
        fraction = times.get(gate, 0) / (sum(times.values()) or 1)
        report["resource_usage"].update(worker_seconds=elapsed*fraction,
                                        peak_gpu_memory_mb=output["peak_gpu_memory"])
        for key, (status, detail) in output["diagnostics"][gate].items():
            check(r, gate, key, status, detail)
            if status == FAIL:
                raise GateError(gate, key, classify(gate, key + " " + detail), detail)
            if status == NV and key == "verification_batch":
                report["error_message"] = detail
                raise GateError(gate, key, SEMANTIC, detail)
        finish(r, gate)


def paired(t: TaskSpec, rows: list, parent_rows: list) -> list[float]:
    if [x["seed"] for x in rows] != [x["seed"] for x in parent_rows]:
        raise GateError("G4", "seed_pairing", PROTOCOL, "unpaired seeds")
    sign = 1 if t.metric_direction == "maximize" else -1
    return [sign*(a["metrics"][t.primary_metric] - b["metrics"][t.primary_metric])
            for a, b in zip(rows, parent_rows, strict=True)]


def preliminary(t: TaskSpec, r: Record, parent: Record | None) -> None:
    first = r["trials"][0]
    r["primary_metric"] = first["metrics"][t.primary_metric]
    r["secondary_metrics"] = {k: first["metrics"][k] for k in t.secondary_metrics}
    check(r, "G3", "validation", PASS, first["metrics"])
    check(r, "G3", "training_diagnostics", PASS, dict(seconds=r["training_time"],
          parameters=r["parameters"], peak_gpu_memory_mb=r["peak_gpu_memory"],
          checkpoint_hash=first["checkpoint_hash"]))
    epochs = r.get("diagnostics", {}).get(str(first["seed"]), {}).get("training_diagnostics", {}).get("epochs")
    if epochs:
        valid = all(row["epoch"] == i and isinstance(row.get("training_loss"), (int, float))
                    and row["nonfinite_loss_count"] == 0 for i, row in enumerate(epochs, 1))
        check(r, "G3", "epoch_loss_curve", PASS if valid else NV,
              "epoch log available, no convergence claim" if valid else "incomplete trace")
    else:
        check(r, "G3", "epoch_loss_curve", NV, "entrypoint does not supply trusted per-epoch telemetry")
    if parent:
        delta = paired(t, [first], parent["trials"][:1])[0]
        r["delta"] = delta
        if delta <= 0 or delta < t.min_delta:
            raise GateError("G3", "minimum_improvement", PERFORMANCE,
                            f"first-seed delta {delta:g} insufficient")
        check(r, "G3", "minimum_improvement", PASS, delta)
    finish(r, "G3")


def confirmation(t: TaskSpec, r: Record, parent: Record | None, decision: str) -> None:
    gate = "G4"
    multi = len(t.random_seeds) > 1
    label = "separate confirmation validation" if t.confirmation_path else (
        "random-seed stability only" if multi else "no confirmation evidence")
    r["confirmation_scope"] = label
    check(r, gate, "resource_review", PASS, {k: r[k] for k in
          ("parameters", "training_time", "peak_gpu_memory", "gpu_seconds")})
    if not parent:
        check(r, gate, "reference_trials", PASS, t.random_seeds)
    if multi:
        deltas = paired(t, r["trials"][1:], parent["trials"][1:]) if parent else []
        if parent and (fmean(deltas) <= 0 or fmean(deltas) < t.min_delta or decision != "PROMOTED"):
            raise GateError(gate, "paired_seeds", PERFORMANCE, f"insufficient replication {deltas}")
        check(r, gate, "paired_seeds", PASS, dict(seeds=t.random_seeds[1:], deltas=deltas))
    else:
        check(r, gate, "paired_seeds", NV, "no additional seed")
    if t.confirmation_path:
        if [v["seed"] for v in r["confirmation"]] != t.random_seeds:
            raise GateError(gate, "confirmation_split", PROTOCOL, "incomplete split evaluation")
        deltas = paired(t, r["confirmation"], parent["confirmation"]) if parent else []
        if parent and (fmean(deltas) <= 0 or fmean(deltas) < t.min_delta or
                       sum(x > 0 for x in deltas) < t.min_seed_wins):
            raise GateError(gate, "confirmation_split", PERFORMANCE, f"confirmation delta {deltas}")
        check(r, gate, "confirmation_split", PASS, dict(deltas=deltas, scope=label))
        check(r, gate, "sample_disjointness", NV, "distinct file hash cannot prove sample disjointness")
    else:
        check(r, gate, "confirmation_split", NV, label)
    if not multi and not t.confirmation_path:
        r["verification"][gate]["error_message"] = label
        if parent:
            raise GateError(gate, "confirmation_required", PERFORMANCE, label)
        return
    finish(r, gate)
