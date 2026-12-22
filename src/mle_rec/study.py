"""Sequential A/B campaigns. Same research implementation and limits, isolated memory."""
from __future__ import annotations

import json
import os
from dataclasses import asdict, replace
from pathlib import Path
from statistics import fmean
from uuid import uuid4

from .harness import Harness
from .memory import Memory, scope_of
from .schemas import Record, TaskSpec, dump, require, write
from .skills import digest, now
from .storage import Store
from .workspace import Workspace


def metrics(rows: list[Record], task: TaskSpec) -> Record:
    baseline, trials = rows[0], rows[1:]
    require(baseline["promotion_status"] == "BASELINE" and len(trials) == task.max_iterations
            and all(r["phase"] == "COMPLETED" for r in trials), "incomplete validation arm")
    require(all(r.get("failure_type") not in ("PROTOCOL_FAILURE", "INFRASTRUCTURE_FAILURE")
                for r in trials), "invalid validation trial")
    seconds = sum(r["gpu_seconds"] for r in trials)
    require(seconds > 0, "no measured device occupancy")
    best = next((r for r in reversed(trials) if r["promotion_status"] == "PROMOTED"), baseline)
    sign = 1 if task.metric_direction == "maximize" else -1
    gain = sign * (best["primary_metric"] - baseline["primary_metric"])

    def quality(r):
        hypothesis = r["hypothesis"].casefold()
        change = r.get("change", {})
        # Observable proxy only. This cannot grade scientific merit.
        return fmean([bool(hypothesis.strip() and r["plan"].strip()),
                      bool(change and str(change.get("value")).casefold() in hypothesis),
                      task.primary_metric.casefold() in hypothesis,
                      r["verification"]["G1"]["status"] == "PASS"])

    return dict(hypothesis_quality=fmean(map(quality, trials)),
                experiment_success_rate=fmean(r["promotion_status"] == "PROMOTED" for r in trials),
                duplicate_experiment_rate=fmean(r["duplicate"]["status"] == "EXACT" for r in trials),
                improvement_per_gpu_hour=gain * 3600 / seconds,
                execution_success_rate=fmean(r["execution_status"] == "SUCCESS" for r in trials),
                net_validation_gain=gain, charged_seconds=seconds,
                provider_calls=sum(r["provider_calls"] for r in trials),
                experiments=[r["experiment_id"] for r in trials],
                skills_per_iteration=[r["skills_used"] for r in trials])


def passes(a: Record, b: Record) -> bool:
    return (b["net_validation_gain"] > a["net_validation_gain"]
            and b["experiment_success_rate"] > a["experiment_success_rate"]
            and b["duplicate_experiment_rate"] <= a["duplicate_experiment_rate"]
            and all(b[k] >= a[k] for k in ("hypothesis_quality", "execution_success_rate",
                                          "improvement_per_gpu_hour")))


def validate(base: Path, memory: Memory, sid: str, version: int, task: TaskSpec, *,
             comparison: Record | None = None, initial: list | None = None,
             batch: str | None = None) -> Record:
    library = memory.skills
    candidate = library.get(sid, version)
    require(candidate["validation_status"] == "CANDIDATE", "expected a candidate skill")
    learned = candidate.get("strategy") == "LEARNED_V1"
    if learned:
        require(candidate["group"] == batch and task.context_mode == "ENHANCED_CONTEXT",
                "learned validation group mismatch")
        require(not (base/"sealed.json").exists() and
                not (batch and (base.parent.parent/"sealed.json").exists()), "sealed skill study")
    calls = 3 if task.mutation_policy.get("level") == "L2" else 2
    require(task.max_iterations >= 3 and task.llm_call_budget >= calls * task.max_iterations,
            f"each arm needs at least three rounds and {calls} provider calls per round")
    require(len(task.random_seeds) > 1 or task.confirmation_path, "confirmation required")
    frozen = dict(original=Workspace(base, task).manifest(Path(task.source_dir)), inputs=task.inputs())
    scope = scope_of(task, frozen)
    require(candidate["scope"] == scope, "validation scope differs from evidence")
    active = [library.advice(s) for s in library.list(scope, "ACTIVE")]
    if comparison is not None:
        active=list(initial or [])
    if learned:
        keep_initial = (comparison or {}).get("protocol") == "p7-v15"
        active = [s for s in active if s["skill_id"] != sid and
                  (keep_initial or s.get("strategy") != "LEARNED_V1")]
    treatment = [library.advice(candidate)] + [s for s in active if s["skill_id"] != sid]
    model = os.getenv("MLE_REC_MODEL") if task.provider=="openai_compatible" else task.provider
    if task.provider=="openai_compatible":
        require(model and os.getenv("MLE_REC_API_KEY") and
                os.getenv("MLE_REC_ENDPOINT", "").startswith("https://"), "provider settings required")
    study_id = uuid4().hex[:16]
    folder = base / "studies" / study_id
    folder.mkdir(parents=True, exist_ok=False)
    report = dict(study_id=study_id, skill_id=sid, version=version, scope=scope,
                  created_at=now(), provider=task.provider, model=model,
                  task=task.task_name, task_fingerprint=digest(asdict(task)),
                  seeds=task.random_seeds, protocol=digest(task.protocol),
                  budgets=dict(gpu=task.gpu_budget, iterations=task.max_iterations,
                               calls=task.llm_call_budget, timeout=task.experiment_timeout,
                               repairs=task.max_repairs),
                  evidence=candidate["supporting_experiments"], arms={},
                  qualification="subsequent campaigns, no claim of independent task generalization",
                  quality_measure="structured hypothesis proxy",
                  resource_measure="single-device worker wall time, simulated for mock")
    if learned:
        report["evidence"] = candidate["supporting_experiments"] + candidate["counter_evidence"]
    trained_seeds = {seed for eid in report["evidence"]
                     for seed in memory.episode(eid)["OBSERVED_FACT"]["random_seeds"]}
    report["held_out_seeds"] = trained_seeds.isdisjoint(task.random_seeds)
    if learned:
        require(report["held_out_seeds"], "generation seeds cannot validate a learned skill")
        report.update(content_hash=candidate["content_hash"], decision="PENDING",
                      rule="paired-passes-v1", allocation={"A": active, "B": treatment})
        with memory.db:
            # Acquire the SQLite writer lock before checking competing reservations.
            memory.db.execute("INSERT INTO mem.studies VALUES(?,?,?,?)",(study_id,sid,version,dump(report)))
            for raw, in memory.db.execute("SELECT report FROM mem.studies WHERE skill=? AND id!=?",
                                          (sid,study_id)):
                require(set(json.loads(raw)["seeds"]).isdisjoint(task.random_seeds),
                        "validation seeds already reserved")
        write(folder/"plan.json", dump(report))
    try:
        for arm, advice in (("A", active), ("B", treatment)):
            # New root per arm, no imports from distillation or the other arm.
            spec = replace(task, campaign_id=f"v{study_id}{arm}")
            if comparison is not None:
                from .campaign import CampaignSpec
                config=CampaignSpec("Independent paired study",3600,stage="BENCHMARK",skill_mode="STATIC")
                if comparison.get("protocol")=="p7-v15":
                    from .study_runner import load
                    limits=load(base.parent.parent)[0]["plan"]["live_limits"]
                    config=replace(config,api_retries=0,invalid_retries=0,**limits)
                h=Harness.initialize(folder/arm,spec,study=dict(skills=advice,comparison=comparison,batch=batch),config=config)
            else:
                h = Harness.initialize(folder / arm, spec, study=dict(skills=advice))
            state = h.run("baseline")
            require(state["status"] == "READY" and state["original"] == frozen["original"]
                    and state["inputs"] == frozen["inputs"], "baseline mismatch")
            state = h.run("run", task.max_iterations)
            if task.provider=="openai_compatible":
                require(os.getenv("MLE_REC_MODEL") == model, "provider model changed")
            store = Store(h.root)
            try:
                rows = store.history()
            finally:
                store.db.close()
            arm_result = metrics(rows, task)
            if learned:
                require(all(r.get("failure_type") in (None, "PERFORMANCE_FAILURE") for r in rows[1:])
                        and any(r["trials"] for r in rows[1:]), "insufficient validation evidence")
                arm_result["exposure"] = [r.get("skill_exposure") for r in rows[1:]]
            require(set(arm_result["experiments"]).isdisjoint(report["evidence"]),
                    "validation overlaps distillation")
            expected = [[s["skill_id"], s["version"]] for s in advice]
            require(all(pair == expected for pair in arm_result["skills_per_iteration"]),
                    "skill exposure incomplete")
            arm_result.update(baseline=rows[0]["primary_metric"], campaign=spec.campaign_id,
                              total_charged_seconds=state["seconds"],
                              total_calls=state["calls"],
                              agent_fingerprint=digest(state["environment"]))
            report["arms"][arm] = arm_result
            write(folder / "report.json", dump(report))
        a, b = report["arms"]["A"], report["arms"]["B"]
        require(a["agent_fingerprint"] == b["agent_fingerprint"] and a["baseline"] == b["baseline"],
                "non-comparable control and treatment")
        report["decision"] = "VALIDATED" if passes(a, b) else "REJECTED"
        report["reason"] = ("higher success and gain without guardrail regression"
                            if report["decision"] == "VALIDATED" else
                            "no joint success and gain improvement, or a guardrail regressed")
    except Exception as exc:
        report.update(decision="INCONCLUSIVE", error=type(exc).__name__)
        write(folder / "report.json", dump(report))
        if not learned:
            raise
    with memory.db:
        if learned:
            current = library.get(sid, version)
            require(current["validation_status"] == "CANDIDATE"
                    and current["content_hash"] == report["content_hash"], "changed candidate")
            memory.db.execute("UPDATE mem.studies SET report=? WHERE id=?", (dump(report),study_id))
            library._outcome(current, report)
        else:
            library.record_study(report)
    write(folder / "report.json", dump(report))
    return report
