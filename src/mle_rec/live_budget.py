"""P20.1-A. Price the existing Harness receipts; never maintain a second ledger."""
from __future__ import annotations

from collections import Counter
from contextlib import closing
from copy import deepcopy
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import sqlite3
import time

from filelock import FileLock

from . import campaign
from .schemas import require
from .skills import digest

VERSION = "p201-budget-v2"
CHECKED = "2026-12-21"
BJ = timezone(timedelta(hours=8))
# Exact internal units: 1 fen per million tokens = 10^-8 CNY per token.
SCALE = 100_000_000
FEN = {"off_peak": (2, 100, 400), "peak": (4, 200, 800)}
INPUT, OUTPUT = 81920 + 1024, 4096
TOKENS = INPUT + OUTPUT
PEAK = INPUT * FEN["peak"][1] + OUTPUT * FEN["peak"][2]


def for_runtime(runtime):
    if not any(k in runtime for k in ("research_space", "memory_condition", "lifecycle")):
        return design(runtime["unit"])
    return design(runtime["unit"], runtime.get("research_space"), runtime.get("memory_condition"),
                  runtime.get("lifecycle"))


def design(unit, space=None, condition=None, policy=None):
    from .knowledge import lifecycle
    require(policy is None or unit == "LIVE-C" and space and condition is None, "unexpected lifecycle")
    windows = lifecycle.windows(dict(lifecycle=policy))
    require(unit in ("LIVE-A", "LIVE-B", "LIVE-C"), "unknown budget unit")
    require(condition is None or (unit == "LIVE-C" and space and condition in ("M0","M1","M2")),
            "invalid memory allocation")
    active, learn = unit != "LIVE-A", unit == "LIVE-C" and not condition
    tools, repairs = (4, 0) if active else (0, 1)
    # Up to four observations, ONE terminal decision (including abstention), one reflection.
    per_round = tools + 1 + repairs + 1

    def allocation(rounds, induction=0):
        calls = rounds * per_round + induction
        cpu = (rounds + 1) * 600  # includes a separate baseline
        return dict(rounds=rounds, calls=calls, tokens=calls * TOKENS, cpu_seconds=cpu,
                    wall_seconds=cpu + calls * 45 + 300)

    roles = {"main": allocation(6 if unit == "LIVE-C" else 5, int(learn))}
    if learn:
        roles.update(A=allocation(3), B=allocation(3))
        roles["main"]["wall_seconds"] += sum(roles[k]["wall_seconds"] for k in ("A", "B"))
    return dict(version=VERSION, unit=unit, request_input=INPUT, request_output=OUTPUT,
                request_seconds=45, request_cny=PEAK / SCALE, roles=roles,
                round=dict(tools=tools, decisions=tools + 1, repairs=repairs, reflections=1, calls=per_round),
                induction=(dict(calls=1, iterations=list(windows)) if learn and space else
                           dict(calls=int(learn), iteration=3 if learn else None)),
                global_cny=sum(r["calls"] for r in roles.values()) * PEAK / SCALE,
                papers=dict(http_requests=0, bytes=0, cny=0, searches_per_round=int(unit == "LIVE-B"),
                            reads_per_round=int(unit == "LIVE-B")),
                pricing=dict(version="deepseek-flash-cny-calendar-v2-" + CHECKED, checked=CHECKED,
                             currency="CNY", zone="UTC+08:00",
                             peak="Mon-Fri except CN statutory holidays: [09:00,12:00) and [14:00,18:00)",
                             off_peak="otherwise", basis="local receipt time; estimates only",
                             cny_per_million={k: dict(hit=h/100, miss=m/100, output=o/100)
                                              for k, (h, m, o) in FEN.items()}))


def _now():
    return datetime.fromtimestamp(time.time(), BJ).isoformat()


def _stage(row, op):
    if op == "plan_enhanced":
        return "repair" if row["repairs"] else "proposal"
    return {"research_action_enhanced": "action", "reflect_enhanced": "reflection",
            "learn_skill_enhanced": "induction"}[op]


def _charge(c, measured_at):
    """An unknown remote outcome holds the ENTIRE slot, even after a crash with sent=False."""
    start, end = (datetime.fromisoformat(t).astimezone(BJ) for t in (c["reserved_at"], measured_at))
    calendar = c.get("price_calendar", "regular")
    require(calendar in ("regular", "cn-holiday"), "unverified daily price calendar")
    peak = end.weekday() < 5 and calendar == "regular" and (9 <= end.hour < 12 or 14 <= end.hour < 18)
    band = "peak" if peak else "off_peak"
    data = dict(measured_at=measured_at, band=band, estimated_cny=None, settlement="UNKNOWN",
                guarded_cny=PEAK / SCALE, priced_tokens=None, cache_basis=None)
    if c["status"] == "NOT_SENT" and c.get("sent") is False:
        return dict(data, settlement="NOT_SENT", guarded_cny=0, priced_tokens=0)
    model = c.get("reported_model")
    if (c["status"] in ("INVALID_USAGE", "UNKNOWN_AFTER_INTERRUPT", "TIMEOUT", "NETWORK_ERROR", "PENDING") or
            (c["status"] == "OK" and not model) or
            (model and model.casefold() not in {c["model"].casefold(), c.get("documented_model", "").casefold()})):
        return data
    i, o, h, m = (c.get(k) for k in ("input_tokens", "output_tokens", "cache_hit_tokens", "cache_miss_tokens"))
    if (type(i) is not int or i <= 0 or type(o) is not int or o < 0 or
            (o == 0 and c["status"] == "OK") or c.get("sent") is not True or end < start):
        return data
    if h is None and m is None:
        h, m = 0, i
        data["cache_basis"] = "assume_all_miss"
    elif type(h) is int and type(m) is int and min(h, m) >= 0 and h + m == i:
        data["cache_basis"] = "provider"
    else:
        return data
    hit, miss, output = FEN[band]
    estimate = h * hit + m * miss + o * output
    # The billing instant is not attested. Never spend off-peak discounts in advance.
    guarded = i * FEN["peak"][1] + o * FEN["peak"][2]
    return dict(data, settlement="OVERRUN" if i > INPUT or o > OUTPUT else "ESTIMATED",
                estimated_cny=estimate / SCALE, guarded_cny=guarded / SCALE, priced_tokens=i + o)


def settle(receipt):
    if receipt.get("settlement") == "RESERVED":
        receipt.update(_charge(receipt, _now()))
    return receipt


def totals(calls):
    pending = [c for c in calls if c["settlement"] in ("RESERVED", "UNKNOWN")]
    known = sum(round(c["estimated_cny"] * SCALE) for c in calls if c.get("estimated_cny") is not None)
    guard = sum(round(c["guarded_cny"] * SCALE) for c in calls)
    return dict(calls=len(calls), known_tokens=sum(c.get("priced_tokens") or 0 for c in calls),
                reserved_calls=len(pending), reserved_tokens=len(pending) * TOKENS,
                reserved_cny=len(pending) * PEAK / SCALE, guarded_cny=guard / SCALE,
                pending=sum(c["settlement"] == "RESERVED" for c in pending),
                unknown=sum(c["settlement"] == "UNKNOWN" for c in pending),
                overrun=sum(c["settlement"] == "OVERRUN" for c in calls),
                known_estimated_cny=known / SCALE, estimated_cny=None if pending else known / SCALE,
                actual_cny=None)  # usage is not a supplier invoice


def cache_partition(batch, role):
    """Opaque application namespace, never an end user's identifier or an experiment path."""
    return "p201_" + digest(["kv-v1", batch, role])[:40]


def _arm(state):
    return state["study"]["comparison"]


def _root(path):
    path = Path(path).resolve()
    root = next((p for p in (path, *path.parents) if (p / "batch.json").is_file()), None)
    require(root is not None, "missing budget batch")
    return root


def _read(path):
    require(path.resolve() == path.absolute(), "foreign budget path")
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
        db.execute("BEGIN")
        state = json.loads(db.execute("SELECT state FROM campaign WHERE id=1").fetchone()[0])
        rows = [json.loads(r) for r, in db.execute("SELECT record FROM experiments ORDER BY iteration")]
        charged = db.execute("SELECT count(*) FROM events WHERE action='provider_call'").fetchone()[0]
        require(charged == state["calls"], "missing reservation events")
        return state, rows


def _remaining(state, limit, used):
    spec = state.get("campaign", {})
    tokens = spec.get("max_api_tokens_if_supported")
    tokens = limit["tokens"] if tokens is None else min(limit["tokens"], tokens)
    calls = min(limit["calls"], spec.get("max_api_calls", limit["calls"]))
    return dict(calls=calls - used["calls"], tokens=tokens - used["known_tokens"] - used["reserved_tokens"],
                cny=(calls * PEAK - round(used["guarded_cny"] * SCALE)) / SCALE)


def _audit(rows, plan):
    calls = []
    for row in rows:
        entries = row.get("llm_calls", [])
        keys = [c["key"] for c in entries]
        cache = row.get("operation_results", {})
        require(len(keys) == len(set(keys)) == row["provider_calls"] and cache.keys() <= set(keys),
                "duplicate or missing operation")
        for c in entries:
            phase, repairs, operation, *_ = c["key"].split("/")
            stage = _stage(dict(repairs=int(repairs)), operation)
            require(stage == c["stage"] and operation == c["operation"] and phase == _phase(stage),
                    "operation stage drift")
            require(c["id"] == len(calls) + 1 and c["reserved_input"] == INPUT and
                    c["reserved_output"] == OUTPUT and c["reserved_cny"] == PEAK / SCALE and
                    c["price_version"] == plan["pricing"]["version"] and c["currency"] == "CNY" and
                    c.get("estimated_usd") is None, "budget receipt drift")
            if c["settlement"] == "RESERVED":
                require(c["guarded_cny"] == PEAK / SCALE and c["status"] == "PENDING", "reservation drift")
            else:
                expected = _charge(c, c["measured_at"])
                require(all(c.get(k) == v for k, v in expected.items()), "settlement drift")
            if c["status"] == "OK" and c["settlement"] == "ESTIMATED":
                require(c["key"] in cache and digest(cache[c["key"]]) == c["result_sha256"], "operation cache drift")
            else:
                require(c["key"] not in cache, "unsettled operation cache")
            calls.append(dict(c, iteration=row["iteration"]))
    return calls


def _phase(stage):
    return {"induction": "MEMORY_UPDATE", "reflection": "REFLECTION"}.get(stage, "PROPOSAL")


def _cpu_reserved(row):
    # Only the current worker/tool can be outstanding; historical attempts are already settled.
    held = (row.get("job") or {}).get("limit", 0)
    for ledger in [row.get("literature", {}), *row.get("actions", [])]:
        for item in ledger.values():
            if isinstance(item, dict) and item.get("status") == "PENDING":
                held += item.get("limit", 0)
    return held


def summary(root: Path):
    """Rebuild a read-only batch view. No report or operation output funds another call."""
    root = _root(root)
    spec = json.loads((root / "batch.json").read_bytes())
    runtime = spec["runtime"]
    plan = for_runtime(runtime)
    require(runtime["version"] == "p201-a" and runtime["budget"] == plan, "changed budget or pricing")
    roles, receipts = {}, []
    batch = digest(spec)
    for path in sorted(root.rglob("harness.sqlite3")):
        state, rows = _read(path)
        arm = _arm(state)
        role = arm["role"]
        require(role in plan["roles"] and role not in roles and state["study"]["batch"] == batch and
                arm["runtime"] == runtime, "foreign or duplicate budget role")
        calls = _audit(rows, plan)
        require(state["calls"] == len(calls) and all(c["live"] is runtime["live"] and
                c.get("price_review_date") == runtime.get("price_date") and
                c.get("price_calendar") == runtime.get("price_calendar", "regular") and
                c.get("cache_partition") == cache_partition(batch, role) and
                (not c["live"] or c["reserved_at"][:10] == c["price_review_date"]) and
                all(c.get(k) == v for k, v in runtime["provider"].items()) for c in calls),
                "missing or foreign call receipts")
        used = totals(calls)
        limit = plan["roles"][role]
        remaining = _remaining(state, limit, used)
        elapsed = max(0, state.get("ended_at", time.time()) - state["started_at"])
        held = sum(_cpu_reserved(r) for r in rows)
        remaining.update(cpu_seconds=limit["cpu_seconds"] - state["seconds"] - held,
                         wall_seconds=limit["wall_seconds"] - elapsed)
        meter = state.get("source_meter", {})
        papers = dict(http_requests=meter.get("requests", 0), bytes=meter.get("bytes", 0),
                      searches=sum("search" in r.get("literature", {}) for r in rows),
                      reads=sum("read" in r.get("literature", {}) for r in rows))
        blocked = (any(c["status"] != "OK" for c in calls) or used["reserved_calls"] or used["overrun"] or
                   papers["http_requests"] or papers["bytes"] or
                   papers["searches"] > plan["papers"]["searches_per_round"] * limit["rounds"] or
                   papers["reads"] > plan["papers"]["reads_per_round"] * limit["rounds"] or
                   min(remaining.values()) < 0 or state.get("budget_pause"))
        roles[role] = dict(used, blocked=bool(blocked), remaining=remaining, cpu_seconds=state["seconds"],
                           wall_seconds=elapsed, started_at=state["started_at"], reserved_cpu_seconds=held, papers=papers,
                           stages={k: totals([c for c in calls if c["stage"] == k])
                                   for k in sorted({c["stage"] for c in calls})})
        receipts.extend(dict(c, role=role) for c in calls)
    used = totals(receipts)
    available = round(plan["global_cny"] * SCALE) - round(used["guarded_cny"] * SCALE)
    return dict(used, version=VERSION, live=runtime["live"], currency="CNY", limits=plan, roles=roles,
                receipts=receipts, global_cny=plan["global_cny"], remaining_cny=available / SCALE,
                blocked=available < 0 or any(r["blocked"] for r in roles.values()))


def _induction(plan, role, iteration):
    rule = plan["induction"]
    last = (rule.get("iterations") or [rule.get("iteration")])[-1]
    return int(role == "main" and rule["calls"] and iteration <= last)


def exhausted(state, rows, reserve):
    arm = _arm(state)
    plan, role = arm["runtime"]["budget"], arm["role"]
    used = totals([c for row in rows for c in row.get("llm_calls", [])])
    left = _remaining(state, plan["roles"][role], used)
    if state["calls"] != used["calls"] or state.get("budget_pause") or used["reserved_calls"] or used["overrun"]:
        return "RECONCILIATION_REQUIRED"
    spent = any(c.get("stage") == "induction" for r in rows for c in r.get("llm_calls", []))
    need = 2 + (0 if spent else _induction(plan, role, state["iterations"] + 1)) if reserve else 1
    if left["calls"] < need:
        return "MAX_API_CALLS"
    if left["tokens"] < TOKENS * need:
        return "TOKEN_BUDGET"


def _pause(manager, row, reason):
    state = manager.state
    if not state.get("budget_pause"):
        state.update(status="PAUSED", reason=reason, budget_pause=reason)
        manager.db.save(state, row, "budget_pause", reason=reason)
    raise campaign.Pause(state["budget_pause"]) from None


def _view(manager):
    state = manager.state
    arm = _arm(state)
    role = arm["role"]
    view = summary(manager.root)
    require("main" in view["roles"] and role in view["roles"] and
            view["roles"][role]["calls"] == state["calls"], "missing or stale budget")
    if role != "main":
        state["main_deadline"] = (view["roles"]["main"]["started_at"] +
                                  view["limits"]["roles"]["main"]["wall_seconds"])
    return view


def check(manager):
    """Before resume, turn a pre-send DB reservation into a permanent reconciliation stop."""
    with FileLock(_root(manager.root) / ".p201-budget.lock", timeout=0):
        state = manager.state
        if state.get("budget_pause"):
            raise campaign.Pause(state["budget_pause"])
        for row in manager.db.history():
            for call in row.get("llm_calls", []):
                if call["settlement"] == "RESERVED":
                    call.update(status="UNKNOWN_AFTER_INTERRUPT")
                    settle(call)
                    _pause(manager, row, "unknown provider outcome; reconciliation required")
        if _view(manager)["blocked"]:
            _pause(manager, None, "batch budget reconciliation required")


def _capacity(manager, row, remaining, view, *, induction=False):
    role = _arm(manager.state)["role"]
    left = view["roles"][role]["remaining"]
    plan = view["limits"]
    # Never expose another arm's token consumption via the agent's view of shared headroom.
    remaining.update(tokens=left["tokens"], cny=min(left["cny"], view["remaining_cny"]),
                     calls=min(remaining["calls"], left["calls"]))
    if view["blocked"] or not campaign.wall(manager.state) or remaining["seconds"] <= 0:
        return 0
    slots = min(remaining["calls"], remaining["tokens"] // TOKENS, round(remaining["cny"] * SCALE) // PEAK)
    if induction:
        return max(0, slots)
    if not view["roles"][role].get("stages", {}).get("induction"):
        slots -= _induction(plan, role, row["iteration"])
    return max(0, min(slots, plan["round"]["calls"] - len(row.get("llm_calls", []))))


def slots(manager, row, remaining):
    """Includes one reflection slot. The action menu also keeps the last decision terminal."""
    return _capacity(manager, row, remaining, _view(manager))


def reserve(manager, row, receipt):
    """Called by Harness.charge_call inside invoke's lock, BEFORE the SQLite reservation commit."""
    view = _view(manager)
    plan = view["limits"]
    stage = _stage(row, receipt["operation"])
    counts = Counter(c["stage"] for c in row.get("llm_calls", []))
    learn = stage == "induction"
    role = _arm(manager.state)["role"]
    require(0 < row["iteration"] <= plan["roles"][role]["rounds"] and row["iteration"] == manager.state["active"]
            and row["phase"] == _phase(stage) and receipt["status"] == "PENDING" and receipt["sent"] is False,
            "out-of-phase provider reservation")
    caps = dict(proposal=int(plan["unit"] == "LIVE-A"), repair=plan["round"]["repairs"], reflection=1,
                action=plan["round"]["decisions"] if plan["unit"] != "LIVE-A" else 0,
                induction=int(role == "main" and counts["reflection"] == 1 and plan["induction"]["calls"]
                              and row["iteration"] in plan["induction"].get("iterations", [plan["induction"].get("iteration")])
                              and not view["roles"][role]["stages"].get("induction")
                              and row.get("structured_reflection", {}).get("request_skill") is True))
    free = _capacity(manager, row, manager.budget.remaining(), view, induction=learn)
    if counts[stage] >= caps[stage] or free < (1 if stage == "reflection" or learn else 2):
        _pause(manager, row, "insufficient budget for operation and closeout")
    at = _now()
    review = _arm(manager.state)["runtime"].get("price_date")
    calendar = _arm(manager.state)["runtime"].get("price_calendar", None if view["live"] else "regular")
    if view["live"] and (at[:10] != review or review < CHECKED or calendar not in ("regular", "cn-holiday")):
        _pause(manager, row, "daily price verification required")
    require(receipt["live"] is view["live"] and all(receipt.get(k) == v for k, v in
            _arm(manager.state)["runtime"]["provider"].items()), "provider reservation drift")
    receipt.update(stage=stage, currency="CNY", price_version=plan["pricing"]["version"], reserved_at=at,
                   price_review_date=review, price_calendar=calendar,
                   cache_partition=cache_partition(manager.state["study"]["batch"], role),
                   reserved_input=INPUT, reserved_output=OUTPUT, reserved_cny=PEAK / SCALE,
                   settlement="RESERVED", guarded_cny=PEAK / SCALE, estimated_cny=None)


def invoke(manager, row, op, action):
    """One durable reservation, then one atomic result+settlement or pause. Never retry."""
    key = campaign.call_key(row, op)
    state = manager.state
    with FileLock(_root(manager.root) / ".p201-budget.lock", timeout=0):
        saved = manager.db.get(row["iteration"])
        require(saved.get("llm_calls", []) == row.get("llm_calls", []) and
                digest(saved.get("operation_results", {})) == digest(row.get("operation_results", {})),
                "stale operation state")
        if state.get("budget_pause"):
            raise campaign.Pause(state["budget_pause"])
        previous = [c for c in row.get("llm_calls", []) if c["key"] == key]
        if previous:
            call = previous[-1]
            if call["settlement"] == "RESERVED":
                call.update(status="UNKNOWN_AFTER_INTERRUPT")
                settle(call)
            if len(previous) != 1 or call["settlement"] != "ESTIMATED" or call["status"] != "OK":
                _pause(manager, row, "unresolved operation; reconciliation required")
            value = row["operation_results"][key]
            require(digest(value) == call["result_sha256"], "changed operation cache")
            return deepcopy(value)
        manager.charge_call(row, op)
        call = row["llm_calls"][-1]
        try:
            value = action()
            result_hash = digest(value)
        except Exception:
            if call.get("sent") is False:
                call["status"] = "NOT_SENT"
            elif call["status"] in ("PENDING", "OK"):
                call["status"] = "UNKNOWN_AFTER_INTERRUPT" if call["status"] == "PENDING" else "INVALID_RESPONSE"
            settle(call)
            _pause(manager, row, "provider failure; no automatic retry")
        settle(call)
        if (call["status"] != "OK" or call["settlement"] != "ESTIMATED" or
                not campaign.wall(state) or (call["live"] and call["measured_at"][:10] != call["price_review_date"])):
            if call["status"] == "OK" and call["settlement"] == "ESTIMATED":
                call["status"] = "UNVERIFIED"
            _pause(manager, row, "unverified receipt or overrun; reconciliation required")
        call["result_sha256"] = result_hash
        row.setdefault("operation_results", {})[key] = deepcopy(value)
        manager.db.save(state, row, "operation_result", operation=op)
        return value
