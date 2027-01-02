"""Development-only report. Each independent campaign contributes one observation."""
from collections import Counter
from math import isclose
from statistics import fmean

from .schemas import dump, require, write
from .skills import digest
from .statistical_analysis import charge, collect, contrast, ratio, total
from .study_runner import directory, history, read
from .experiment.sealing import sealed


def induction_status(rows, at=3):
    if len(rows) <= at:
        return "BOUNDARY_NOT_REACHED"
    row = rows[at]
    if not row["trials"]:
        from .skills.induction import boundary_abstention
        if not boundary_abstention(row):
            return "NO_ROUND_THREE_MEASUREMENT" if at == 3 else "NO_MEASUREMENT"
        if not row.get("structured_reflection"):
            return row.get("distillation_skip", "NO_REFLECTION")
    if not row.get("structured_reflection"):
        return "NO_REFLECTION"
    if row["structured_reflection"].get("assessment_errors"):
        return "INCOMPLETE_ASSESSMENT"
    decision = row["structured_reflection"].get("skill_decision")
    if decision and decision["choice"] != "REQUEST_INDUCTION":
        return decision["choice"]
    if not row["structured_reflection"].get("request_skill"):
        return "NOT_REQUESTED"
    if "learned_output" not in row:
        return row.get("distillation_skip", "NOT_COMPLETED")
    return "CANDIDATE" if row["learned_output"]["method"] is not None else "ABSTAINED"


def validation_comparison(outcome):
    keys = ("net_validation_gain", "experiment_success_rate", "duplicate_experiment_rate",
            "hypothesis_quality", "execution_success_rate", "improvement_per_gpu_hour")
    arms = outcome.get("arms", {})
    paired = outcome["decision"] in ("VALIDATED", "REJECTED")
    result = dict(comparable=paired, arms={}, difference_B_minus_A=None)
    for role, arm in arms.items():
        result["arms"][role] = {k:arm.get(k) for k in (*keys, "complete", "decisions", "total_calls", "tokens")}
    if paired:
        a, b = arms["A"], arms["B"]
        result["difference_B_minus_A"] = {k:b[k] - a[k] for k in keys}
    return result


def costs(rows):
    bill = charge(rows)
    traces = [tr for row in rows for tr in row.get("retrievals",[])]
    jobs = [job for r in rows for job in r["attempts"] if job["stage"]=="train"]
    calls = [c for r in rows for c in r.get("llm_calls",[]) if c["operation"]=="learn_skill_enhanced"]
    bill.update(retrieval_calls=len(traces),retrieval_ms=total([tr.get("elapsed_ms") for tr in traces]),
                training_seconds=total([job.get("seconds") for job in jobs]),
                synthesis_calls=len(calls),synthesis_usd=total([c["estimated_usd"] for c in calls]))
    return bill


def curve(rows,extra,boundary):
    points = []
    incumbent = None
    for i,row in enumerate(rows):
        if row["promotion_status"] in ("PROMOTED","BASELINE"):
            incumbent = row
        points.append(dict(round=i, decision=row["promotion_status"],
            cost=costs(rows[:i+1]+(extra if i>boundary else [])),
            search=incumbent["primary_metric"] if incumbent else None,
            confirm=fmean(t["metrics"]["NDCG@10"] for t in incumbent["confirmation"]) if incumbent else None))
    return points


def _bootstrap(base, cell, rows, summary, winner):
    """Project the sealed paired receipts, never copy advice, prompts, logs or paths."""
    from . import research_trace
    result = read(base/"study_result.json")["outcome"]
    decision = result["decision"]
    require(digest(result) == winner["skill_cycle"] and digest(rows) == winner["history"] and
            decision == summary["study_decision"], "paired report drift")
    traces = research_trace.report(base, cell, rows)
    candidate = [] if decision == "NO_CANDIDATE" else [[result["skill_id"], result["version"]]]
    visible = traces[3]["skills"]["visible"] if len(traces) > 3 else None
    require((traces[2]["skills"]["candidates"] if len(traces) > 2 else []) == candidate and
            (len(traces) <= 3 or visible == (candidate if decision == "VALIDATED" else [])),
            "paired candidate or follow-up drift")
    validation = dict(arms={})
    bill = summary["skill_validation"]
    if decision == "NO_CANDIDATE":
        require(not result["arms"] and not bill["llm_calls"] and not bill["device_seconds"], "unexpected arm cost")
    else:
        require(decision in ("VALIDATED", "REJECTED", "INCONCLUSIVE") and result["phase"] == "PUBLISHED"
                and result["usage"]["calls"] == bill["llm_calls"] == sum(a["total_calls"] for a in result["arms"].values())
                and result["remaining"]["calls"] == result["total_budgets"]["calls"] - bill["llm_calls"]
                and isclose(result["usage"]["seconds"], bill["device_seconds"], abs_tol=1e-8), "paired cost drift")
        validation.update({k:result[k] for k in ("study_id", "skill_id", "version", "evidence", "seeds",
                                                 "budgets", "total_budgets", "usage", "remaining")})
        for name in ("A", "B"):
            arm = result["arms"][name]
            require(all(p in ([], candidate) for p in arm["skills_per_iteration"]), "unexpected arm advice")
            validation["arms"][name] = dict(complete=arm["complete"], calls=arm["total_calls"],
                seconds=arm["total_charged_seconds"], gain=arm.get("net_validation_gain"),
                provided=arm["skills_per_iteration"], claimed=[(x or {}).get("claimed", []) for x in arm["exposure"]])
    # This fixture needs only the public Search curve and cost aggregates. In
    # particular, a free-form termination reason or tool receipt is not public.
    public = {k:summary[k] for k in ("method", "seed", "campaign", "status", "iterations", "proposals", "measured",
              "abstentions", "baseline", "best", "gain", "first_promotion", "main", "study", "total", "wall_seconds",
              "study_wall", "skill_validation", "study_decision", "skill_validation_pass")}
    public.update(trajectory=[{k:p[k] for k in ("round", "decision", "cost", "search")} for p in summary["trajectory"]],
                  research_trace=traces, paired_decision=decision, paired_validation=validation,
                  next_round_visibility=visible)
    return public


def development(root, receipt):
    spec,task,seal = sealed(root,receipt)
    campaigns = []
    for cell in spec["cells"]:
        base = directory(root,cell)
        rows = history(base/cell["id"])
        summary = collect(base,cell,task,{},None)
        extra = [row for db in sorted((base/"studies").glob("*/*/*/harness.sqlite3"))
                 for row in history(db.parent)]
        from .skills import lifecycle as skill_lifecycle
        at = skill_lifecycle.cutoff(rows) if spec.get("runtime", {}).get("research_space") else spec["study_boundary"]
        points = curve(rows,extra,at)
        if extra and "cycle_design" in spec and len(rows) == at + 1:
            # No follow-up slot was consumed. Include the boundary study in the terminal cost.
            points[-1]["cost"] = costs(rows + extra)
        failed = Counter(r["failure_type"] for r in rows[1:] if r.get("failure_type"))
        first = summary["first_promotion"]
        steps = [s for r in rows for s in r.get("actions",[])]
        summary.update(trajectory=points,first_cost=points[first]["cost"] if first else None,
            effective_training=ratio(summary["measured"],len(rows)-1),
            repeated_failures={k:v-1 for k,v in failed.items() if v>1},
            abstentions=sum(r.get("proposal_status") in ("NO_OP","INSUFFICIENT_EVIDENCE") and
                (not r.get("actions") or r["actions"][-1]["status"]=="ABSTAINED") for r in rows),
            gates={g:dict(Counter(r["verification"][g]["status"] for r in rows[1:]))
                   for g in ("G0","G1","G2","G3","G4")},
            actions=dict(Counter(s.get("name","invalid") for s in steps)),
            retrieval=[{k:t.get(k) for k in ("mode","elapsed_ms","status","index","provided","cited")}
                       for r in rows for t in r.get("retrievals",[])],
            research_tools=[{k:s.get(k) for k in ("name","status","seconds","bill")} for s in steps],
            skill_validation=costs(extra))
        if spec.get("skill_cycle") == "bootstrap-v1":
            summary = _bootstrap(base, cell, rows, summary, seal["winners"][cell["id"]])
        elif spec.get("training_method"):
            summary["training_methods"] = [{k:r.get(k) for k in ("experiment_id","parent_experiment_id",
                "parent_method_sha256","method","method_sha256","sampling_witnesses")} for r in rows]
        if spec.get("method_evidence"):
            from .method_evidence import report as evidence_report
            summary["method_evidence"] = [evidence_report(row) for row in rows[1:]]
        if "decision" in spec:
            from . import research_trace
            traces = research_trace.report(base, cell, rows)
            require(digest(traces) == seal["winners"][cell["id"]]["research_trace"], "trace report drift")
            summary.update(decision_policy=spec["decision"], research_trace=traces)
        if "runtime" in spec:
            from . import live_budget, research_trace
            runtime = spec["runtime"]
            bill = live_budget.summary(root)
            winner = seal["winners"][cell["id"]]
            require(not bill["blocked"] and winner["receipts"] == digest(bill["receipts"])
                    and winner["runtime"] == digest(runtime), "runtime accounting drift")
            summary.update(runtime=runtime["version"], synthetic=not runtime["live"],
                           planned_rounds=runtime["budget"]["roles"]["main"]["rounds"],
                           budget=bill, training_seeds=task.random_seeds, remote_seed=None)
            if "research_trace" in winner:
                traces = research_trace.report(base, cell, rows)
                require(digest(traces) == winner["research_trace"], "runtime trace drift")
                summary["research_trace"] = traces
            if "live_cycle" in winner:
                from . import live_cycle
                from .study_runner import checkpoint
                from .experiment.assignment import resolve
                t, study, _, _ = resolve(spec, task, cell)
                folder = base / cell["id"]
                state = checkpoint(folder)
                outcome = live_cycle.verify(base, folder, t, study["comparison"], spec, state)
                require(digest(outcome) == winner["live_cycle"], "validation report drift")
                followup = live_cycle.verify_followup(state, rows, outcome)
                summary.update(validation_phase=outcome["phase"], study_decision=outcome["decision"],
                               validation_reason=outcome["reason"], followup=followup,
                               cycle_design=spec["cycle_design"], stop_reason=state["reason"],
                               induction=induction_status(rows, at),
                               induction_basis=("MEASURED" if rows[at]["trials"] else
                                   "VOLUNTARY_ABSTENTION" if rows[at].get("abstention_basis") else "NONE"
                                   ) if len(rows)>at else "NONE",
                               induction_decision=(rows[at].get("structured_reflection", {}).get("skill_decision")
                                                   if len(rows) > at else None),
                               skill_opportunities=live_cycle.opportunities(rows, followup, outcome),
                               validation_comparison=validation_comparison(outcome),
                               validation_seeds=spec["study_training_seeds"])
                if spec["runtime"].get("research_space"):
                    summary["reflection_assessments"] = [
                        dict(iteration=r["iteration"], **r["research_trace"]["reflection_audit"])
                        for r in rows if "reflection_audit" in r.get("research_trace", {})]
                    from .skills import lifecycle
                    if runtime.get("lifecycle"):
                        summary["skill_review"] = lifecycle.review(outcome, followup, rows)
                    summary["induction_windows"] = [
                        dict(iteration=i, status=("GENERATION_USED" if i > at else induction_status(rows, i)),
                             decision=(rows[i].get("structured_reflection", {}).get("skill_decision")
                                       if len(rows) > i else None))
                        for i in lifecycle.windows(runtime)]
        campaigns.append(summary)
    pairs = [contrast(campaigns,a,b,"gain") for a,b in spec["plan"]["pairs"] if {a,b}<=spec["groups"].keys()]
    return dict(batch=digest(spec),seal=receipt,live=spec["live"],
                primary=spec["plan"]["primary"],source_mode="snapshot" if spec["corpus"] else "off",
                campaigns=campaigns,pairs=pairs)


def report(root,output):
    result = development(root, digest(read(root/"sealed.json")))
    require(not output.exists(),"use fresh report")
    output.mkdir(parents=True)
    write(output/"development.json",dump(result))
