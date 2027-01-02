"""P6.7 read-only preflight. There is deliberately no live execution path."""
import argparse
from collections import defaultdict
import csv
import json
import math
from pathlib import Path
from statistics import mean, stdev
import sys
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
if __name__ == "__main__":
    sys.path.insert(0, str(ROOT/"src"))

from mle_rec.ablation import GROUPS, LocalPolicy, options
from mle_rec.schemas import dump, fingerprint, require
from mle_rec.skills import digest

DOC = ROOT/"docs"
ARMS = ("G0", "G1", "G2")


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def save(path, obj):
    with path.open("x", encoding="utf-8", newline="\n") as f:
        f.write(dump(obj)+"\n")


def extract(runs):
    """Project only historical counts, durations and limits. No request bodies or keys."""
    past = {}
    public = read(DOC/"p64/evidence/acceptance.json")["studies"]
    for name in ("pilot", "full"):
        path = runs/"p64-v6"/("p64_"+name)/"budget_ledger.json"
        entries = read(path)["entries"]
        totals = next(s["usage"] for s in public if s["archive"]=="p64-v6" and s["name"]=="p64_"+name)
        require(len(entries)==totals["calls"] and
                sum(e["input_tokens"]+e["output_tokens"] for e in entries)==totals["tokens"],
                "P6.4 ledger mismatch")
        ops = {}
        for op in sorted({e["operation"] for e in entries}):
            data = [e for e in entries if e["operation"]==op]
            ops[op] = dict(n=len(data), input=sum(e["input_tokens"] for e in data),
                           output=sum(e["output_tokens"] for e in data),
                           max_input=max(e["input_tokens"] for e in data),
                           seconds=sum(e["latency_ms"] for e in data)/1000)
        past[name] = dict(operations=ops, ledger_sha256=fingerprint(path))
    root = runs/"p65-cpu"
    spec = read(root/"batch.json")
    require(not spec["live"] and digest(spec)==read(DOC/"p65/evidence/cpu.json")["batch"],
            "wrong P6.5 engineering batch")
    t = spec["task"]
    jobs, contexts, overhead = defaultdict(list), {}, []
    for cell in spec["cells"]:
        folder = root/"arms"/cell["id"]/cell["id"]
        ledger = read(folder/"budget_ledger.json")
        overhead.append((ledger["wall_seconds"]-ledger["device_seconds"])/(1+t["max_iterations"]))
        contexts[cell["group"]] = [p.stat().st_size for p in sorted(folder.glob("*/research_context_*.json"))]
        import sqlite3
        from contextlib import closing
        with closing(sqlite3.connect((folder/"harness.sqlite3").resolve().as_uri()+"?mode=ro", uri=True)) as db:
            for record, in db.execute("SELECT record FROM experiments ORDER BY iteration"):
                r = json.loads(record)
                for job in r["attempts"]:
                    jobs[job["stage"]].append(job["seconds"])
                jobs["train_body"].append(r["training_time"]/len(r["trials"]))
    shared = {k:t[k] for k in ("backbone_name","context_bytes","memory_context_bytes","context_mode",
        "mutation_policy","llm_call_budget","random_seeds","gpu_budget","experiment_timeout",
        "primary_metric","secondary_metrics","metric_direction","min_delta","min_seed_wins",
        "peak_gpu_limit_mb","max_parameters","collect_diagnostics")}
    shared.update(sampling=spec["sampling"], termination=spec["termination"], wall=spec["wall"],
                  model={k:t["training_config"][k] for k in ("max_len","lr","batch_size","modular")},
                  evaluation={k:t["protocol"][k] for k in ("split_rule","k","negatives","tie_break",
                              "ranking","sampling_seed","confirmation_seed")})
    return dict(p64=past, p65=dict(batch=digest(spec), reference=shared, context_bytes=contexts,
        cpu_seconds={k:mean(v) for k,v in jobs.items()}, non_device_per_experiment=mean(overhead)))


def fixed_parent(seed, rounds):
    # Exercise the real P6.5 uniform policy without training or making up observations.
    task = SimpleNamespace(mutation_policy={"level":"L1"})
    menu = list(options(task, {"components.py":{"source":(ROOT/"benchmarks/recommendation/backbones/components.py").read_text()}}))
    policy = LocalPolicy(dict(GROUPS["G0"], search_seed=seed))
    seen, draws = set(), []
    for i in range(rounds):
        policy.draw = i
        choice = policy.complete("plan_architecture", dict(legal_changes=menu,
            task_specification=dict(primary_metric="NDCG@10",secondary_metrics=["Hit@10"])))["change"]
        seen.add(menu.index(choice))
        draws.append(dict(iteration=i+1, change=choice, remaining_unseen=len(menu)-len(seen)))
    return dict(menu=menu, draws=draws, expected_unique=len(menu)*(1-(1-1/len(menu))**rounds))


def api_budget(history, rounds, group, rates):
    require(group in ARMS and rounds in (5,10), "unsupported Pilot")
    ops = history["p64"]["pilot" if rounds==5 else "full"]["operations"]
    methods = [ops[k] for k in ("plan_architecture","reflect_enhanced")]
    n = 0 if group=="G0" else rounds
    cfg = history["p65"]["reference"]
    cap = min(cfg["llm_call_budget"], 4*n)
    inp, out = [math.ceil(n*sum(x[k]/x["n"] for x in methods)) for k in ("input","output")]
    reserve_in, reserve_out = cap*(cfg["context_bytes"]+8192), cap*cfg["sampling"]["max_tokens"]
    def cost(i, o):
        if not n:
            return 0
        return None if rates is None else (i*rates[0]+o*rates[1])/1e6
    return dict(requests=2*n, retry_scenario_requests=cap, input_tokens=inp, output_tokens=out,
                api_usd=cost(inp,out), reserve_input=reserve_in, reserve_output=reserve_out,
                reserve_usd=cost(reserve_in,reserve_out), api_seconds=n*sum(x["seconds"]/x["n"] for x in methods))


def estimate(history, manifest, rows, population, epochs, rounds, group, rates):
    h = history["p65"]
    jobs = h["cpu_seconds"]
    api = api_budget(history, rounds, group, rates)
    train = mean(float(r["train_seconds"]) for r in rows)
    scale = math.ceil(population["eligible"]/128)/math.ceil(manifest["eligible"]/128)
    seconds = train*scale*epochs/max(manifest["epochs"])
    # Replace the CPU training body with the calibration timing. Retain CPU worker overhead.
    train_job = jobs["train"]-jobs["train_body"]+seconds
    first = jobs["verify"]+train_job+jobs["evaluate"]
    full = first+train_job+jobs["evaluate"]+2*jobs["confirm"]
    peak = max(float(r["peak_mib"]) for r in rows)
    extra = (population["train_items"]-manifest["train_items"])*50*4*4/2**20
    record = dict(group=group, rounds=rounds, users=population["selected"], epochs=epochs,
                  **api, train_per_seed_s=seconds, peak_mib_proxy=peak+extra)
    for name, device in (("screen",full+rounds*first), ("confirm",(1+rounds)*full)):
        record[name+"_device_s"] = device
        record[name+"_wall_s"] = device+(1+rounds)*h["non_device_per_experiment"]+api["api_seconds"]
    return record


def generate(out, history, rates=None):
    if rates is not None:
        require(len(rates)==2 and all(math.isfinite(v) and v>=0 for v in rates), "invalid prices")
    base = DOC/"p66"
    m = read(base/"dev1500/manifest.json")
    raw = read(base/"audit/audit.json")
    with (base/"dev1500/measurements.csv").open(encoding="utf-8") as f:
        scores = list(csv.DictReader(f))
    rows = [r for r in scores if r["stage"]=="search" and r["method"]=="sasrec"
            and int(r["epoch"])==max(m["epochs"])]
    values = [float(r["NDCG@10"]) for r in rows]
    require(sorted(int(r["seed"]) for r in rows)==sorted(m["seeds"]) and
            raw["csv_sha256"]==m["csv_sha256"], "inconsistent calibration")
    pop = next(float(r["NDCG@10"]) for r in scores if r["method"]=="mostpop" and r["stage"]=="search")
    random = m["random_theory"]["search"]["NDCG@10"]
    paired = read(base/"dev1500/reliability.json")["paired"][-1]
    cohorts = {p["selected"]:p for p in raw["samples"] if p["protocol"]=="dev" and p["status"]=="OK"}
    require(cohorts[1500]["selection_sha256"]==m["selection_sha256"], "wrong cohort")
    plan = dict(status="BLOCKED", authorization=False, live=False, campaign_count=0,
        actual=dict(requests=0, tokens=0, api_usd=0, training_jobs=0, device_seconds=0),
        blockers=["LEARNING_UNPROVEN","LOW_COVERAGE","PAIRED_NOISE","UNFROZEN_TASK","NO_BUDGET_APPROVAL"],
        evidence=dict(eligible=m["eligible"], scored=m["protocols"]["search"]["validation_users"],
            epoch=max(m["epochs"]), seeds=m["seeds"], ndcg=mean(values), sd=stdev(values),
            random=random, mostpop=pop, wins_random=sum(v>random for v in values),
            wins_mostpop=sum(v>pop for v in values), paired_sd=paired["search"]["sd"]),
        calibration_sha256={f:fingerprint(base/f) for f in ("calibration_report.md","recommended_protocol.md",
            "dev1500/measurements.csv","dev1500/manifest.json","dev1500/reliability.json","audit/audit.json")},
        proposed_block={g:dict(GROUPS[g], status="NOT_RUN") for g in ARMS},
        shared_reference_only=history["p65"]["reference"], price_per_million=rates,
        task=None, official_dataset=None, official_epochs=None, search_seed_reference=1101,
        fixed_parent_only={str(n):fixed_parent(1101,n) for n in (5,10)})
    budget = [estimate(history,m,rows,cohorts[u],e,n,g,rates)
              for u,e in ((1500,20),(20000,10),(20000,20),(20000,50))
              for n in (5,10) for g in ARMS]
    out.mkdir(parents=True, exist_ok=False)
    save(out/"history.json",history)
    save(out/"dry_run.json",plan)
    with (out/"budget.csv").open("x",encoding="utf-8",newline="") as f:
        writer = csv.DictWriter(f,fieldnames=budget[0],lineterminator="\n")
        writer.writeheader()
        writer.writerows(budget)
    return plan


if __name__=="__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--extract-runs", type=Path, help="optional original local P6.4/P6.5 archives")
    parser.add_argument("--prices", nargs=2, type=float, metavar=("INPUT_USD_M","OUTPUT_USD_M"))
    a = parser.parse_args()
    source = extract(a.extract_runs) if a.extract_runs else read(DOC/"p67/evidence/history.json")
    print(generate(a.out,source,a.prices)["status"])
