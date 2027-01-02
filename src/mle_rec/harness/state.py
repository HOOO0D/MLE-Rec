"""Own round creation, durable phase transitions, dispatch and completion."""
from __future__ import annotations

from .. import actions, campaign, verification as V
from ..skills import distillation
from ..memory import retrieval
from ..schemas import Record, require
from ..storage import EDGES
from . import candidate, promotion, proposal, reflection


def create(manager, baseline: bool) -> Record:
    # 创建实验，Baseline=True表示创建基线实验
    s, t = manager.state, manager.task
    parent = manager.champion()
    require(s["active"] is None and baseline == (parent is None), "invalid experiment start")
    if not baseline:
        if manager._cycle() and manager._study_due():
            from .. import live_cycle, study_runner
            base = manager.root.parent
            spec, _ = study_runner.load(base.parent.parent)
            live_cycle.verify(base, manager.root, t, manager.comparison, spec, s)
        elif ((manager.comparison or {}).get("skill_cycle") and s["iterations"] == t.distill_interval
              and s["campaign"]["skill_mode"] == "LEARNED_V1"):
            from .. import paired_cycle, study_runner
            base = manager.root.parent
            spec, _ = study_runner.load(base.parent.parent)
            paired_cycle.verify(base, manager.root, t, manager.comparison, spec, s)
        s["iterations"] += 1
        if "campaign" in s:
            campaign.boundary(manager, s["iterations"])
    i = s["iterations"]
    if retrieval.enabled(s):
        from ..skills import now
        s["retrieval_cutoff"] = now()
    eid = f"{t.campaign_id}-{i:04d}"
    s.update(active=i, status="BASELINE" if baseline else "RUNNING", reason=None)
    r = dict(experiment_id=eid, campaign_id=t.campaign_id, iteration=i,
             parent_experiment_id=parent["experiment_id"] if parent else None,
             parent_commit=parent["git_commit"] if parent else None,
             phase="CREATED", hypothesis="Original baseline" if baseline else "",
             plan="", modification_summary="", changed_files=[], code_diff="", git_commit=None,
             random_seed=t.random_seeds[0], random_seeds=t.random_seeds,
             training_config=t.training_config, primary_metric=None, secondary_metrics={},
             metric_name=t.primary_metric, training_time=0.0, peak_gpu_memory=0, gpu_seconds=0.0,
             parameters=0, execution_status="PENDING", promotion_status="PENDING", reflection="",
             artifact_paths=[], trials=[], confirmation=[], repairs=0, attempts=[], job=None,
             parent_iteration=s["champion"], verification=V.reports(eid),
             protocol_hash=s["protocol_hash"], adapter=t.adapter, provider_calls=0)
    if manager.runtime and manager.runtime.get("research_space"):
        r["research_space"] = manager.runtime["research_space"]
        if "intent_protocol" in manager.runtime:
            r["intent_protocol"] = manager.runtime["intent_protocol"]
        if manager.runtime.get("memory_condition"):
            r["memory_condition"] = manager.runtime["memory_condition"]
        if manager._cycle():
            from ..skills.lifecycle import windows
            if "lifecycle" in manager.runtime:
                r["lifecycle"] = manager.runtime["lifecycle"]
            slots = windows(manager.runtime)
            if i in slots[1:]:
                r["generation_used"] = any("learned_output" in manager.db.get(j) for j in slots if j < i)
    if manager.workspace.sampling and parent:
        r["parent_method_sha256"] = parent["method_sha256"]
    if manager.workspace.generated and parent:
        r["parent_score_sha256"] = parent["score_sha256"]
        r["parent_score_spec"] = parent["score_spec"]
    manager.db.save(s, r, "created")
    return r

def transition(manager, r: Record, phase: str) -> None:
    previous = r["phase"]
    # P19 bootstrap and p201-a need verifiable, phase-keyed caches after archival.
    arm = manager.comparison or {}
    if not (manager.task.provider == "deepseek" and arm.get("runtime", {}).get("version") == "p201-a"
            or manager.task.provider == "offline_reply" and arm.get("skill_cycle") == "bootstrap-v1"):
        r.pop("operation_results", None)
    if previous == "PROPOSAL" and phase == "REFLECTION":
        from .. import research_trace
        from ..skills import induction as skill_induction
        require(manager._cycle() and skill_induction.boundary_abstention(r) and manager._may_learn(r),
                "forbidden abstention transition integrity")
        research_trace.check_calls(manager.state, r)
    else:
        require(phase in EDGES[previous], f"illegal transition {previous} -> {phase}")
    r["phase"] = phase
    manager.db.save(manager.state, r, "transition", previous=previous)


def advance(manager, r: Record) -> None:
    """Resolve the current parent once. Persist transitions only through transition()."""
    phase = r["phase"]
    parent = manager.champion()
    if phase == "CREATED":
        manager.transition(r, "PROPOSAL" if parent else "CANDIDATE")
    elif phase == "PROPOSAL":
        return proposal.propose(manager, r, parent)
    elif phase == "CANDIDATE":
        candidate.snapshot(manager, r, parent)
    elif phase == "VERIFICATION":
        candidate.verify(manager, r, parent)
    elif phase in ("TRAINING", "EVALUATION"):
        manager.run_job(r, "train" if phase == "TRAINING" else "evaluate")
    elif phase == "CONFIRMATION":
        manager.confirm(r)
    elif phase == "PROMOTION":
        promotion.promote(manager, r, parent)
    elif phase in ("PROMOTED", "REJECTED", "FAILED"):
        reflection.compare(manager, r)
    elif phase == "REFLECTION":
        reflection.reflect(manager, r)
    elif phase == "MEMORY_UPDATE":
        complete(manager, r)
    else:
        raise RuntimeError(f"unknown phase {phase}")


def complete(manager, r: Record) -> None:
    s, t = manager.state, manager.task
    if "skill_exposure" in r:
        r["skill_exposure"].update(candidate=r["git_commit"], decision=r["promotion_status"],
                                     metric=r["primary_metric"])
    if r.get("source_link"):
        r["source_result"] = dict(evidence_id=r["source_link"]["evidence_id"],
            candidate=r["git_commit"], decision=r["promotion_status"], metric=r["primary_metric"],
            gates={k: v["status"] for k, v in r["verification"].items()})
    if "campaign" in s:
        if not actions.enabled(s) or (r.get("structured_reflection", {}).get("request_skill")
                                      and (not manager.runtime or manager._may_learn(r))):
            distillation.prepare(manager, r)
        campaign.review(manager, r)
        s["reason"] = s["reason"] or campaign.exhausted(s,manager.db.history())
    reason = s["reason"] or manager.budget.exhausted()
    if t.provider == "offline_reply" and s["iterations"] >= len(s["replies"]):
        reason = reason or "OFFLINE_REPLIES_COMPLETE"
    if not s["baseline"]:
        s.update(status="FAILED", reason=r["reason"])
    elif reason:
        s.update(status="COMPLETED", reason=reason)
    else:
        s.update(status="READY")
    s["active"] = None
    if "campaign" in s and s["status"] in ("COMPLETED","FAILED"):
        import time
        s["ended_at"] = time.time()
    manager.transition(r, "COMPLETED")
