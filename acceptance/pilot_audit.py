"""Read one P6.5 live L1 Pilot block. Never launch a campaign or access the vault."""
import argparse
from collections import Counter
from contextlib import closing
import json
import math
from pathlib import Path
import sqlite3
import sys

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]/"src"))

from mle_rec.ablation import GROUPS, LocalPolicy
from mle_rec.context import available_ids
from mle_rec.novelty import novelty
from mle_rec.schemas import dump, fingerprint, require
from mle_rec.skills import digest
from mle_rec.study_runner import read


def ratio(x, y):
    return x/y if y and x is not None else None


def memory_trace(row, view, prior):
    # The raw retrieval trace records experiment references only. The actual bounded
    # proposal view can omit those, or deliver recent episodes through a different path.
    trace = row.get("memory_retrieval")
    retrieved = set(trace["references"]) if trace is not None else None
    result = dict(retrieved_references=sorted(retrieved) if retrieved is not None else None,
                  provided=None, cited=None, influenced="UNKNOWN", used_history="UNKNOWN")
    if view is None:
        return result
    mem = view.get("retrieved_memory", {})
    delivered = {r["experiment_id"] for r in view.get("recent_experiments", [])}
    delivered.update(x["id"] for k in ("experiments","failures") for x in mem.get(k, []))
    delivered.update(e["id"] for x in mem.get("semantic", []) for e in x.get("evidence", []) if "id" in e)
    parent = row.get("parent_experiment_id")
    known = {r["experiment_id"] for r in prior if r["iteration"]}
    refs = row.get("structured_proposal", {}).get("novelty_check", {}).get("related_experiment_ids")
    history = (delivered & known) - {parent}
    cited = sorted(set(refs) & history) if refs is not None else None
    result.update(provided=sorted(delivered), provided_history=sorted(history),
                  channels=sorted(mem), stagnation_review=bool(view.get("stagnation_review")),
                  cited=cited, declared_related=refs, used_history="CITED" if cited else "UNKNOWN")
    return result


def context(folder, row):
    files = row.get("research_contexts", [])
    if not files:
        return None
    last = files[-1]
    path = (folder/row["experiment_id"]/last["file"]).resolve()
    require(path.is_relative_to(folder.resolve()) and fingerprint(path)==last["sha256"],
            "proposal context mismatch")
    return read(path)


def behavior(row, prior, view, group, seed):
    proposal = row.get("structured_proposal", {})
    hypothesis = proposal.get("hypothesis", {})
    change = row.get("change")
    menu = (view or {}).get("legal_changes", [])
    valid = row.get("proposal_status")=="PROPOSED" and change in menu
    if valid and group=="G0":
        policy = LocalPolicy(dict(GROUPS["G0"], search_seed=seed))
        policy.draw = row["iteration"]-1
        require(policy.complete("plan_architecture",view)["change"]==change, "G0 draw mismatch")
    if view is not None:
        require(not view.get("active_skills"), "unexpected skill")
        require(group=="G2" or not any(view.get(k) for k in
                ("recent_experiments","retrieved_memory","stagnation_review")), "memory leakage")
        require(set(hypothesis.get("evidence_ids", [])) <= available_ids(view), "invalid evidence")
    siblings = [r for r in prior if r["iteration"] and r["parent_commit"]==row["parent_commit"]]
    seen = {dump(r["change"]) for r in siblings if r.get("trials") and r.get("change") in menu}
    failed = [r["experiment_id"] for r in siblings if change and r.get("change")==change
              and (r.get("failure_type") or r.get("promotion_status") in ("REJECTED","FAILED"))]
    if valid and row["trials"]:
        seen.add(dump(change))
    available = [a for a in menu if dump(a) not in seen]
    blocked = {dump(r["change"]) for r in siblings+[row] if r.get("change") in menu
               and r.get("failure_type")=="PERFORMANCE_FAILURE"}
    structural_near = valid and any(r.get("change") in menu and r["change"]!=change and
        r["change"]["variable"]==change["variable"] for r in siblings)
    info = dict(legal=len(menu), measured=len(seen), coverage=ratio(len(seen),len(menu)),
                remaining_unmeasured=len(available), actions=available, exhausted=not available,
                remaining_after_failure_guard=len(menu)-len(blocked)) if menu else None
    result = {k:row.get(k) for k in ("experiment_id","iteration","phase","parent_commit","parent_experiment_id",
        "proposal_status","change","code_diff","patch_hash","git_commit","primary_metric","secondary_metrics",
        "delta","execution_status","promotion_status","reflection","structured_reflection","failure_type",
        "failed_stage","reason","gpu_seconds","peak_gpu_memory","termination_counters","research_contexts",
        "hypothesis","reflection_failure","failure_patterns")}
    result.update(valid_proposal=valid, structured_proposal=proposal, component=(change or {}).get("variable"),
        evidence=hypothesis.get("evidence_ids"), mechanism=hypothesis.get("suspected_mechanism"),
        predicted=hypothesis.get("predicted_outcomes"), falsification=hypothesis.get("falsification_conditions"),
        memory=memory_trace(row,view,prior), repeated_failures=failed, space=info, structural_near=structural_near,
        overlap=novelty(row,prior) if change else None, archive_duplicate=row.get("duplicate_status"),
        gates={k:v["status"] for k,v in row["verification"].items()})
    for key in ("trials", "confirmation"):
        result[key] = [dict(seed=t["seed"], metrics=t["metrics"]) for t in row[key]]
    return result


def summarize(folder, rows, group, seed, gpu_price=None):
    calls = [dict(c, iteration=r["iteration"]) for r in rows for c in r.get("llm_calls", [])]
    require(group!="G0" or not calls, "G0 has provider calls")
    def total(field):
        values = [c.get(field) for c in calls]
        return None if None in values else sum(values)
    proposals, curve = [], []
    best = first = baseline = None
    elapsed = 0
    for i, row in enumerate(rows):
        require(row["iteration"]==i, "incomplete history")
        elapsed += row["gpu_seconds"]
        if i:
            proposals.append(behavior(row,rows[:i],context(folder,row),group,seed))
        if row["promotion_status"] in ("BASELINE","PROMOTED"):
            best = row["primary_metric"]
            if not i:
                baseline = best
            elif first is None:
                first = elapsed
        curve.append(dict(iteration=i, best_so_far_ndcg10=best, device_seconds=elapsed))
    done = [p for p in proposals if p["phase"]=="COMPLETED"]
    valid = [p for p in done if p["valid_proposal"]]
    measured = [p for p in valid if p["trials"]]
    def repeat(kind):
        return ratio(sum(p["overlap"]["status"]==kind for p in valid),len(valid))
    gain = best-baseline if baseline is not None else None
    cost = total("estimated_usd")
    combined = None if cost is None or gpu_price is None else cost+elapsed*gpu_price/3600
    metrics = dict(rounds=len(done), valid_proposals=len(valid), valid_candidates=len(measured),
        best_so_far_ndcg10=best, positive_validation_rate=ratio(sum((p["delta"] or 0)>0 for p in measured),len(measured)),
        promotion_rate=ratio(sum(p["promotion_status"]=="PROMOTED" for p in done),len(done)),
        valid_proposal_rate=ratio(len(valid),len(done)), exact_duplicate_rate=repeat("EXACT"),
        near_duplicate_rate=repeat("NEAR"), first_improvement_device_seconds=first,
        gain_per_device_hour=ratio(gain,elapsed/3600), device_seconds=elapsed, requests=len(calls),
        input_tokens=total("input_tokens"), output_tokens=total("output_tokens"), api_usd=cost,
        api_usd_per_valid_candidate=ratio(cost,len(measured)), cost_per_valid_candidate=ratio(combined,len(measured)),
        peak_mib=max((r["peak_gpu_memory"] for r in rows),default=None))
    behavior_counts = dict(components=dict(Counter(p["component"] for p in valid)),
        actions=dict(Counter(f'{p["component"]}/{p["change"]["value"]}' for p in valid)),
        structural_near_rate=ratio(sum(p["structural_near"] for p in valid),len(valid)),
        repeated_failures=sum(bool(p["repeated_failures"]) for p in valid),
        memory={k:dict(present=sum(bool(p["memory"].get(k)) for p in done),
                       unknown=sum(p["memory"].get(k) is None for p in done))
                for k in ("retrieved_references","provided_history","cited")}, influenced="UNKNOWN")
    return dict(metrics=metrics, behavior=behavior_counts, curve=curve, proposals=proposals, calls=calls,
        attempts=[dict(experiment=r["experiment_id"], jobs=r["attempts"], pending=r.get("job")) for r in rows])


def check_block(spec):
    groups = [c["group"] for c in spec["cells"]]
    task = spec["task"]
    require(spec["live"] and task["mutation_policy"].get("level")=="L1" and task["backbone_name"]=="SASRec"
            and task["primary_metric"]=="NDCG@10" and task["metric_direction"]=="maximize",
            "expected real SASRec L1 Pilot")
    require(sorted(groups) in (["G0","G1"],["G1","G2"],["G0","G1","G2"]) and not spec["transfer"]
            and len(spec["search_seeds"])==1, "one complete paired block required")
    for cell in spec["cells"]:
        group, seed = cell["group"], cell["seed"]
        require(seed==spec["search_seeds"][0] and cell["id"]==f"{group}_{seed}" and not cell["variant"]
                and spec["groups"][group]==GROUPS[group], "incorrect arm")


def audit(root, gpu_price=None):
    require(gpu_price is None or math.isfinite(gpu_price) and gpu_price>=0, "invalid GPU rate")
    spec = read(root/"batch.json")
    batch = digest(spec)
    require(read(root/"freeze.json")["sha256"]==batch, "batch changed")
    check_block(spec)
    seal = read(root/"sealed.json") if (root/"sealed.json").exists() else None
    if seal:
        require(seal["batch"]==batch and set(seal["winners"])=={c["id"] for c in spec["cells"]}, "seal mismatch")
    arms, initial, models, controls = {}, set(), set(), set()
    for cell in spec["cells"]:
        name, group = cell["id"], cell["group"]
        folder = root/"arms"/name/name
        path = folder/"harness.sqlite3"
        if not path.exists():
            require(not seal, "missing sealed campaign")
            arms[group] = dict(status="NOT_RUN")
            continue
        with closing(sqlite3.connect(path.resolve().as_uri()+"?mode=ro",uri=True)) as db:
            db.execute("BEGIN")
            task,state = map(json.loads,db.execute("SELECT spec,state FROM campaign WHERE id=1").fetchone())
            rows = [json.loads(r) for r, in db.execute("SELECT record FROM experiments ORDER BY iteration")]
            events = [dict(at=t, experiment=e, phase=p, action=a, details=json.loads(d)) for t,e,p,a,d in
                      db.execute("SELECT at,experiment,phase,action,details FROM events ORDER BY id")]
        expected = dict(spec["task"],campaign_id=name,provider="local_policy" if group=="G0" else "openai_compatible")
        arm = dict(GROUPS[group],search_seed=cell["seed"],sampling=spec["sampling"])
        campaign = state["campaign"]
        require(task==expected and state["inputs"]==spec["inputs"]
                and state["study"]==dict(batch=batch,comparison=arm,skills=[])
                and campaign["max_wall_seconds"]==spec["wall"]
                and campaign["comparison_hash"]==digest(state["study"])
                and digest(campaign)==state["campaign_hash"], "cross-batch or arm drift")
        if group!="G0":
            require(campaign["provider_fingerprint"]==digest(spec["provider"]), "provider drift")
        controls.add(digest({k:v for k,v in campaign.items() if k not in (
            "campaign_id","comparison_hash","provider_fingerprint","task_fingerprint")}))
        if seal:
            require(digest(rows)==seal["winners"][name]["history"], "sealed history changed")
        if rows and rows[0]["promotion_status"]=="BASELINE":
            initial.add(digest([rows[0]["manifest"],[(s["seed"],s["checkpoint_hash"],s["metrics"])
                                                    for s in rows[0]["trials"]],rows[0]["confirmation"]]))
        report = summarize(folder,rows,group,cell["seed"],gpu_price)
        require(report["metrics"]["requests"]==state["calls"] and
                math.isclose(report["metrics"]["device_seconds"],state["seconds"],abs_tol=1e-5),
                "request or device accounting mismatch")
        models.update(c["reported_model"] for c in report["calls"] if c.get("reported_model"))
        arms[group] = dict(**report, status=state["status"], termination=state.get("reason"),
            active=state["active"], limits=state["campaign"], events=events, interventions=state.get("interventions"),
            started=state.get("started_at"), ended=state.get("ended_at"), device_ledger=state["seconds"])
    ready = bool(seal and len(initial)==1 and len(controls)==1 and len(models)<=1 and all(
        a["status"]=="COMPLETED" and a["curve"] and a["curve"][0]["best_so_far_ndcg10"] is not None
        and a["metrics"]["valid_candidates"] and (g=="G0" or any(
            c["operation"]=="plan_architecture" and c["status"]=="OK" for c in a["calls"]))
        for g,a in arms.items()))
    differences = {}
    if ready:
        for left,right in (("G0","G1"),("G1","G2")):
            if left in arms and right in arms:
                a,b = arms[left]["metrics"], arms[right]["metrics"]
                differences[f"{right}-{left}"] = {k:b[k]-a[k] if None not in (a[k],b[k]) else None
                    for k in a if k.endswith("_rate") or k in ("best_so_far_ndcg10","gain_per_device_hour",
                        "first_improvement_device_seconds","cost_per_valid_candidate")}
    return dict(batch=batch, arms=arms, sealed=bool(seal), baseline_fingerprints=sorted(initial),
                control_fingerprints=sorted(controls), descriptive_differences=differences,
                reported_models=sorted(models), inference="EXPLORATORY_ONLY" if ready else "INCONCLUSIVE")


if __name__=="__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("root",type=Path)
    p.add_argument("--out",required=True,type=Path)
    p.add_argument("--gpu-hour-usd",type=float)
    args = p.parse_args()
    data = audit(args.root,args.gpu_hour_usd)
    with args.out.open("x",encoding="utf-8") as f:
        f.write(dump(data)+"\n")
