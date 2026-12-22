"""Offline receipt injection; uses the real Harness charge_call and SQLite commits, no transport."""
from copy import deepcopy
import json
import time
from types import SimpleNamespace

import pytest

from mle_rec import actions, campaign, campaign_report, live_budget as lb
from mle_rec.agent import ProviderUnavailable
from mle_rec.deepseek import DeepSeek, profile, simulated
from mle_rec.harness import ExperimentManager
from mle_rec.policy import BudgetManager
from mle_rec.schemas import dump, write
from mle_rec.skills import digest
from mle_rec.storage import Store


@pytest.fixture
def make(tmp_path):
    stores = []

    def create(unit="LIVE-A", role="main", **limits):
        plan = lb.design(unit)
        rt = dict(version="p201-a", live=False, unit=unit, provider=profile(), budget=plan)
        batch = dict(runtime=rt, version="p7-v15")
        write(tmp_path / "batch.json", dump(batch))
        arm = dict(protocol="p7-v15", role=role, runtime=rt)
        study = dict(batch=digest(batch), comparison=arm)
        allocation = plan["roles"][role]
        root = tmp_path / "arms" / ("main" if role == "main" else "studies") / role
        root.mkdir(parents=True)
        task = SimpleNamespace(provider="deepseek", campaign_id=role, max_iterations=allocation["rounds"],
                               llm_call_budget=allocation["calls"], context_bytes=65536,
                               gpu_budget=dict(campaign_seconds=allocation["cpu_seconds"], experiment_seconds=600))
        spec = dict(stage="BENCHMARK", max_wall_seconds=allocation["wall_seconds"],
                    max_api_tokens_if_supported=allocation["tokens"], max_api_calls=allocation["calls"],
                    max_api_estimated_cost=None, accounting="CNY", provider_fingerprint=digest(rt["provider"]),
                    comparison_hash=digest(study), actions=dict(steps=6, tools=4, result_bytes=8192))
        spec.update(limits)
        state = dict(campaign=spec, campaign_hash=digest(spec), study=study, status="RUNNING", seconds=0,
                     calls=0, iterations=0, started_at=time.time(), champion=None, interventions=[])
        write(root / "campaign_spec.json", dump(spec))
        db = Store(root, create=True)
        stores.append(db)
        db.initialize({}, state)
        m = SimpleNamespace(task=task, state=state, root=root, runtime=rt, db=db, comparison=arm,
                            agent=SimpleNamespace(provider=DeepSeek(arm)), budget=BudgetManager(task, state),
                            workspace=SimpleNamespace(sampling=unit != "LIVE-A", policy=SimpleNamespace(level="L0")))
        m.charge_call = ExperimentManager.charge_call.__get__(m)
        return m

    with simulated(lambda _: pytest.fail("no transport in budget tests")):
        yield create
    for store in stores:
        store.db.close()


def start(m, iteration=1):
    m.state.update(iterations=iteration, active=iteration)
    row = dict(phase="PROPOSAL", iteration=iteration, repairs=0, provider_calls=0, experiment_id=f"e{iteration}",
               actions=[], gpu_seconds=0, primary_metric=None, trials=[], parameters=0, verification={},
               promotion_status="PENDING")
    m.db.save(m.state, row, "created")
    return row


def call(m, row, op="plan_enhanced", **usage):
    if op == actions.OP:
        row["actions"].append(dict(id=str(len(row["actions"]))))
    if op == "reflect_enhanced":
        row["phase"] = "REFLECTION"
    if op == "learn_skill_enhanced":
        row.update(phase="MEMORY_UPDATE", structured_reflection=dict(request_skill=True))

    def reply():
        receipt = row["llm_calls"][-1]
        assert receipt is m.agent.provider.receipt
        assert m.db.get(row["iteration"])["llm_calls"][-1] == receipt
        assert receipt["settlement"] == "RESERVED" and receipt["reserved_cny"] == .198656
        receipt.update(sent=True, status="OK", reported_model=receipt["model"], input_tokens=lb.INPUT, output_tokens=lb.OUTPUT)
        receipt.update(usage)
        return dict(answer=op)

    return campaign.invoke(m, row, op, reply)


@pytest.mark.parametrize("unit,calls,global_calls", [("LIVE-A", 15, 15), ("LIVE-B", 30, 30), ("LIVE-C", 37, 73)])
def test_all_rounds_full_slots_and_closeout(make, unit, calls, global_calls):
    m = make(unit)
    plan = m.runtime["budget"]
    assert plan["global_cny"] == global_calls * lb.PEAK / lb.SCALE
    assert plan["roles"]["main"]["tokens"] == calls * 87040
    assert plan["papers"]["http_requests"] == 0
    for iteration in range(1, m.task.max_iterations + 1):
        assert campaign.exhausted(m.state, m.db.history(), reserve=True) is None
        row = start(m, iteration)
        if unit == "LIVE-A":
            call(m, row)
            row["repairs"] = 1
            call(m, row)
        else:
            for i in range(5):
                left = actions.budget(m, row)
                assert left["decisions"] == 5 - i and left["cny"] > 0 and left["tokens"] >= 2 * lb.TOKENS
                call(m, row, actions.OP)
            assert actions.budget(m, row)["decisions"] == 0
        call(m, row, "reflect_enhanced")
        if iteration == 3 and unit == "LIVE-C":
            call(m, row, "learn_skill_enhanced")
    view = lb.summary(m.root)
    assert view["calls"] == calls and view["known_tokens"] == calls * lb.TOKENS
    assert not view["blocked"] and not view["reserved_calls"] and view["actual_cny"] is None
    assert view["roles"]["main"]["stages"]["reflection"]["calls"] == m.task.max_iterations
    assert campaign.exhausted(m.state, m.db.history()) == "MAX_API_CALLS"


@pytest.mark.parametrize("tokens,free", [(87039, 0), (87040, 1), (174079, 1), (174080, 2), (261120, 3)])
def test_near_exhaustion_keeps_reflection_and_terminal(make, tokens, free):
    m = make("LIVE-B", max_api_tokens_if_supported=tokens)
    row = start(m)
    assert lb.slots(m, row, m.budget.remaining()) == free
    assert (campaign.exhausted(m.state, [], reserve=True) is None) == (free >= 2)
    if free < 2:
        with pytest.raises(campaign.Pause):
            call(m, row, actions.OP)
        assert m.state["calls"] == 0
    else:
        assert actions.budget(m, row)["decisions"] == free - 1
        call(m, row, actions.OP)
        call(m, row, "reflect_enhanced")
        assert lb.summary(m.root)["roles"]["main"]["remaining"]["tokens"] == tokens - 2 * lb.TOKENS


def test_induction_and_reflection_reserved_separately(make):
    m = make("LIVE-C", max_api_calls=2)
    row = start(m, 3)
    assert lb.slots(m, row, m.budget.remaining()) == 1
    with pytest.raises(campaign.Pause):
        call(m, row, actions.OP)
    assert m.state["calls"] == 0


@pytest.mark.parametrize("clock,cost", [
    ("08:59:59", .000142), ("09:00:00", .000284), ("11:59:59", .000284), ("12:00:00", .000142),
    ("13:59:59", .000142), ("14:00:00", .000284), ("17:59:59", .000284), ("18:00:00", .000142),
    ("00:00:00", .000142)])
def test_price_band_cache_and_idempotent_result(make, monkeypatch, clock, cost):
    m = make()
    stamp = "2026-12-21T" + clock + "+08:00"
    monkeypatch.setattr(lb, "_now", lambda: stamp)
    row = start(m)
    answer = call(m, row, input_tokens=200, output_tokens=10, cache_hit_tokens=100, cache_miss_tokens=100)
    receipt = deepcopy(row["llm_calls"][0])
    assert receipt["estimated_usd"] is None and receipt["estimated_cny"] == cost
    assert receipt["guarded_cny"] == .00048 and receipt["measured_at"] == stamp
    monkeypatch.setattr(lb, "_now", lambda: "2026-12-22T17:00:00+08:00")
    assert lb.settle(row["llm_calls"][0]) == receipt
    assert campaign.invoke(m, m.db.get(1), "plan_enhanced", pytest.fail) == answer
    assert m.state["calls"] == 1 and lb.summary(m.root)["estimated_cny"] == cost
    campaign_report.export_campaign(m.root, m.task, m.state, m.db.history())
    assert json.loads((m.root / "budget_ledger.json").read_bytes())["totals"]["cny"]["estimated_cny"] == cost
    assert "cumulative_estimated_cny" in (m.root / "best_so_far.csv").read_text()


@pytest.mark.parametrize("usage", [dict(input_tokens=None), dict(output_tokens=None), dict(input_tokens=True),
                                   dict(status="INVALID_USAGE"), dict(reported_model="deepseek-other"),
                                   dict(cache_hit_tokens=2, cache_miss_tokens=1), dict(cache_hit_tokens=0)])
def test_missing_or_contradictory_usage_never_zero(make, usage):
    m = make()
    row = start(m)
    with pytest.raises(campaign.Pause):
        call(m, row, **usage)
    view = lb.summary(m.root)
    assert view["unknown"] == 1 and view["estimated_cny"] is None and view["blocked"]
    assert view["reserved_cny"] == .198656 and view["reserved_tokens"] == lb.TOKENS
    with pytest.raises(campaign.Pause):
        campaign.invoke(m, row, "plan_enhanced", pytest.fail)
    assert m.state["calls"] == 1


def test_crash_before_response_durable_unknown_and_idempotent_pause(make):
    m = make()
    row = start(m)
    with pytest.raises(KeyboardInterrupt):
        campaign.invoke(m, row, "plan_enhanced", lambda: (_ for _ in ()).throw(KeyboardInterrupt()))
    assert lb.summary(m.root)["pending"] == 1
    for _ in range(2):
        m.state.update(json.loads(m.db.db.execute("SELECT state FROM campaign").fetchone()[0]))
        with pytest.raises(campaign.Pause):
            campaign.check(m)
        assert m.state["status"] == "PAUSED"
    receipt = m.db.get(1)["llm_calls"][0]
    assert receipt["status"] == "UNKNOWN_AFTER_INTERRUPT" and receipt["settlement"] == "UNKNOWN"
    assert m.db.db.execute("SELECT count(*) FROM events WHERE action='budget_pause'").fetchone()[0] == 1


@pytest.mark.parametrize("code", [401, 403, 429, 500])
def test_http_failure_does_not_retry_or_discard_usage(make, code):
    m = make()
    row = start(m)

    def error():
        m.agent.provider.receipt.update(status="HTTP_ERROR", sent=True, http_status=code, input_tokens=12, output_tokens=2)
        raise ProviderUnavailable("simulated")

    with pytest.raises(campaign.Pause):
        campaign.invoke(m, row, "plan_enhanced", error)
    with pytest.raises(campaign.Pause):
        campaign.check(m)
    view = lb.summary(m.root)
    assert view["calls"] == 1 and view["known_tokens"] == 14 and view["estimated_cny"] > 0 and view["blocked"]
    assert view["receipts"][0]["cache_basis"] == "assume_all_miss"


def test_validation_cannot_spend_another_arms_global_reservation(make, monkeypatch):
    original = lb.design
    monkeypatch.setattr(lb, "design", lambda unit: dict(original(unit), global_cny=3 * lb.PEAK / lb.SCALE))
    main, a, b = (make("LIVE-C", role) for role in ("main", "A", "B"))
    call(main, start(main, 4), actions.OP)
    call(a, start(a), actions.OP)
    row = start(b)
    assert lb.slots(b, row, b.budget.remaining()) == 1
    with pytest.raises(campaign.Pause):
        call(b, row, actions.OP)
    view = lb.summary(main.root)
    assert view["remaining_cny"] == .198656 and view["calls"] == 2 and view["roles"]["B"]["calls"] == 0


def test_overspend_in_one_arm_blocks_entire_batch(make):
    main, a, b = (make("LIVE-C", role) for role in ("main", "A", "B"))
    with pytest.raises(campaign.Pause):
        call(a, start(a), actions.OP, output_tokens=2_000_000)
    view = lb.summary(b.root)
    assert view["overrun"] == 1 and view["remaining_cny"] < 0 and view["known_estimated_cny"] > 0
    with pytest.raises(campaign.Pause):
        campaign.check(main)
    assert lb.slots(b, start(b), b.budget.remaining()) == 0


def test_cross_day_receipt_halts_before_reuse(make, monkeypatch):
    # No live transport: inject a dated ledger at this one metering seam only.
    m = make()
    row = start(m)
    m.runtime.update(live=True, price_date="2026-12-22", price_calendar="regular")
    view = dict(live=True, limits=m.runtime["budget"], blocked=False, remaining_cny=1,
                roles={"main":dict(remaining=dict(tokens=lb.TOKENS * 3, calls=3, cny=1))})
    stamps = iter(["2026-12-22T23:59:59+08:00", "2026-12-23T00:00:01+08:00"])
    monkeypatch.setattr(lb, "_view", lambda manager: view)
    monkeypatch.setattr(lb, "_now", lambda: next(stamps))
    provider = m.agent.provider
    reserve = provider.reserve
    def receipt(op):
        result = reserve(op)
        result["live"] = True
        return result
    monkeypatch.setattr(provider, "reserve", receipt)
    with pytest.raises(campaign.Pause):
        call(m, row)
    c, = m.db.get(1)["llm_calls"]
    assert c["price_review_date"] == "2026-12-22" and c["status"] == "UNVERIFIED"
    assert not m.db.get(1).get("operation_results")


def test_price_drift_and_cache_tampering_fail_closed(make, monkeypatch):
    m = make()
    row = start(m)
    call(m, row)
    with monkeypatch.context() as patch:
        patch.setattr(lb, "CHECKED", "2026-12-22")
        with pytest.raises(ValueError, match="changed budget or pricing"):
            campaign.check(m)
    row["operation_results"].clear()
    m.db.save(m.state, row, "tamper")
    with pytest.raises(ValueError, match="cache drift"):
        campaign.check(m)


def test_insufficient_reflection_never_dispatches(make):
    m = make(max_api_tokens_if_supported=lb.TOKENS - 1)
    row = start(m)
    with pytest.raises(campaign.Pause):
        call(m, row, "reflect_enhanced")
    assert m.state["calls"] == 0 and lb.summary(m.root)["blocked"]


def test_metering_at_receipt_across_price_change(make, monkeypatch):
    m = make()
    times = iter(["2026-12-21T13:59:59+08:00", "2026-12-21T14:00:01+08:00"])
    monkeypatch.setattr(lb, "_now", lambda: next(times))
    call(m, start(m))
    view = lb.summary(m.root)
    assert view["estimated_cny"] == .198656 and view["receipts"][0]["band"] == "peak"


@pytest.mark.parametrize("day,calendar", [("2026-12-19", "regular"), ("2026-12-20", "regular"),
                                           ("2026-12-21", "cn-holiday")])
def test_weekend_or_declared_holiday(day, calendar):
    stamp = day + "T09:00:00+08:00"
    row = dict(status="OK", sent=True, reserved_at=stamp, price_calendar=calendar,
               model="deepseek-flash", reported_model="deepseek-flash", input_tokens=lb.INPUT, output_tokens=lb.OUTPUT)
    receipt = lb._charge(row, stamp)
    assert receipt["band"] == "off_peak" and receipt["estimated_cny"] == .099328
    assert receipt["guarded_cny"] == .198656


def test_pending_worker_and_nested_wall(make):
    main = make("LIVE-C")
    main.state["started_at"] -= main.state["campaign"]["max_wall_seconds"] - 60
    main.db.save(main.state, None, "timer")
    child = make("LIVE-C", "A")
    campaign.check(child)
    assert 0 < campaign.wall(child.state) <= 60
    row = start(child)
    row["job"] = dict(limit=15)
    child.db.save(child.state, row, "worker")
    arm = lb.summary(main.root)["roles"]["A"]
    assert arm["reserved_cpu_seconds"] == 15 and arm["remaining"]["cpu_seconds"] == 2385


def test_no_paper_network_budget(make):
    m = make("LIVE-B")
    m.state["source_meter"] = dict(requests=1, bytes=1)
    m.db.save(m.state, None, "unexpected_meter")
    with pytest.raises(campaign.Pause):
        campaign.check(m)
    assert lb.summary(m.root)["roles"]["main"]["papers"]["http_requests"] == 1
