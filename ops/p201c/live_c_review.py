"""Offline, post-seal checks for the registered LIVE-C controller.

Use from the isolated operator process. No provider calls or credential access.
"""
from collections import Counter
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import os
from pathlib import Path
import runpy
from statistics import fmean, median
import sys
import sysconfig


def _check(ok):
    if not ok:
        raise ValueError("LIVE-C review mismatch")


def _sha(path):
    return sha256(path.read_bytes()).hexdigest()


def _account(receipts):
    """Independently reprice successful calls using the reviewed regular-day bands."""
    totals = Counter()
    cost = 0
    for c in receipts:
        _check(c["live"] and c["sent"] and c["model"] == c["reported_model"] == "deepseek-flash"
               and c["http_status"] == 200 and c["finish_reason"] == "stop"
               and c["settlement"] == "ESTIMATED" and c["status"] == "OK")
        h, m = c["cache_hit_tokens"], c["cache_miss_tokens"]
        _check(h + m == c["input_tokens"])
        end = datetime.fromisoformat(c["measured_at"]).astimezone(timezone(timedelta(hours=8)))
        peak = end.weekday() < 5 and (9 <= end.hour < 12 or 14 <= end.hour < 18)
        _check(c["price_calendar"] == "regular" and c["band"] == ("peak" if peak else "off_peak"))
        amount = (2 * h + 100 * m + 400 * c["output_tokens"]) * (2 if peak else 1)
        _check(round(c["estimated_cny"] * 100_000_000) == amount)
        cost += amount
        totals.update({k: c[k] for k in ("input_tokens", "output_tokens", "cache_hit_tokens", "cache_miss_tokens")})
    return dict(tokens=totals, estimated_cny=cost / 100_000_000,
                bands=Counter(c["band"] for c in receipts), roles=Counter(c["role"] for c in receipts),
                models=Counter(c["reported_model"] for c in receipts),
                latency_ms_median=median(c["latency_ms"] for c in receipts) if receipts else None,
                distinct_responses=len({c.get("response_id") for c in receipts if c.get("response_id")}),
                request_ids=sum(bool(c.get("request_id")) for c in receipts),
                fingerprints=sum(bool(c.get("system_fingerprint")) for c in receipts))


def _round(state, rows, row):
    from mle_rec import live_cycle, research_trace
    from mle_rec.skills import digest
    i = row["iteration"]
    trials = {t["seed"]: t["metrics"] for t in row["trials"]}
    _check(not trials or sorted(trials) == [42, 43, 44])
    means = {m: fmean(t[m] for t in trials.values()) for m in ("NDCG@10", "Recall@10", "Hit@10")} if trials else None
    item = dict(round=i, parent=row.get("parent_iteration"), decision=row["promotion_status"],
                mean=means, confirm_count=len(row["confirmation"]), change=row.get("change"),
                calls=len(row.get("llm_calls", [])))
    if not i:
        _check(not item["calls"] and item["decision"] == "BASELINE")
        return item
    live_cycle.check_stages(state["study"]["comparison"], row, rows)
    research_trace.check_calls(state, row)
    trace = row["research_trace"]
    audit = trace.get("prediction_audit", {})
    if trials:
        parent = rows[item["parent"]]
        before = {t["seed"]: t["metrics"]["NDCG@10"] for t in parent["trials"]}
        pairs = [trials[k]["NDCG@10"] - before[k] for k in sorted(trials)]
        item.update(delta=fmean(pairs), paired_ndcg=pairs, wins=sum(d > 0 for d in pairs))
        _check(abs(audit["mean_delta"] - item["delta"]) < 1e-6)
    steps = row["actions"]
    final = steps[-1]
    if final["name"] == "submit":
        from mle_rec.decision.replies import indexed_reply
        arm = state["study"]["comparison"]
        call = row["llm_calls"][len(steps) - 1]
        view = live_cycle._wire(arm, call, final["context"])
        result = row["operation_results"][call["key"]]
        wire = indexed_reply(result, view["action_index"], view["change_index"], arm["runtime"]["research_space"])
        _check(digest(wire) == call["reply_sha256"] and result["parameters"]["change"] == row["change"])
        params = wire["parameters"]
        item.update(change_id=params.get("change_id"), design=params.get("design"),
                    proposed_intervention=params["hypothesis"]["proposed_intervention"],
                    reply_verified=True)
    inquiry = final["context"]["inquiry"]
    checks = row["fact_checks"]
    requested = inquiry["request"]["parameters"]["rounds"]
    _check(len(checks) == len(requested))
    reflection = row.get("structured_reflection") or {}
    negative = trace.get("negative_evidence")
    if negative:
        _check(negative["iterations"] == reflection["negative_evidence"]["rounds"]
               and negative["batch"] == state["study"]["batch"]
               and negative["interpretation"] == "UNVERIFIED"
               and len(negative["facts"]) == len(negative["iterations"]))
        for n, fact in zip(negative["iterations"], negative["facts"]):
            _check(0 < n < i)
            source = rows[n]
            prior = source["research_trace"]
            _check(fact["trace_sha256"] == digest(prior)
                   and fact["parent_commit"] == source["parent_commit"]
                   and fact["parent"] == source["parent_experiment_id"]
                   and fact["experiment"] == source["experiment_id"]
                   and fact["prediction"] == prior["prediction_audit"]["verdict"]
                   and fact["delta"] == prior["prediction_audit"]["mean_delta"] < 0
                   and source["promotion_status"] == fact["decision"] == "REJECTED")
    item.update(requested=requested, observation=((row.get("structured_proposal") or {}).get("hypothesis") or {}).get("observation"),
                correct=sum(c["correct"] for c in checks),
                cited=sum(c["evidence_id"] in final["cited"] for c in checks),
                tools=[s["name"] for s in steps], purpose=final["purpose"],
                mechanism=trace.get("question"), forecast=trace.get("expected_observation"),
                prediction=audit.get("verdict"), reported=audit.get("reported"),
                interpretation=reflection.get("INTERPRETATION"), unresolved=reflection.get("INCONCLUSIVE"),
                negative_evidence=negative,
                induction=reflection.get("skill_decision"), assessment_errors=reflection.get("assessment_errors"),
                gates={k:v.get("status") for k,v in row.get("verification", {}).items()
                       if k.startswith("G") and isinstance(v, dict)})
    return item


def sealed_review():
    """Run in a fresh isolated interpreter, separate from the live controller."""
    _check(sys.flags.isolated and sys.flags.no_site and sys.dont_write_bytecode and not sys.flags.optimize)
    from . import live_c as controller
    _check(_sha(controller.HERE / "c2_baseline.py") ==
           "45fdcc503b6246b15a7e55d64377a61c5af6d2ec0046d51c68b5ebadf7d84e9e")
    sys.path.insert(0, str(controller.HERE))
    sys.path.append(sysconfig.get_path("purelib"))
    import c2_baseline
    sys.addaudithook(c2_baseline.offline)
    os.environ.update(CUDA_VISIBLE_DEVICES="-1", OMP_NUM_THREADS="1", GIT_OPTIONAL_LOCKS="0",
                      HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1")
    run = controller.BASE
    source = run / "source"
    base = run / "C"
    _check(source.resolve() == source and base.resolve() == base and (base / "sealed.json").is_file())
    os.chdir(source)
    verifier = source / "ops/p25/release.py"
    _check(_sha(verifier) == controller.REVIEW["builder"])
    release = runpy.run_path(str(verifier))
    _check(release["PIN"] == controller.SOURCE_PIN and len(release["verify"](source, True)) == 200)
    _check("mle_rec" not in sys.modules)
    sys.path[:0] = [str(source / "src"), str(source)]
    from mle_rec import study_runner, live_budget, v15_report
    from mle_rec.skills import digest

    spec, _ = study_runner.load(base)
    _check(digest(spec) == controller.BATCH and spec["live"])
    seal = digest(study_runner.read(base / "sealed.json"))
    report = v15_report.development(base, seal)
    saved = run / "report/development.json"
    _check(digest(report) == digest(study_runner.read(saved)))
    campaign, = report["campaigns"]
    _check(not campaign["synthetic"] and report["live"])
    state, rows = live_budget._read(base / "arms" / controller.CELL / controller.CELL / "harness.sqlite3")
    _check(state["study"]["batch"] == controller.BATCH and state["status"] == "COMPLETED"
           and len(rows) == state["iterations"] + 1 <= 7)
    bill = live_budget.summary(base)
    _check(not any(bill[k] for k in ("blocked", "reserved_calls", "unknown", "overrun")))
    receipts = bill["receipts"]
    totals = live_budget.totals(receipts)
    account = _account(receipts)
    _check(account["estimated_cny"] == totals["estimated_cny"]
           and totals["known_tokens"] == account["tokens"]["input_tokens"] + account["tokens"]["output_tokens"])
    return dict(batch=controller.BATCH, seal=seal, candidate=controller.SOURCE_PIN,
                experiment=spec["runtime"]["experiment_sha256"], report_sha256=_sha(saved),
                baseline_sha256=_sha(base / "baseline.json"), launcher_sha256=_sha(Path(controller.__file__)),
                audit_sha256=_sha(Path(__file__)), cpu_seconds=state["seconds"],
                wall_seconds=state["ended_at"] - state["started_at"], champion=state["champion"],
                account=account, total=totals, rounds=[_round(state, rows, r) for r in rows],
                windows=campaign["induction_windows"], skill_review=campaign["skill_review"],
                validation_reason=campaign.get("validation_reason"))
