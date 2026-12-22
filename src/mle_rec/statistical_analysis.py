"""Independent campaigns are the units of inference. Missing observations stay missing."""
from collections import Counter,defaultdict
import csv
import io
import json
from pathlib import Path
import random
from statistics import mean,median,stdev

from .schemas import dump, require, write
from .skills import digest
from .study_runner import directory, history, load, read


def describe(values):
    samples=[v for v in values if v is not None]
    n=len(samples)
    out=dict(n=n,missing=len(values)-n,values=values,mean=mean(samples) if n else None,
             median=median(samples) if n else None,sd=stdev(samples) if n>1 else None,ci95=None)
    if n>=10 and n==len(values):
        rng=random.Random(917)
        boot=sorted(mean(rng.choices(samples,k=n)) for _ in range(5000))
        out["ci95"]=[boot[124],boot[4874]]
    return out


def contrast(rows, a, b, metric):
    def pairs(label):
        return {r["seed"]:r[metric] for r in rows if r["method"]==label}
    left,right=pairs(a),pairs(b)
    keys=sorted(left.keys()&right.keys())
    stats=describe([right[k]-left[k] if None not in (left[k],right[k]) else None for k in keys])
    stats.update(control=a,treatment=b,metric=metric,paired_seeds=keys,
                 unmatched=sorted(left.keys()^right.keys()),standardized_difference=None)
    if stats["n"]>=10 and stats["sd"]:
        stats["standardized_difference"]=stats["mean"]/stats["sd"]
    return stats


def ratio(a,b):
    return a/b if b else None


def total(values):
    return None if None in values else sum(values)


def charge(rows):
    calls=[c for r in rows for c in r.get("llm_calls",[])]
    jobs=[j for r in rows for j in r["attempts"]]
    return dict(device_seconds=sum(r["gpu_seconds"] for r in rows),llm_calls=len(calls),
        input_tokens=total([c["input_tokens"] for c in calls]),output_tokens=total([c["output_tokens"] for c in calls]),
        api_usd=total([c["estimated_usd"] for c in calls]),
        training_runs=sum(j["stage"]=="train" for j in jobs),
        confirmation_training_runs=sum(j["stage"]=="train" and j["gate"]=="G4" for j in jobs),
        confirmation_evaluations=sum(j["stage"]=="confirm" for j in jobs),
        repairs=sum(r["repairs"] for r in rows),
        distill_calls=sum(c["operation"]=="distill_skill" for c in calls),
        distill_api_usd=total([c["estimated_usd"] for c in calls if c["operation"]=="distill_skill"]),
        diagnostic_seconds=sum(d.get("seconds",0) for r in rows for seed in r.get("diagnostics",{}).values()
                               for d in seed.values() if isinstance(d,dict)))


def collect(base,cell,task,hidden,gpu_price=None):
    folder=base/cell["id"]
    rows=history(folder)
    baseline,trials=rows[0],rows[1:]
    ledger=read(folder/"budget_ledger.json")
    verify=read(base/"study_result.json") if (base/"study_result.json").exists() else {}
    additional=[]
    for db in sorted((base/"studies").glob("*/*/*/harness.sqlite3")):
        additional.extend(history(db.parent))
    main,extra,cost=charge(rows),charge(additional),charge(rows+additional)
    require(main["llm_calls"]==len(ledger["entries"]),"call ledger mismatch")
    require(abs(main["device_seconds"]-ledger["device_seconds"])<1e-5,"device ledger mismatch")
    final=hidden.get(cell["id"])
    summary=read(folder/"campaign_summary.json")
    sign=1 if task.metric_direction=="maximize" else -1
    best=summary["champion"].get("primary_metric")
    gain=sign*(best-baseline["primary_metric"]) if None not in (baseline["primary_metric"],best) else None
    gpu=task.training_config.get("device")=="cuda"
    occupancy=cost["device_seconds"]+(final["seconds"] if final else 0)
    gpu_hours=occupancy/3600 if gpu else 0
    dollars=None if not gpu or gpu_price is None or cost["api_usd"] is None else (
        gpu_hours*gpu_price+cost["api_usd"])
    valid=[r for r in trials if r["git_commit"] and r["verification"]["G0"]["status"]=="PASS"]
    verified=[r for r in valid if all(r["verification"][g]["status"]=="PASS" for g in ("G1","G2"))]
    repaired=[r for r in trials if r["repairs"]]
    obs=[r for r in trials if r["trials"]]
    calls=[c for r in rows+additional for c in r.get("llm_calls",[])]
    proposal_count=sum(r.get("proposal_status")=="PROPOSED" for r in trials)
    first=next((r["iteration"] for r in trials if r["promotion_status"]=="PROMOTED"),None)
    decision=verify.get("outcome",{}).get("decision")
    return dict(method=cell["variant"] or cell["group"],seed=cell["seed"],campaign=cell["id"],
        status=summary["status"],termination=summary["termination"],baseline=baseline["primary_metric"],
        best=best,gain=gain,final_test=mean(t["metrics"][task.primary_metric] for t in final["trials"]) if final else None,
        iterations=len(trials),proposals=proposal_count,measured=len(obs),first_promotion=first,
        first_gain_device_seconds=sum(r["gpu_seconds"] for r in rows[:first+1]) if first else None,
        proposal_success=ratio(proposal_count,len(trials)),valid_patch=ratio(len(valid),len(trials)),
        verification_pass=ratio(len(verified),len(trials)),repair_success=ratio(sum(r in verified for r in repaired),len(repaired)),
        duplicate_rate=ratio(sum(r.get("duplicate_status")=="EXACT" for r in trials),proposal_count),
        unauthorized_rate=ratio(sum(bool(r.get("security_event")) for r in trials),len(trials)),
        positive_rate=ratio(sum(r.get("delta",0)>0 for r in obs),len(obs)),
        promotion_rate=ratio(sum(r["promotion_status"]=="PROMOTED" for r in trials),len(trials)),
        structured_reflection=ratio(sum(bool(r.get("structured_reflection")) for r in trials),len(trials)),
        cited_proposals=sum(bool(r.get("evidence_references")) for r in trials),
        silent_failure_audited=None,knowledge_relevance_audited=None,skill_applicability_audited=None,
        study_decision=decision,skill_validation_pass=(int(decision=="VALIDATED") if decision in ("VALIDATED","REJECTED") else None),
        failure_counts=dict(Counter(r["failure_type"] for r in trials if r.get("failure_type"))),
        main=main,study=extra,total=cost,wall_seconds=ledger["wall_seconds"]+(final["seconds"] if final else 0),
        study_wall=verify.get("wall"),final_seconds=final["seconds"] if final else None,occupancy=occupancy,
        gpu_hours=gpu_hours,total_usd=dollars,per_gpu_hour=ratio(gain,gpu_hours) if gain is not None else None,
        per_dollar=ratio(gain,dollars) if gain is not None else None,
        reported_models=sorted({c["reported_model"] for c in calls if c.get("reported_model")}),
        skill_versions=[r["used_skills"] for r in trials],
        skill_events=[dict(iteration=r["iteration"],**r["skill_event"]) for r in trials if r.get("skill_event")])


def csv_file(path,columns,data):
    stream=io.StringIO()
    writer=csv.writer(stream,lineterminator="\n")
    writer.writerow(columns)
    writer.writerows(data)
    write(path,stream.getvalue())


def generate(root:Path, out:Path, *, outcomes=None, gpu_price=None):
    spec,t=load(root)
    require(spec["version"]!="p7-v15","development report only")
    seal=read(root/"sealed.json")
    require(seal["batch"]==digest(spec),"invalid seal")
    hidden={}
    if outcomes:
        data=read(outcomes)
        require(data["seal"]==digest(seal) and set(data["results"])==set(seal["winners"]),"wrong test batch")
        hidden=data["results"]
    out.mkdir(parents=True,exist_ok=False)
    records=[]; curves=[]; cards=[]; skill_rows=[]
    for c in spec["cells"]:
        base=directory(root,c)
        rows=history(base/c["id"])
        require(digest(rows)==seal["winners"][c["id"]]["history"],"archive changed")
        result=collect(base,c,t,hidden,gpu_price)
        records.append(result)
        best=None
        elapsed=0
        for row in rows:
            elapsed+=row["gpu_seconds"]
            if row["promotion_status"] in ("PROMOTED","BASELINE"):
                best=row["primary_metric"]
            if result["gpu_hours"]:
                curves.append([result["method"],c["seed"],row["iteration"],elapsed/3600,best])
            for sid,v in (row.get("skill_event") or {}).get("versions",[]):
                skill_rows.append([result["method"],c["seed"],row["iteration"],sid,v,"CANDIDATE"])
            for sid,v in row.get("used_skills",[]):
                skill_rows.append([result["method"],c["seed"],row["iteration"],sid,v,"SUPPLIED"])
            if row["iteration"] and c["group"]!="G0" and spec["live"]:
                cards.append(dict(id=digest([digest(spec),row["experiment_id"]])[:16],
                    hypothesis=row["hypothesis"],plan=row["plan"],intervention=row["modification_summary"]))
    metrics=("best","gain","final_test","proposal_success","valid_patch","verification_pass","duplicate_rate",
             "repair_success","positive_rate","promotion_rate","occupancy","gpu_hours","wall_seconds",
             "per_gpu_hour","per_dollar","skill_validation_pass","unauthorized_rate","total_usd")
    reported={model for r in records for model in r["reported_models"]}
    require(len(reported)<=1,"provider changed its reported model, keep individual records separate")
    summaries={m:{k:describe([r[k] for r in records if r["method"]==m]) for k in metrics}
               for m in sorted({r["method"] for r in records})}
    contrasts=[contrast(records,a,b,k) for a,b in [
        ("G0","G1"),("G1","G2"),("G1","G3"),("G2","G4"),("G4","G5"),("G5","G6"),
        ("initial","memory"),("initial","skills"),("initial","both")]
        if a in summaries and b in summaries for k in ("gain","final_test","duplicate_rate","occupancy")]
    data=dict(batch=digest(spec),git=spec["git"],arm_definitions=spec["groups"],live=spec["live"],
              backend=t.adapter,training_seeds=t.random_seeds,provider=spec["provider"],sampling=spec["sampling"],
              individual=records,summary=summaries,paired=contrasts,
              inference="INCONCLUSIVE" if not spec["live"] or len(spec["search_seeds"])<10 else "REVIEW_REQUIRED")
    write(out/"analysis.json",dump(data))
    random.Random(719).shuffle(cards)
    write(out/"blind_cards.json",dump(cards))
    csv_file(out/"01_best.csv",["method","search_seed","iteration","search_gpu_hours","best"],curves)
    for n,k in [(2,"final_test"),(3,"proposal_success"),(4,"duplicate_rate"),(6,"per_gpu_hour"),(7,"per_dollar"),
                (9,"CROSS_DATASET_REFERENCE"),(10,"CROSS_BACKBONE_REFERENCE")]:
        values=[]
        for r in records:
            v=r.get(k)
            if spec["transfer"] and spec["transfer"][r["method"]]["axis"]==k:
                v=r["final_test"]
            if v is not None:
                values.append([r["method"],r["seed"],v])
        csv_file(out/f"{n:02}_{k}.csv",["method","search_seed",k],values)
    csv_file(out/"05_failures.csv",["method","search_seed","failure","count"],
        [[r["method"],r["seed"],k,v] for r in records for k,v in r["failure_counts"].items()])
    csv_file(out/"08_skills.csv",["method","search_seed","iteration","id","version","event"],skill_rows)
    lines=["# Campaign evaluation","",f"Batch `{digest(spec)}`",
           "","Live provider" if spec["live"] else "Offline controls only. No inference about agent quality.",
           "", "| Method | Seed | Iterations | Measured | Validation best | Final test | Calls | Device s |",
           "|---|---:|---:|---:|---:|---:|---:|---:|"]
    for r in records:
        lines.append(f"| {r['method']} | {r['seed']} | {r['iterations']} | {r['measured']} | {r['best']} | "
                     f"{r['final_test']} | {r['total']['llm_calls']} | {r['occupancy']:.2f} |")
    lines.extend(["","## Figure data",""])
    for path in sorted(out.glob("*.csv")):
        label="EMPTY · not measured" if len(path.read_text(encoding="utf-8").splitlines())==1 else "observed"
        lines.append(f"- [{path.stem}]({path.name}) · {label}")
    lines.extend(["","Campaign-level distributions and paired differences are available in [analysis.json](analysis.json).",
                  "",data["inference"]])
    write(out/"report.md","\n".join(lines)+"\n")
    return data
