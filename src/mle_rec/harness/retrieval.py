"""Meter memory reads and reuse the exact archived view after interruption."""
from __future__ import annotations

import json
import time

from .. import actions, campaign, verification as V
from ..memory import retrieval
from ..schemas import Record, fingerprint, require


def query_memory(manager, query: str) -> Record:
    """For a trusted controller holding the runner lock. Expose only the query string."""
    index = manager.state["active"]
    require(not actions.enabled(manager.state), "use the metered action interface")
    require(index and isinstance(query, str) and 0 < len(query) <= 512, "inactive or invalid query")
    row = manager.db.get(index)
    context = manager._recall(row, query)
    view = dict(recent_experiments=context["recent"], active_skills=context["skills"],
                retrieved_memory={k: context[k] for k in ("experiments", "failures", "semantic")
                                  if context[k]})
    retrieval.delivery(row, view, tool=True)
    manager.db.save(manager.state, row, "retrieval_delivered")
    return context

def recall(manager, r: Record, query: str) -> Record:
    t, s = manager.task, manager.state
    require(retrieval.enabled(s) and s["active"] == r["iteration"]
            and r["phase"] in ("PROPOSAL", "REFLECTION"), "inactive retrieval")
    campaign.check(manager)
    traces = r.setdefault("retrievals", [])
    if traces and traces[-1]["status"] == "PENDING":
        last = traces[-1]
        manager.budget.settle(r, last["limit"])
        last.update(status="INTERRUPTED", seconds=last["limit"], estimated=True)
        manager.db.save(s, r, "retrieval_interrupted")
        raise V.GateError("G0", "retrieval", V.RESOURCE, "unknown retrieval cost charged")
    limit = min(manager.budget.remaining()["seconds"], t.experiment_timeout,
                t.gpu_budget["experiment_seconds"] - r["gpu_seconds"])
    require(limit > 0, "retrieval budget exhausted")
    trace = dict(status="PENDING", phase=r["phase"], limit=limit, attempt=len(traces)+1)
    traces.append(trace)
    manager.db.save(s, r, "retrieval_reserved", limit=limit)
    start = time.perf_counter()
    try:
        context = manager.memory.retrieve(t, s, query, exclude=r["experiment_id"], trace=trace)
    except Exception as exc:
        trace.update(status="FAILED", error=type(exc).__name__)
        raise ValueError("retrieval unavailable: " + str(exc)[:160]) from exc
    except BaseException:
        trace.update(status="INTERRUPTED")
        raise
    else:
        trace.update(status="OK")
    finally:
        seconds = time.perf_counter()-start
        manager.budget.settle(r, seconds)
        trace.update(seconds=seconds, elapsed_ms=seconds*1000)
        if seconds > limit:
            trace["status"] = "OVER_BUDGET"
        manager.db.save(s, r, "retrieval_settled", seconds=seconds)
    require(seconds <= limit, "retrieval budget exhausted")
    return context


def cached_view(manager, r: Record, op: str) -> Record | None:
    # A crash between the atomic receipt/result save and the next transition
    # must not bill another retrieval or archive a fictitious second prompt.
    if not manager.runtime or campaign.call_key(r, op) not in r.get("operation_results", {}):
        return None
    plan = op == "plan_enhanced"
    entry = r["research_contexts"][-1] if plan else r["reflection_context"]
    prefix = "research" if plan else "reflection"
    path = manager.root / r["experiment_id"] / f"{prefix}_context_{r['provider_calls']-1}.json"
    require(entry["file"] == path.name and fingerprint(path) == entry["sha256"], "cached view integrity")
    return json.loads(path.read_bytes())
