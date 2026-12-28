"""P21 descriptive replay. Standard library, no model, no training, no writes."""
import argparse
from collections import Counter, defaultdict
from decimal import Decimal
from hashlib import sha256
import json
from pathlib import Path
import sqlite3
from statistics import fmean

ROOT = Path(__file__).resolve().parents[2]
DOC = ROOT / "docs/p21"
FULL = {"D5": "j5-b5dfee0ba5", "D5.2": "j52-64e2862dd3", "D5.4": "j54-4ec987f599"}
STRUCTURED = {"D5.3", "D5.3.1", "D5.4"}
SEEDS = ("42", "43", "44")


def check(value, label):
    if not value:
        raise ValueError(label)


def read(p, expected):
    raw = p.read_bytes()
    check(sha256(raw).hexdigest() == expected, "input digest drift: " + p.name)
    return json.loads(raw)


def normalize(tag, d):
    if tag == "C-first":
        check(d["completed_research_rounds"] == 0, tag)
        return d["controller"]["status"], []
    if tag == "C-second":
        arm = d["arms"]["main"]
        return arm["state"]["status"], arm["rounds"]
    if "branches" in d:
        arm = d["branches"]["main"]
        return ("INTERRUPTED" if d["outcome"].get("interrupted") else arm["status"]), arm["rounds"]
    return d["status"], d["rounds"]


def measurement(rows, r):
    def points(row):
        check(set(row["per_seed"]) == set(SEEDS), "incomplete seeds")
        return [row["per_seed"][s]["NDCG@10"] for s in SEEDS]
    scores, base = points(r), points(rows[r["parent"]])
    delta = fmean(a-b for a, b in zip(scores, base))
    return fmean(scores), delta


def groups(rows, at):
    # Retrospective same-target check only. Never pass this information to an agent.
    buckets = defaultdict(list)
    for r in rows[1:at]:
        check(r["phase"] == "COMPLETED" and r["decision"] in ("PROMOTED","REJECTED"), "prior")
        target = (r.get("change") or {}).get("variable","NEGATIVE_SAMPLING_EXPONENT")
        delta = measurement(rows, r)[1]
        buckets[target, (delta > 0)-(delta < 0), r["decision"]].append(r["iteration"])
    return sorted(ids for ids in buckets.values() if len(ids) >= 2)


def local_check(tag, d, rows):
    run = ROOT / "runs" / FULL[tag]
    report = read(run/"report/development.json", d["report_sha256"])
    check(report["live"] and report["batch"] == d["batch"], "foreign report")
    campaign, = report["campaigns"]
    db = run/"C/arms/LIVE-C_17/LIVE-C_17/harness.sqlite3"
    check(db.is_file() and not Path(str(db)+"-wal").exists(), "need closed snapshot")
    with sqlite3.connect(db.as_uri()+"?mode=ro&immutable=1", uri=True) as conn:
        archived = [json.loads(x) for x, in conn.execute("SELECT record FROM experiments ORDER BY iteration")]
    check(len(archived) == len(rows) == 7 and len(campaign["research_trace"]) == 6, "round count")
    for r, row, trace in zip(rows[1:], archived[1:], campaign["research_trace"], strict=True):
        steps = row["actions"]
        check(r["iteration"] == row["iteration"] == trace["iteration"] and
              row["research_trace"] == trace and r["change"] == row["change"], "wrong row")
        check("memory" in steps[0]["available"] and steps[-1]["status"] == "SUBMITTED", "menu")
        check([s["name"] for s in steps] == [a["name"] for a in trace["actions"]], "action mismatch")
        hits = {k for s in steps if s["name"] == "memory" and s["status"] == "OK"
                for k in s["delivered"] if k.startswith("EV:memory:")}
        cited = hits.intersection(steps[-1]["cited"])
        check(len(cited) == len(trace["cited_experiments"]) and
              trace["cited_experiments"] == r.get("cited",r.get("cited_experiments")), "citation mismatch")
        check(bool(hits) == bool(r.get("memory_summary_count") or "memory" in r.get("tools", [])), "memory")
    prompt = (run/"source/src/mle_rec/deepseek.py").read_text("utf8")
    check("Use memory to check relevant prior outcomes" in prompt and
          "Obtain a diagnosis of the parent" in prompt, "prompt reminder")


def analyze(verify_runs=False):
    sources = json.loads((DOC/"inputs.json").read_text("utf8"))
    seen, configs, batches, windows, panels, verdicts = set(), {}, [], [], [], []
    decisions, tools = Counter(), Counter()
    for tag, ref in sources.items():
        d = read(ROOT/ref["path"], ref["sha256"])
        batch = d["batch"]
        check(batch not in seen and len(batch) == 64, "duplicate batch")
        seen.add(batch)
        state, rows = normalize(tag, d)
        check([r["iteration"] for r in rows] == list(range(len(rows))), tag)
        done = [r for r in rows[1:] if r["phase"] == "COMPLETED"]
        check(done == rows[1:1+len(done)], "incomplete prefix")
        b = d.get("totals",d.get("budget"))
        check(b["unknown"] == b["reserved_calls"] == 0, "unresolved cost")
        decisions.update(r.get("decision",r.get("promotion_status")) for r in done)
        batches.append(dict(tag=tag, batch=batch, status=state, completed=len(done),
                            remainder=[r["phase"] for r in rows[1+len(done):]],
                            calls=b["calls"], tokens=b["known_tokens"], cny=str(b["estimated_cny"])))
        if tag in FULL:
            check(len(done)==6 and state=="COMPLETED", tag)
            if verify_runs:
                local_check(tag,d,rows)
            timeline, lineage = [], {0: ()}
            if tag == "D5":
                tools.update(d["tool_counts"])
            for r in done:
                i = r["iteration"]
                if tag != "D5":
                    tools.update(r["tools"])
                used = r["memory_summary_count"] > 0 if tag == "D5" else "memory" in r["tools"]
                change = r["change"]
                var = change["variable"]
                lineage[i] = lineage[r["parent"]] + ((var,change["value"]),)
                metrics = tuple(r["per_seed"][s][m] for s in SEEDS for m in ("NDCG@10","Recall@10","Hit@10"))
                check(configs.setdefault(lineage[i],metrics) == metrics, "repeated measurement drift")
                cited = [int(x[-4:]) for x in r.get("cited", r.get("cited_experiments"))]
                check(all(0 < x < i for x in cited), "future reference")
                timeline.append(dict(i=i, parent=r["parent"], variable=var, value=change["value"],
                                     memory=used, cited=cited, decision=r["decision"],
                                     delta=measurement(rows,r)[1]))
            if tag == "D5":
                check(sum(t["memory"] for t in timeline) == d["tool_counts"]["memory"], "D5 tools")
            panels.append(dict(tag=tag, timeline=timeline, rounds_citing_history=sum(bool(t["cited"]) for t in timeline),
                               switches=sum(a["variable"]!=b["variable"] for a,b in zip(timeline,timeline[1:])),
                               first_promotion=next((x["i"] for x in timeline if x["decision"]=="PROMOTED"),None)))
        if tag in STRUCTURED:
            for r in rows[1:]:
                if r["phase"] != "COMPLETED":
                    check(r["phase"]=="REFLECTION", "unexpected failure")
                    verdicts.append(dict(tag=tag,i=r["iteration"],result="INVALID_RESPONSE"))
                    continue
                a = r["online"]
                mean, delta = measurement(rows,r)
                threshold = Decimal(a["threshold"])
                check(a["rule"] in ("MEAN_GT","MEAN_DELTA_GE"), "forecast format")
                passed = Decimal(str(mean))>threshold if a["rule"]=="MEAN_GT" else Decimal(str(delta))>=threshold
                actual = "SUPPORTED" if passed else "CONTRADICTED"
                check(actual == a["verdict"], "measurement mismatch")
                verdicts.append(dict(tag=tag,i=r["iteration"],result=actual,reported=a["reported"],
                                     match=a["reported"]==actual))
        if tag in {"D4.2","D5","D5.2"} | STRUCTURED:
            for at in ([3] if tag in {"D4.2","D5"} else [3,5]):
                if len(rows)<=at:
                    continue
                r=rows[at]
                choice = (r["reflection"].get("skill_decision") if tag in {"D4.2","D5"} else r.get("induction"))
                if not choice:
                    check(r["phase"]=="REFLECTION" and d["diagnostic"]["failure_code"]=="NEGATIVE_EVIDENCE", tag)
                windows.append(dict(tag=tag,i=at,choice=choice["choice"] if choice else "INVALID_RESPONSE",
                                    grouped_prior=groups(rows,at),scope=(r.get("negative_evidence") or {}).get("scope")))
    check(len(seen)==12 and len(panels)==3, "cohort drift")
    eligible = [t for p in panels for t in p["timeline"][1:]]
    counts = dict(history_opportunities=len(eligible), memory_rounds=sum(t["memory"] for t in eligible),
        memory_and_citation=sum(bool(t["memory"] and t["cited"]) for t in eligible),
        cited_immediate_prior=sum(t["i"]-1 in t["cited"] for t in eligible),
        windows_reached=len(windows), declined=sum(w["choice"]=="DECLINE_INDUCTION" for w in windows),
        declined_with_group=sum(w["choice"]=="DECLINE_INDUCTION" and bool(w["grouped_prior"]) for w in windows),
        forecast_attempts=len(verdicts), forecast_valid=sum("reported" in v for v in verdicts),
        forecast_supported=sum(v["result"]=="SUPPORTED" for v in verdicts),
        forecast_match=sum(v.get("match",False) for v in verdicts))
    return dict(batches=batches, indicators=counts, totals=dict(completed=sum(decisions.values()), decisions=dict(decisions),
        calls=sum(x["calls"] for x in batches), tokens=sum(x["tokens"] for x in batches),
        estimated_cny=str(sum(Decimal(x["cny"]) for x in batches))),
        full=panels, distinct_intervention_paths=len(configs), tools=dict(tools),
        explicit_windows=windows, structured_forecasts=verdicts)


if __name__ == "__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--verify-runs", action="store_true")
    args=parser.parse_args()
    print(json.dumps(analyze(args.verify_runs),ensure_ascii=False,indent=2))
