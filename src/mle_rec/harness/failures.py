"""Classify gate failures, reconcile outstanding jobs and enforce repair limits."""
from __future__ import annotations

import subprocess

from .. import actions, feedback, verification as V
from ..agent import ProviderUnavailable
from ..schemas import Record
from .budget import invalidate_worker


def handle_error(manager, r: Record, error: Exception) -> None:
    phase = r["phase"]
    if isinstance(error, ProviderUnavailable):
        needed = (3 if manager.workspace.policy.level == "L2" else 2) if phase == "PROPOSAL" else (
            2 if phase == "CANDIDATE" else 1)
        if manager.budget.remaining()["calls"] >= needed:
            manager.state.update(status="PAUSED", provider_error=str(error))
            manager.db.save(manager.state, r, "provider_unavailable", diagnostic=str(error))
            raise error
    if phase not in ("PROPOSAL", "CANDIDATE", "VERIFICATION", "TRAINING",
                     "EVALUATION", "CONFIRMATION", "PROMOTION"):
        raise error
    gate = {"PROPOSAL": "G1", "CANDIDATE": "G1", "VERIFICATION": "G2",
            "CONFIRMATION": "G4", "PROMOTION": "G4"}.get(phase, "G4" if r["trials"] else "G3")
    if manager.runtime and phase in ("TRAINING", "EVALUATION"):
        gate = "G3"
    reason = str(error)[:400] or type(error).__name__
    if not isinstance(error, V.GateError):
        kind = V.classify(gate, reason)
        if reason.startswith(("API_FAILURE", "INVALID_RESPONSE")):
            kind = reason.split()[0]
        if "budget exhausted" in reason:
            kind = V.RESOURCE
        if isinstance(error, (OSError, subprocess.SubprocessError, ProviderUnavailable)):
            kind = V.INFRA
        if any(word in reason for word in ("integrity", "source changed", "checkpoint changed",
                                            "spec changed", "incomparable", "forbidden")):
            gate, kind = "G0", V.PROTOCOL
        error = V.GateError(gate, phase.lower(), kind, reason)
    if r["job"] and error.kind != V.PROTOCOL:
        manager.state.update(status="PAUSED", reason="unresolved job, resume to reconcile")
        manager.db.save(manager.state, r, "pending_receipt", diagnostic=reason)
        raise error
    if r["job"]:
        invalidate_worker(manager, r)
    report = r["verification"][error.gate]
    if error.key not in ("verification_batch", "confirmation_required") or (
            report["status"] != V.NV):
        V.check(r, error.gate, error.key, V.FAIL, reason)
    report["failure_type"] = error.kind
    if manager.runtime and phase == "VERIFICATION" and error.gate in ("G1", "G2"):
        from ..egress import probe_diagnostic
        report["diagnostic"] = probe_diagnostic(error.gate, error.key, error.kind)
    feedback.record_failure(manager.task, r, manager.db.history()[:-1], error)
    r.update(failure_type=error.kind, failed_stage=phase, reason=reason)
    if error.kind == V.PROTOCOL:
        manager.state["reason"] = "protocol violation"
        r["security_event"] = dict(check=error.key, detail=reason)
    elif error.kind in (V.PERFORMANCE, "DUPLICATE_EXPERIMENT"):
        r.update(execution_status="SUCCESS" if r["trials"] else "SKIPPED",
                 promotion_status="REJECTED")
        manager.transition(r, "REJECTED")
        return
    elif (error.kind in (V.EXECUTION, V.SEMANTIC) and r["iteration"]
          and (not actions.enabled(manager.state) or manager.workspace.policy.level=="L2"
               and r.get("submission") and not r.get("git_commit"))
          and not (manager.workspace.generated and r.get("proposal_sha256"))
          and not manager.workspace.sampling
          and phase in ("PROPOSAL", "CANDIDATE", "VERIFICATION")
          and not manager.state["reason"] and manager.budget.remaining()["calls"] >= 2):
        if (r["repairs"] < manager.task.max_repairs and (manager.workspace.policy.level == "L0" or
                (manager.workspace.policy.level == "L2" and r.get("hypothesis_id")))):
            r.setdefault("repair_history", []).append({k: r.get(k) for k in (
                "change", "hypothesis", "structured_proposal", "git_commit", "code_diff", "source",
                "verification", "reason", "failure_type", "patch", "patch_hash", "hypothesis_id")})
            if manager.workspace.policy.level == "L2":
                r.pop("patch", None)
                r.pop("patch_hash", None)
                r["change"] = dict(r["structured_proposal"]["change"])
            r.update(repairs=r["repairs"] + 1, repair_reason=f"{error.kind}: {error.key}",
                     verification=V.reports(r["experiment_id"]))
            for field in ("failure_type", "failed_stage", "reason", "source", "manifest"):
                r.pop(field, None)
            r.update(changed_files=[], git_commit=None, code_diff="")
            if phase == "PROPOSAL":
                manager.db.save(manager.state, r, "retry", reason=reason)
            else:
                manager.transition(r, "PROPOSAL")
            return
        manager.state["reason"] = "repair budget exhausted"
    if "budget" in reason or (error.kind == V.INFRA and "campaign" not in manager.state):
        manager.state["reason"] = manager.state["reason"] or reason
    rejected = manager.workspace.policy.level != "L0" and r["iteration"]
    r.update(execution_status="FAILED", promotion_status="REJECTED" if rejected else "FAILED")
    manager.transition(r, "FAILED")
