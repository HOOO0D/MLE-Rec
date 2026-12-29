"""One optional literature lookup in PROPOSAL. Harness owns authorization and receipts."""
import json
from pathlib import Path
import time

from . import campaign, sources, source_http as http
from .schemas import dump, fingerprint, require, write
from .skills import digest


def run_step(manager, row, operation, request, action, *, local=None):
    """Persist before dispatch. Unknown outcomes consume the full reservation once."""
    s, db, task = manager.state, manager.db, manager.task
    config = s["campaign"].get("literature", {})
    ledger = row.setdefault("literature", {}) if local is None else local
    meter = s.setdefault("source_meter", dict(requests=0, bytes=0, last=0))
    previous = ledger.get(operation)
    if previous:
        if previous["status"] == "PENDING":
            manager.budget.settle(row, previous["limit"])
            previous.update(status="UNKNOWN", seconds=previous["limit"], estimated=True)
            db.save(s, row, "source_interrupted", operation=operation)
        if (s["campaign"].get("actions") and previous["status"] in ("UNKNOWN","INTERRUPTED")
                and previous.get("requests", 1 if local is None else 0)):
            from .actions import pause
            pause(manager, row)
        require(previous["status"] == "OK" and previous["request"] == request
                and previous["sha256"] == digest(previous["result"]), "source receipt integrity")
        return previous["result"]
    limit = min(http.TIMEOUT, manager.budget.remaining()["seconds"], task.experiment_timeout,
                task.gpu_budget["experiment_seconds"] - row["gpu_seconds"])
    require(limit > 0, "source time budget exhausted")
    receipt = ledger[operation] = dict(request=request, status="PENDING", limit=limit,
                                       bytes=0, requests=0, retries=0)
    db.save(s, row, "source_reserved", operation=operation, limit=limit)
    start = time.perf_counter()

    def get(host, path, kind):
        require(config["mode"] == "live" and manager.source_transport is not None
                and not s.get("study") and not receipt["requests"], "live not authorized")
        require(meter["requests"] < config["max_requests"], "source request budget exhausted")
        delay = max(0, meter["last"] + 1 - time.time())
        require(delay < limit, "source rate budget exhausted")
        if delay:
            time.sleep(delay)
        meter.update(requests=meter["requests"]+1, bytes=meter["bytes"]+http.MAX_BYTES, last=time.time())
        receipt.update(requests=1, bytes=http.MAX_BYTES, host=host, endpoint=kind)
        db.save(s, row, "source_http_reserved", operation=operation, bytes=http.MAX_BYTES)
        return http.checked_get(manager.source_transport, host, path, kind,
                                limit-(time.perf_counter()-start), receipt)

    try:
        result = action(get)
        require(time.perf_counter()-start <= limit, "source timeout")
        receipt.update(status="OK", sha256=digest(result), result=result)
    except Exception as exc:
        if receipt["requests"] and "status_code" not in receipt and s["campaign"].get("actions"):
            from .actions import pause
            receipt.update(status="UNKNOWN")
            pause(manager, row)
        reason = type(exc).__name__
        if type(exc) is ValueError and str(exc) in (
                "source request budget exhausted", "source rate budget exhausted", "source timeout",
                "strict search miss", "strict read miss", "live not authorized", "rate limited",
                "technical source changed", "article identity changed", "invalid source media type"):
            reason = str(exc)
        receipt.update(status="FAILED", error=reason[:100])
        raise RuntimeError("INVALID_RESPONSE source operation failed: " + reason[:100]) from exc
    except BaseException:
        receipt.update(status="INTERRUPTED")
        raise
    finally:
        seconds = time.perf_counter()-start
        receipt.update(seconds=seconds)
        manager.budget.settle(row, seconds)
        if receipt["requests"]:
            meter["bytes"] += receipt["bytes"] - http.MAX_BYTES
        db.save(s, row, "source_settled", operation=operation, seconds=seconds)
    return result


def provider(manager, row, op, ctx):
    if manager.task.provider != "local_policy":
        key = campaign.call_key(row, op)
        need = 4 if op == "source_query_enhanced" else 3
        if manager.workspace.policy.level == "L2":
            need += 1
        require(key in row.get("operation_results", {}) or manager.budget.remaining()["calls"] >= need,
                "source planning budget exhausted")
    require(len(dump(ctx).encode()) <= manager.task.context_bytes, "source context too large")
    return campaign.invoke(manager, row, op, lambda: manager.agent.source_action(op, ctx))


def consult(manager, row, view):
    """Trusted entry point for one query, one selection and at most one visible excerpt."""
    state = manager.state
    require(row["phase"] == "PROPOSAL" and state["active"] == row["iteration"]
            and sources.enabled(state), "inactive source lookup")
    campaign.check(manager)
    config = state["campaign"]["literature"]
    ledger = row.setdefault("literature", {})
    ledger["mode"] = config["mode"]
    if "query" not in ledger:
        ctx = dict(champion=view["champion_summary"], task=view["task_specification"],
                   permitted_terms=sorted(sources.WORDS), sources=config["sources"])
        if manager.task.provider in ("mock", "local_policy"):
            ctx["offline_query"] = config.get("offline_query")
        ledger["query"] = provider(manager, row, "source_query_enhanced", ctx)
    query = ledger["query"]
    if query == {"skip": True}:
        view["remaining_budget"] = manager.budget.remaining()
        return
    tool = sources.SourceTool(config)
    def search(get):
        tool.get = get
        hits = tool.search(query)
        return dict(documents=tool.docs, hits=hits)
    result = run_step(manager, row, "search", query, search)
    tool.docs = result["documents"]
    hits = result["hits"]
    selection = item = None
    if hits:
        if "selection" not in ledger:
            ctx = dict(purpose=query["purpose"], untrusted_hits=hits)
            if manager.task.provider in ("mock", "local_policy"):
                ctx["offline_kind"] = config.get("offline_kind", "abstract")
            ledger["selection"] = provider(manager, row, "source_read_enhanced", ctx)
        if ledger["selection"] != {"skip": True}:
            selection = ledger["selection"]
            def read(get):
                tool.get = get
                return tool.read(selection)
            item = run_step(manager, row, "read", selection, read)
    publish(manager, row, tool, query, selection, item)
    ledger["visible"] = []
    view["remaining_budget"] = manager.budget.remaining()
    if item and item["status"] == "AVAILABLE":
        view["external_evidence"] = [item]
        if len(dump(view).encode()) > manager.task.context_bytes:
            del view["external_evidence"]
            ledger["clipped"] = True
        else:
            ledger["visible"] = [item["evidence_id"]]


def publish(manager, row, tool, query, selection, item):
    config = manager.state["campaign"]["literature"]
    ledger = row["literature"]
    if config["mode"] == "live":
        snapshot = sources.capture(manager.source_origin, query, tool.docs, selection, item)
        dest = manager.root/row["experiment_id"]/"source_snapshot.json"
        dest.parent.mkdir(exist_ok=True)
        if not dest.exists():
            write(dest, dump(snapshot))
        require(json.loads(dest.read_bytes()) == snapshot, "source cache integrity")
        ledger["snapshot_sha256"] = snapshot["sha256"]
        ledger["origin"] = snapshot["payload"]["origin"]
    else:
        ledger["snapshot_sha256"] = config["snapshot"]["sha256"]
        ledger["origin"] = config["snapshot"]["payload"]["origin"]


def binding(row, root):
    raw = row.get("structured_proposal", {})
    h = raw.get("hypothesis", {})
    citations = [e for e in h.get("evidence_ids", []) if e.startswith("EV:external:")]
    if not citations:
        return None
    ledger = row["literature"]
    context = row["research_contexts"][-1]
    path = Path(root)/row["experiment_id"]/context["file"]
    require(fingerprint(path) == context["sha256"], "source context integrity")
    view = json.loads(path.read_bytes())
    item, = view["external_evidence"]
    for op in ("search", "read"):
        step = ledger[op]
        require(step["status"] == "OK" and step["sha256"] == digest(step["result"]),
                "source receipt integrity")
    doc = sources.selection(ledger["read"]["request"], ledger["search"]["result"]["documents"])
    sources.verify_fragment(item, doc)
    if ledger["mode"] == "live":
        saved = json.loads((path.parent/"source_snapshot.json").read_bytes())
        require(saved == sources.capture(ledger["origin"], ledger["query"],
                ledger["search"]["result"]["documents"], ledger["selection"], item),
                "source snapshot integrity")
    else:
        policy = json.loads((Path(root)/"campaign_spec.json").read_bytes())["literature"]
        saved = policy["snapshot"]
        sources.open_frozen(saved)
    require(saved["sha256"] == ledger["snapshot_sha256"]
            and ledger["search"]["request"] == ledger["query"]
            and ledger["read"]["request"] == ledger["selection"], "source binding integrity")
    require(item == ledger["read"]["result"] and citations == ledger["visible"] == [item["evidence_id"]],
            "forbidden external citation")
    link = dict(evidence_id=item["evidence_id"], source_id=item["source_id"], version=item["version"],
                snapshot=ledger["snapshot_sha256"], claim=h["external_claim"], hypothesis=digest(h),
                change=digest(raw["change"]), parent=row["parent_commit"], experiment=row["experiment_id"])
    if "method_evidence" in view:
        link.update(location={k:item[k] for k in ("identifier","kind","content_version","rights",
                    "start","count","sha256","truncated")}, conditions=h["assumptions"],
                    interpretation=h["suspected_mechanism"], limitations=h["uncertainty"],
                    local_choices=raw["experiment_plan"]["controlled_variables"])
    if sources.is_paper(saved):
        from . import paper_evidence
        paper_evidence.bind(row, view, policy, link)
    elif "method_evidence" in view:
        from .method_evidence import VERSION
        require(view["method_evidence"] == VERSION, "method source integrity")
    return link


def verify(row, root):
    require(binding(row, root) == row.get("source_link"), "external citation integrity")
