"""Read-only, offline C3/C4 counterfactual feedback audit. Never run a model or a job."""
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace
from statistics import fmean
from itertools import permutations
import hashlib
import json
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from c5_build import ROOT, OUT, build

PIN = "dfe1e324a77520c067a9fa8ed7dec59ae0c6a976dfab95c834c305d60db36232"
CASES = {
    "C3": ("paid-ae943988", "40e3192d0add7311be8b045572ccc8b682717bfb012dc5d73f0f8f5ffae1cbf6", 9),
    "C4": ("c4-048e5e66", "36621f9cc1872ca4cbccea84aa36fb050a98e6a49c0ae77f0551408e2bcb2b53", 10)
}


def check(ok):
    if not ok:
        raise ValueError("C5 evidence mismatch")


def records(label):
    from mle_rec import live_budget as budget, study_runner as runner
    from mle_rec.skills import digest
    name, pin, count = CASES[label]
    batch = ROOT / "runs" / name / "A"
    folder = batch / "arms/LIVE-A_17/LIVE-A_17"
    check(folder.resolve() == folder and digest(runner.read(batch / "batch.json")) == pin)
    state, rows = budget._read(folder / "harness.sqlite3")
    task = runner.read(folder / "task.resolved.json")
    check(task["context_bytes"] == 65536 and task["collect_diagnostics"] is False
          and task["mutation_mode"] == "bpr-score-v1" and task["min_delta"] == .001
          and task["min_seed_wins"] == 2 and task["random_seeds"] == [42,43,44]
          and task["metric_direction"] == "maximize" and task["primary_metric"] == "NDCG@10")
    bill = budget.summary(batch)
    check(state["study"]["batch"] == pin and state["calls"] == bill["calls"] == count
          and not bill["reserved_calls"] and not bill["unknown"] and len(rows) == 6)
    check(all(r["iteration"] == i and r["experiment_id"] == f"LIVE-A_17-{i:04d}"
              and r["protocol_hash"] == state["protocol_hash"] for i, r in enumerate(rows)))
    return folder, state, rows


def saved(folder, row, n):
    from mle_rec.schemas import fingerprint
    call = row["llm_calls"][n]
    plan = call["operation"] == "plan_enhanced"
    record = row["research_contexts"][n] if plan else row["reflection_context"]
    name = ("research" if plan else "reflection") + f"_context_{n}.json"
    path = folder / row["experiment_id"] / name
    check(path.resolve() == path and name == record["file"] and fingerprint(path) == record["sha256"])
    return json.loads(path.read_bytes())


def enriched(state, rows, i, ctx, plan):
    from mle_rec import ablation
    # Only already-completed records are queryable. The current proposal cannot see its future outcome.
    prior = {r["iteration"]:r for r in rows[:i]}
    from mle_rec import scoring
    task = SimpleNamespace(context_bytes=65536, collect_diagnostics=False, mutation_mode=scoring.VERSION)
    manager = SimpleNamespace(state=state, db=SimpleNamespace(get=prior.__getitem__), task=task)
    if plan:
        row = {k:rows[i][k] for k in ("iteration","parent_iteration","parent_experiment_id",
                                     "parent_commit","protocol_hash","experiment_id")}
        row.update(memory_retrieval={}, phase="PROPOSAL")
    else:
        row = deepcopy(rows[i])
        row["phase"] = "REFLECTION"
    view = deepcopy(ctx)
    ablation.prepare_view(manager, row, view, {} if plan else None)
    return view


def wire(ctx, c):
    from mle_rec import deepseek as ds, egress
    op = c["operation"]
    view = egress.outbound(op, ctx, "LIVE-A", "main", True)
    body = dict(model=c["model"], thinking=dict(type=c["thinking"]),
                temperature=c["sampling"]["temperature"], max_tokens=ds.MAX_OUTPUT,
                response_format=dict(type=c["response_format"]), user_id=c["cache_partition"],
                messages=[dict(role="system",content=ds.instruction(op,view)),
                          dict(role="user",content=ds._encode(view))])
    raw = ds._encode(body).encode()
    check(len(raw) <= ds.BODY_LIMIT)
    return view, raw


def audit(label):
    from mle_rec import context, verification, novelty
    folder, state, rows = records(label)
    report = []
    for i, r in enumerate(rows[1:],1):
        for n, c in enumerate(r["llm_calls"]):
            ctx = saved(folder,r,n)
            old, original = wire(ctx,c)
            check(hashlib.sha256(original).hexdigest() == c["body_sha256"])
            plan = c["operation"] == "plan_enhanced"
            updated = enriched(state,rows,i,ctx,plan)
            projected, raw = wire(updated,c)
            check(context.length(updated) <= 65536)
            check(not any(v in raw.lower() for v in (b"confirm", b".tsv", b"api_key", b"e:\\",
                                                     b"reasoning_content", b"source_dir", b'"g4"')))
            check(context.available_ids(old) == context.available_ids(projected))
            check([z["experiment_id"] for z in old["recent_experiments"]] ==
                  [z["experiment_id"] for z in projected["recent_experiments"]])
            check(projected["search_protocol"]["training_diagnostics"] == "NOT_COLLECTED")
            check(not any(projected.get(k) for k in ("training_diagnostics","gradient_statistics",
                                                       "embedding_statistics","evaluation_diagnostics")))
            item = dict(round=i, operation=c["operation"], old_bytes=len(original), new_bytes=len(raw),
                        original_status=c["status"], local_sha256=hashlib.sha256(raw).hexdigest(),
                        visible=[dict(id=z["experiment_id"], reason=z.get("search_result", {}).get("reason"),
                                      change=z.get("change")) for z in projected["recent_experiments"]])
            if not plan:
                fb = projected["outcome"]["search_result"]
                item.update(search=fb, change=r["change"], prior_class=r.get("failure_type"),
                            visible_failure=projected["outcome"]["failure_type"])
                parent = rows[r["parent_iteration"]]
                first = parent["trials"][:len(r["trials"])]
                task = SimpleNamespace(metric_direction="maximize", primary_metric="NDCG@10")
                ds = verification.paired(task,r["trials"],first)
                check(ds == [v["NDCG@10"] for v in fb["delta_by_seed"].values()])
                if ds:
                    check(fmean(ds) == r["delta"])
                if len(ds) == 3:
                    orders = list(permutations(ds))
                    item["seed_order_audit"] = dict(orders=len(orders),
                        first_pass=sum(a >= .001 for a,b,c0 in orders),
                        first_and_replication_pass=sum(a >= .001 and fmean([b,c0]) >= .001 for a,b,c0 in orders))
                if not ds:
                    check(fb["reason"] == "DUPLICATE" and fb["coverage"] == "UNMEASURED"
                          and item["visible_failure"] is None and not r["attempts"]
                          and novelty.novelty(r,rows[:i])["status"] == "EXACT")
            report.append(item)
    check(len(report)==CASES[label][2])
    return report


if __name__ == "__main__":
    check(build() == PIN)
    evidence = dict(version="C5", pin=PIN, offline=True, new_model_calls=0,
                    historical_batches={label:audit(label) for label in CASES})
    for name, calls in evidence["historical_batches"].items():
        print(name,len(calls),max(c["new_bytes"] for c in calls))
        for c in calls:
            if "search" in c:
                s = c["search"]
                print(c["round"],s["coverage"],s["reason"],s["observed_mean_delta"],c.get("seed_order_audit"))
    if sys.argv[1:] == ["--record"]:
        path = OUT / "audit.json"
        if not path.exists():
            with path.open("x",encoding="utf-8") as f:
                json.dump(evidence,f,ensure_ascii=False,allow_nan=False,indent=2)
        check(json.loads(path.read_bytes()) == evidence)
