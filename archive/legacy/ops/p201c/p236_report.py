"""Reconstruct frozen P23.6 treatment and report denominators, never send a request."""
from collections import Counter
from pathlib import Path
import json
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import p236 as p


def analyze():
    p.main(["--audit"])
    reports = {}
    calls = []
    for cell in p.freeze(p.materials())["cells"]:
        key = cell["id"]
        label,task,arm = key
        item = json.loads((p.RUN/key/"result.json").read_bytes())
        receipts = item["receipts"]
        calls.extend(receipts)
        last = receipts[-1]
        target = p.FACTS[label][item["target"]]
        decision = item["decision"]
        review = item["review"]
        done = item["status"]=="COMPLETED"
        p.check(done == bool(decision))
        finding = last.get("finding") if done else None
        if done and task=="Q":
            p.check(finding is not None)
        if not done:
            p.check(last["settlement"]=="ESTIMATED")
        visible = item["target"] in item["delivered"]
        name = decision["name"] if done else None
        params = decision["parameters"] if done else {}
        reports[key] = dict(
            source=p.CASES[label][0], prefix=p.CASES[label][1]-1,
            target=target, status=item["status"], terminal=name,
            calls=len(receipts), failure_code=last.get("failure_code"),
            queries=item["queries"], hit=item["target"] in item["queries"],
            delivered=visible, cited=item["target"] in item["cited"],
            finding=finding, partial_unscored=not done and "finding" in last,
            flags=review["flags"] if done and review else [],
            judgment=("TECHNICAL_MISSING" if not done else review["status"] if review else "NOT_ASKED"),
            direction_match=(finding["direction"]==p.facts.direction(target["delta"]) if finding else None),
            evidence_id=decision["evidence_ids"] if done else [],
            change=params.get("change"), public_purpose=decision["purpose"] if done else None,
            novelty=params.get("novelty_check"), observation=params.get("hypothesis",{}).get("observation"))
    summaries={}
    for group in ("FB","QA","QB","QC"):
        items = [r for k,r in reports.items() if k[1:]==group]
        p.check(len(items)==6)
        summaries[group] = dict(slots=len(items), complete=sum(bool(r["terminal"]) for r in items),
            queries=sum(bool(r["queries"]) for r in items), hit=sum(r["hit"] for r in items),
            delivered=sum(r["delivered"] for r in items), cited=sum(r["cited"] for r in items),
            direction_match=sum(r["direction_match"] is True for r in items) if group!="FB" else None,
            judgments=dict(Counter(r["judgment"] for r in items)),
            flags=dict(Counter(f for r in items for f in r["flags"])))
    usage={k:sum(c[k] for c in calls) for k in ("input_tokens","output_tokens","cache_hit_tokens","cache_miss_tokens")}
    results=dict(batch=p.digest(p.freeze(p.materials())),groups=summaries,trajectories=reports,
                 budget=p.lb.totals(calls),usage=usage,model=sorted(set(c["reported_model"] for c in calls)),
                 fingerprint=sorted(set(c["system_fingerprint"] for c in calls)))
    path=p.DOC/"results.json"
    if path.exists():
        p.check(json.loads(path.read_bytes())==results)
    else:
        p.save(path,results)
    print(json.dumps([summaries,usage,p.sha(path)],ensure_ascii=True))


if __name__=="__main__":
    analyze()
