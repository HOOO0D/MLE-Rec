"""Atomic derived campaign views. SQLite and the worker receipts remain authoritative."""
from collections import Counter
import csv
from io import StringIO
import json
from pathlib import Path
import time

from .campaign import accounting
from .schemas import dump, write


def export_campaign(root, task, state, rows):
    spec = state["campaign"]
    def save(name, value):
        write(root/(name+".json"),dump(value))
    champion = rows[state["champion"]] if state["champion"] is not None else {}
    manifest = {k:champion.get(k) for k in ("experiment_id","git_commit","manifest","parent_commit",
        "primary_metric","secondary_metrics","protocol_hash")}
    manifest["checkpoints"] = [{k:t[k] for k in ("seed","checkpoint_hash","metrics")} for t in champion.get("trials",[])]
    save("champion_manifest",manifest)
    history, diagnostics, memory, skills, calls = [],[],[],[],[]
    curve = StringIO()
    writer = csv.writer(curve,lineterminator="\n")
    cny = task.provider == "deepseek"
    cost_field = "cumulative_estimated_cny" if cny else "cumulative_estimated_usd"
    writer.writerow(["iteration","candidate","best_so_far","reserved_device_seconds","api_calls",
                     "cumulative_tokens",cost_field,"failure","repeated_proposal_rate","new_skills"])
    seconds, repeats, best = 0.,0,None
    for i,r in enumerate(rows):
        seconds += r["gpu_seconds"]
        if r["promotion_status"] in ("BASELINE","PROMOTED"):
            best = r["primary_metric"]
        repeats += int(r.get("novelty",{}).get("status")=="EXACT")
        event = r.get("skill_event") or {}
        for c in r.get("llm_calls",[]):
            calls.append(dict(c,iteration=i))
        totals = accounting(rows[:i+1])
        writer.writerow([i,r["primary_metric"],best,seconds,len(calls),
                         None if totals["missing_tokens"] else totals["tokens"],
                         totals.get("cny", {}).get("estimated_cny", 0) if cny else totals["estimated_usd"],
                         r.get("failure_type"),repeats/i if i else None,len(event.get("versions",[]))])
        keys = ("experiment_id","iteration","phase","hypothesis","modification_summary","change",
            "parent_experiment_id","parent_commit","git_commit","patch_hash","primary_metric",
            "secondary_metrics","execution_status","promotion_status","failure_type","reason","repairs",
            "training_time","gpu_seconds","peak_gpu_memory","provider_calls","reflection","reflection_failure","duplicate_status",
            "memory_retrieval_trace","used_skills","evidence_references","new_memory_items","skill_event")
        item = {k:r.get(k) for k in keys}
        if "method" in r:
            item.update(method=r["method"], method_sha256=r["method_sha256"],
                        parent_method_sha256=r.get("parent_method_sha256"),
                        sampling_witnesses=r.get("sampling_witnesses",{}))
        item.update(gates={k:v["status"] for k,v in r["verification"].items()},
                    trials=[dict(seed=x["seed"],metrics=x["metrics"],checkpoint_hash=x["checkpoint_hash"])
                            for x in r["trials"]],usage=accounting([r]))
        history.append(json.dumps(item,ensure_ascii=False,allow_nan=False))
        diagnostics.append(dict(iteration=i, seeds=list(r.get("diagnostics",{})),
                                parameters=r["parameters"],delta=r.get("delta"),gates=item["gates"],
                                comparisons=r.get("comparisons",{})))
        memory.append(dict(iteration=i,trace=item["memory_retrieval_trace"],evidence=item["evidence_references"],
                           new=item["new_memory_items"],duplicate=item["duplicate_status"]))
        skills.append(dict(iteration=i,used=item["used_skills"],event=event,skip=r.get("distillation_skip")))
    write(root/"experiment_history.jsonl","".join(line+"\n" for line in history))
    write(root/"best_so_far.csv",curve.getvalue())
    save("memory_summary",memory)
    save("diagnostic_summary",diagnostics)
    save("skill_evolution_history",skills)
    totals = accounting(rows)
    save("budget_ledger",dict(entries=calls,totals=totals,device_seconds=state["seconds"],
         wall_seconds=max(0,state.get("ended_at",time.time())-state["started_at"]),
         limits={k:v for k,v in spec.items() if k.startswith("max_")},accounting=spec["accounting"]))
    summary = dict(campaign=task.campaign_id,stage=spec["stage"],fingerprint=state["campaign_hash"],
        status=state["status"],termination=state.get("reason") or state.get("provider_error"),
        baseline=rows[0]["primary_metric"] if rows else None, champion=manifest,
        initial=state.get("initial"),evaluation="validation only",calls=totals,
        completed=sum(r["phase"]=="COMPLETED" for r in rows[1:]),
        measured=sum(bool(r["trials"]) for r in rows[1:]),interventions=state["interventions"],
        failures=dict(Counter(r["failure_type"] for r in rows if r.get("failure_type"))))
    if cny:
        from .live_budget import summary as batch_budget
        role = state["study"]["comparison"]["role"]
        view = batch_budget(root)
        summary["budget"] = dict(view["roles"][role], role=role, live=view["live"], currency="CNY",
                                 limits=view["limits"]["roles"][role], pricing=view["limits"]["pricing"])
    if any("method" in r for r in rows):
        summary["training_methods"] = [{k:r.get(k) for k in ("experiment_id","parent_method_sha256",
                                        "method","method_sha256")} for r in rows]
    save("campaign_summary",summary)
    return ["", "## Campaign", "", "Validation only. Costs are local estimates. Missing usage is unknown.",
            "", "~~~json",dump(summary),"~~~"]
