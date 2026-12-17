"""Validate a sealed local study and export aggregate evidence without private inputs."""
import argparse
from contextlib import closing
import hashlib
import json
from pathlib import Path
import sqlite3


def read(file):
    return json.loads(file.read_text(encoding="utf-8"))


def digest(data):
    return hashlib.sha256(json.dumps(data,ensure_ascii=False,sort_keys=True,indent=2,
                                    allow_nan=False).encode()).hexdigest()


def check(flag,label):
    if not flag:
        raise ValueError(label)


def audit(root,results):
    batch=read(root/"batch.json")
    sealed=read(root/"sealed.json")
    analysis=read(results/"analysis.json")
    check(digest(batch)==sealed["batch"]==analysis["batch"],"mixed batch")
    for path,sha in batch["source"].items():
        check(hashlib.sha256((root/"frozen-code"/path).read_bytes()).hexdigest()==sha,"frozen source drift")
    baseline=None
    expected={}
    findings=[]
    for cell in batch["cells"]:
        name=cell["id"]
        arm=batch["groups"][cell["group"]]
        base=root/"arms"/name
        folder=base/name
        with closing(sqlite3.connect((folder/"harness.sqlite3").resolve().as_uri()+"?mode=ro",uri=True)) as db:
            rows=[json.loads(r) for r, in db.execute("SELECT record FROM experiments ORDER BY iteration")]
            state=json.loads(db.execute("SELECT state FROM campaign").fetchone()[0])
        check(digest(rows)==sealed["winners"][name]["history"],"history changed")
        check(state["status"]=="COMPLETED","unfinished")
        stamp=digest([rows[0]["manifest"],[v["metrics"] for v in rows[0]["trials"]],rows[0]["confirmation"]])
        if baseline is None:
            baseline=stamp
        check(stamp==baseline,"unpaired baseline")
        with closing(sqlite3.connect((base/"knowledge.sqlite3").resolve().as_uri()+"?mode=ro",uri=True)) as db:
            ids={k for k, in db.execute("SELECT id FROM episodes")}
            check(ids=={r["experiment_id"] for r in rows},"mixed or missing knowledge")
            statuses=list(db.execute("SELECT status,count(*) FROM skills GROUP BY status"))
            if arm["distill"]=="STATIC":
                check(not statuses,"unexpected skill evolution")
        views=[]
        for row in rows[1:]:
            inj=row["injection"]
            allowed=inj["legal_changes"]
            parent=rows[row["parent_iteration"]]
            key=digest(parent["manifest"])
            check(expected.setdefault(key,allowed)==allowed,"different intervention menu")
            if row.get("change"):
                check(row["change"] in allowed,"outside registered space")
            sources=row["memory_retrieval"]["references"]
            transfer=batch["transfer"].get(cell["variant"],{})
            imported=[x["id"] for x in transfer.get("references",[])]
            check(set(sources)<=ids|set(imported),"knowledge crossover")
            check(row["used_skills"]==inj["skills"],"skill exposure")
            if not arm["memory"] and not imported:
                check(not sources and not inj["recent"] and not inj["retrieved"],"unexpected retrieval")
            for file in (folder/row["experiment_id"]).glob("*context*.json"):
                ctx=read(file)
                check(len(json.dumps(ctx,ensure_ascii=False,sort_keys=True,indent=2).encode())<=batch["task"]["context_bytes"],"context overflow")
                check(not any(x in str(ctx) for x in ("labels.tsv","final_test","test_labels","test_metrics")),
                      "private reference")
                if not arm["memory"] and not imported:
                    check(not ctx["recent_experiments"] and not ctx["retrieved_memory"]
                        and not ctx.get("stagnation_review"),"unexpected history in prompt")
            views.append(dict(iteration=row["iteration"],recent=inj["recent"],retrieved=inj["retrieved"],
                references=sources,skills=inj["skills"],legal_count=len(allowed),choice=row.get("change"),
                source=row["git_commit"],gates={g:v["status"] for g,v in row["verification"].items()},
                trial_metrics=[v["metrics"] for v in row["trials"]],decision=row["promotion_status"]))
        report=next(r for r in analysis["individual"] if r["campaign"]==name)
        check(report["main"]["llm_calls"]==state["calls"],"calls")
        if cell["group"]=="G0":
            check(not state["calls"],"random provider charge")
        findings.append(dict(campaign=name,episodes=len(ids),skills=statuses,views=views,
            study=report["study_decision"],study_runs=report["study"]["training_runs"]))
    return dict(batch=digest(batch),baseline_fingerprint=baseline,git=batch["git"],cells=findings,
                scoring="offline engineering checks",training_seeds=batch["task"]["random_seeds"],
                protocol=batch["task"]["protocol"],sampling=batch["sampling"],hidden=batch["hidden"])


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("root",type=Path)
    p.add_argument("results",type=Path)
    p.add_argument("--out",type=Path,required=True)
    a=p.parse_args()
    outcome=audit(a.root,a.results)
    a.out.parent.mkdir(exist_ok=True,parents=True)
    with a.out.open("x",encoding="utf-8") as f:
        json.dump(outcome,f,indent=2)
    print("PASS",a.root,len(outcome["cells"]))
