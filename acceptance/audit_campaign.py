"""Read-only campaign checks. Publish only aggregate measurements and version references."""
import argparse
from collections import Counter
from contextlib import closing
import csv
import hashlib
import json
from pathlib import Path
import sqlite3
import xml.etree.ElementTree as ET


def verify(condition, label):
    if not condition:
        raise ValueError(label)


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def fingerprint(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def local_path(raw, root):
    # Map an archived WSL path to this checkout without opening arbitrary external files.
    suffix = Path(raw).parts
    index = suffix.index(root.name)
    path = root.joinpath(*suffix[index+1:]).resolve()
    verify(root.resolve() in path.parents, "invalid archive path")
    return path


def audit(root: Path):
    spec = read(root/"campaign_spec.json")
    summary = read(root/"campaign_summary.json")
    ledger = read(root/"budget_ledger.json")
    curve = list(csv.DictReader((root/"best_so_far.csv").read_text().splitlines()))
    history = [json.loads(line) for line in (root/"experiment_history.jsonl").read_text(
        encoding="utf-8").splitlines()]
    verify(len(curve)==len(history)==summary["completed"]+1, "incomplete campaign history")
    verify(summary["status"] in ("COMPLETED","FAILED"),"stage is still active")
    verify(len(ledger["entries"])<=spec["max_api_calls"] and ledger["wall_seconds"]<=spec["max_wall_seconds"]
           and ledger["device_seconds"]<=spec["max_gpu_seconds"], "over budget")
    verify([c["id"] for c in ledger["entries"]]==list(range(1,len(ledger["entries"])+1)), "call sequence")
    champion = history[0]
    evidence = []
    with closing(sqlite3.connect((root.parent/"knowledge.sqlite3").resolve().as_uri()+"?mode=ro", uri=True)) as db:
        for i,r in enumerate(history):
            eid=r["experiment_id"]
            record=read(root/eid/"record.json")
            row=db.execute("SELECT facts FROM episodes WHERE id=? AND campaign=?", (eid,root.name)).fetchone()
            verify(row and json.loads(row[0])["verification"]==record["verification"], "memory mismatch")
            verify(r["phase"]=="COMPLETED" and r["iteration"]==i and (not i or
                   (r["parent_commit"]==champion["git_commit"] and
                    r["parent_experiment_id"]==champion["experiment_id"])), "lineage")
            if record.get("source"):
                folder=local_path(record["source"],root)
                for name,sha in record["manifest"].items():
                    verify(fingerprint(folder/name)==sha,"source changed")
            for trial in record["trials"]:
                verify(fingerprint(local_path(trial["checkpoint"],root))==trial["checkpoint_hash"],"checkpoint changed")
            if r["promotion_status"]=="PROMOTED":
                verify(all(status=="PASS" for status in r["gates"].values()), "promotion bypass")
                champion=r
            verify(float(curve[i]["best_so_far"])==champion["primary_metric"], "best-so-far mismatch")
            if i and r["trials"]:
                verify(all(r["gates"][g]=="PASS" for g in ("G0","G1","G2")), "gate bypass")
                verify({"verify","train","evaluate"}<={s["stage"] for s in record["isolation"] if
                       s["blocked"] and s["credentials_absent"] and s["write_denied"]}, "missing isolation")
            if r["skill_event"]:
                for sid,version in r["skill_event"]["versions"]:
                    data=db.execute("SELECT data FROM skills WHERE id=? AND version=?", (sid,version)).fetchone()
                    verify(data and json.loads(data[0])["validation_status"]=="CANDIDATE",
                           "unexpected skill status at acceptance")
            for attempt in record["attempts"]:
                receipt=read(local_path(attempt["directory"],root)/"receipt.json")
                verify(attempt["status"]==receipt["status"] and attempt["seconds"]==receipt["seconds"],
                       "worker receipt mismatch")
            evidence.append({**{k:r[k] for k in ("iteration","git_commit","parent_commit","patch_hash",
                "primary_metric","trials","promotion_status","failure_type","gates","repairs","usage",
                "skill_event","used_skills","duplicate_status","evidence_references","new_memory_items")},
                "component":(r.get("change") or {}).get("variable"),
                "calls":[{key:call.get(key) for key in ("id","operation","status","classification",
                        "http_status","input_tokens","output_tokens","estimated_usd")}
                        for call in record.get("llm_calls",[])],
                "structured_reflection":bool(record.get("structured_reflection")),
                "diagnostic_seeds":list(record.get("diagnostics",{}))})
        skills=[dict(id=s,version=v,status=status) for s,v,status in db.execute(
            "SELECT id,version,status FROM skills WHERE scope=?",
            (json.loads(row[0])["scope"],))]
    verify(champion["git_commit"]==summary["champion"]["git_commit"],"champion mismatch")
    return dict(stage=spec["stage"],name=root.name,archive=root.parent.name,
        prompt=spec["prompt_version"],status=summary["status"],
        termination=summary["termination"],fingerprint=summary["fingerprint"],iterations=summary["completed"],
        measured=summary["measured"],interventions=summary["interventions"],baseline=summary["baseline"],
        champion=champion["iteration"],wall_seconds=ledger["wall_seconds"],seconds=ledger["device_seconds"],
        usage=dict(ledger["totals"],estimated_usd=None if ledger["totals"]["missing_cost"] else
                   ledger["totals"]["estimated_usd"]),api_statuses=Counter(c["status"] for c in ledger["entries"]),
        skills_at_audit=skills,records=evidence,validation_protocol=spec["evaluation_protocol"])


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("roots",type=Path,nargs="+")
    p.add_argument("--output",type=Path)
    p.add_argument("--tests",type=Path)
    args=p.parse_args()
    studies=[audit(r) for r in args.roots]
    totals=dict(calls=sum(s["usage"]["calls"] for s in studies),wall_seconds=sum(s["wall_seconds"] for s in studies),
                known_tokens=sum(s["usage"]["tokens"] for s in studies),
                missing_usage=sum(s["usage"]["missing_tokens"] for s in studies))
    verify(totals["calls"]<=85 and totals["wall_seconds"]<=7200, "aggregate budget")
    result=dict(totals=totals,studies=studies)
    if args.tests:
        suite=ET.parse(args.tests).getroot().find("testsuite")
        result["tests"]={k:suite.get(k) for k in ("tests","failures","errors","skipped","time")}
    if args.output:
        args.output.parent.mkdir(exist_ok=True,parents=True)
        for root,study in zip(args.roots,studies):
            filename=study["archive"]+"-"+study["stage"].lower()+".csv"
            with (args.output.parent/filename).open("xb") as target:
                target.write((root/"best_so_far.csv").read_bytes())
        with args.output.open("x",encoding="utf-8") as f:
            json.dump(result,f,indent=2,allow_nan=False)
            f.write("\n")
    print(totals,[(s["stage"],s["iterations"],s["measured"],s["champion"]) for s in studies])
