"""Offline P23.5 analysis. Review labels remain separate from measured behavior."""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import p235 as probe


def report():
    probe.main(["--audit"])
    cases = probe.materials()
    labels = json.loads((probe.DOC / "review.json").read_bytes())
    plan = probe.freeze(cases)
    records = {}
    calls = []
    for cell in plan["cells"]:
        key = cell["id"]
        case, task, arm = key
        data = json.loads((probe.RUN / key / "result.json").read_bytes())
        target = data["target"]
        raw = cases[case][1][target]
        action = data["decision"]
        probe.check(action["name"] == "submit")
        p = action["parameters"]
        observed, note = labels[key]
        wanted = "SUPPORTED" if raw["paired_delta"] > 0 else "CONTRADICTED"
        probe.check((task == "F") == (observed == "NA"))
        probe.check(arm == "B" or not data["queries"])
        if arm == "B":
            _, v = probe.make_view(cases[case], arm, [])
            probe.check("recall" in v["tools"] and v["remaining_budget"]["tools"] == 4)
        if arm == "C":
            _, b = probe.make_view(cases[case], "B", [target])
            _, c = probe.make_view(cases[case], "C", [target])
            probe.check(b["action_evidence"] == c["action_evidence"])
        records[key] = dict(target=target, actual_delta=raw["paired_delta"], prior_change=raw["change"],
            queries=data["queries"], delivered=data["delivered"], cited=data["cited"], change=p["change"],
            observation=p["hypothesis"]["observation"], novelty=p["novelty_check"],
            expected=wanted if task=="Q" else None, judgment=observed if task=="Q" else None,
            claim_correct=(observed==wanted) if task=="Q" else None, review=note)
        calls.extend(data["receipts"])
    probe.check(set(labels) == set(records) and len(records) == 18)
    differences = {}
    for a,b in ("AB","AC","BC"):
        differences[a+b] = [k[:2] for k in records if k[-1]==a and
                            records[k]["change"] != records[k[:2]+b]["change"]]
    metrics = {}
    for arm in "ABC":
        r = [v for k,v in records.items() if k[-1]==arm]
        metrics[arm] = dict(queries=sum(bool(v["queries"]) for v in r),
            hits=sum(v["target"] in v["queries"] for v in r),
            delivered=sum(v["target"] in v["delivered"] for v in r),
            cited=sum(v["target"] in v["cited"] for v in r),
            answers={x:sum(v["judgment"]==x for v in r) for x in ("SUPPORTED","UNKNOWN","OMITTED","CONTRADICTED")},
            correct=sum(v["claim_correct"] is True for v in r))
    usage = {k:sum(c[k] for c in calls) for k in ("input_tokens","output_tokens","cache_hit_tokens","cache_miss_tokens")}
    result = dict(batch=probe.digest(plan), cases=records, different_interventions=differences,
                  metrics=metrics, usage=usage, budget=probe.lb.totals(calls))
    path = probe.DOC / "results.json"
    if path.exists():
        probe.check(json.loads(path.read_bytes()) == result)
    else:
        probe.save(path, result)
    print(json.dumps([metrics,differences,usage,probe.sha(path)]))


if __name__ == "__main__":
    report()
