"""Transport fixtures are loaded exclusively for a verified synthetic assignment."""
from .. import deepseek, live_budget, study_runner
from ..schemas import require
from .batch import CELL


def transport(spec):
    require(spec["live"] is False and spec["runtime"]["live"] is False, "wrong transport")
    from acceptance.simulated_transport import DesignWire, MemoryWire, Wire, act

    mode = spec["experiment"]["memory"]["retrieval"]
    if mode == "staged":
        return DesignWire("LIVE-C")
    if mode == "off":
        class Abstain(Wire):
            def decide(self, view):
                require(not view["history_directory"] and "previous" not in view, "history leaked")
                return act("abstain", "No supported new contrast in the available evidence.", {})
        return Abstain("LIVE-C")
    return MemoryWire(spec["runtime"]["memory_condition"])


def continue_simulation(batch, spec, bill):
    wire = transport(spec)
    # A completed acquisition advances the scripted transport's per-campaign cursor.
    # Reconstruct counters only. Never replay a request or invent a cached decision.
    for db in batch.rglob("harness.sqlite3"):
        _, rows = live_budget._read(db)
        for row in rows:
            # The receipt can be committed before actions.advance records the action name.
            if any(c["stage"] == "action" and c["status"] == "OK" for c in row.get("llm_calls", [])):
                wire.rounds[row["campaign_id"]] += 1
    wire.offset = bill["calls"]
    with deepseek.simulated(wire):
        state = study_runner.run_cell(batch, CELL, simulate=True, resume=True)
    require(live_budget.summary(batch)["calls"] == wire.offset + len(wire.calls),
            "unexpected simulated receipt count")
    return state
