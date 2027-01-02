"""Validate a locked campaign, resume pending work and drive the state machine."""
from __future__ import annotations

import subprocess
import time

from .. import campaign, source_http
from ..reporting import export
from ..schemas import Record, require
from .runtime import environment


def run_locked(manager, pause_flag, command, count, *, authorize_sources, source_transport) -> Record:
    from . import settings

    db, s = manager.db, manager.state
    spec = None
    if s.get("campaign", {}).get("literature", {}).get("mode") == "live":
        if authorize_sources is True:
            manager.source_transport = source_http.https
            manager.source_origin = "live"
        elif source_transport is not None and source_transport is not source_http.https:
            manager.source_transport = source_transport
        if command != "baseline" and s["status"] not in ("COMPLETED", "FAILED"):
            require(manager.source_transport is not None and not s.get("study"),
                    "live not authorized")
    if "campaign" in s:
        if not manager.runtime:
            campaign.check(manager)
        if s["campaign"]["stage"]=="BENCHMARK" and (s["status"] not in ("COMPLETED","FAILED")
                or s["study"]["comparison"].get("protocol")=="p7-v15"):
            from ..study_runner import load
            from ..skills import digest as study_digest
            base=next((path for path in manager.root.parents if (path/"batch.json").is_file()),None)
            require(base and not (base/"sealed.json").exists(), "inactive study batch")
            spec, _ = load(base)
            require(study_digest(spec) == s["study"]["batch"], "inactive study batch")
            if manager.runtime:
                require(spec.get("runtime") == manager.runtime, "study runtime drift")
        if manager.runtime:
            try:
                campaign.check(manager)
            except campaign.Pause:
                export(manager.root, manager.task, s, db.history())
                return s
    if s["status"] in ("COMPLETED", "FAILED"):
        export(manager.root, manager.task, s, db.history())
        return s
    if (manager.task.provider == "openai_compatible" and
            ((command == "run" and s["baseline"] and not manager.budget.exhausted())
             or (command == "resume" and s["active"]))):
        current = settings()
        require(s.get("llm", current) == current,
                "provider model, endpoint, prompt or pricing changed. Use a new campaign")
        s.pop("provider_error", None)
    if command == "resume":
        if "campaign" in s:
            s["interventions"].append(dict(action="resume",iteration=s["active"]))
        pause_flag.unlink(missing_ok=True)
        if s["status"] == "PAUSED" and s["active"] is None:
            s["status"] = "READY" if s["baseline"] else "CREATED"
            db.save(s, None, "resumed")
        count = int(s["active"] is not None)
    else:
        require(s["active"] is None and s["status"] != "PAUSED", "use resume first")
        require((command == "baseline") == (s["baseline"] is None),
                "run baseline exactly once before candidates")
        if command == "baseline":
            count = 1
    require(s["environment"] == environment(), "environment or harness changed")
    for _ in range(count):
        if s["active"] is None:
            if _stop_before_round(manager, command, spec):
                break
            r = manager.create(command == "baseline")
        else:
            r = _recover(manager)
        if not _drive(manager, r, pause_flag):
            return s
        export(manager.root, manager.task, s, db.history())
        if s["status"] != "READY":
            break
    return s


def _stop_before_round(manager, command, spec):
    db, s = manager.db, manager.state
    if "campaign" in s:
        reason = campaign.exhausted(s, db.history(), reserve=command != "baseline")
        if not reason and manager._cycle() and s["iterations"] >= 3:
            from .. import live_cycle
            if not live_cycle.available(db.history()):
                if manager._study_due():
                    # Even without R4, require the same published boundary as create().
                    live_cycle.verify(manager.root.parent, manager.root, manager.task,
                                      manager.comparison, spec, s)
                s.update(status="COMPLETED", reason="SEARCH_SPACE_EXHAUSTED",
                         ended_at=time.time())
                db.save(s, None, "search_space_exhausted")
                export(manager.root, manager.task, s, db.history())
                return True
        if reason:
            s.update(status="COMPLETED",reason=reason)
            db.save(s,None,"budget_stop")
            export(manager.root, manager.task, s, db.history())
            return True
    return command != "baseline" and bool(manager.budget.exhausted())


def _recover(manager):
    db, s = manager.db, manager.state
    r = db.get(s["active"])
    manager.check_reservation(r)
    s.update(status="RUNNING" if s["active"] else "BASELINE")
    if s["reason"] == "unresolved job, resume to reconcile":
        s["reason"] = None
    db.save(s, r, "resumed")
    return r


def _drive(manager, r, pause_flag):
    db, s = manager.db, manager.state
    while r["phase"] != "COMPLETED":
        if pause_flag.exists():
            s["status"] = "PAUSED"
            if "campaign" in s:
                s["interventions"].append(dict(action="pause",iteration=s["iterations"]))
            db.save(s, r, "paused")
            return False
        try:
            manager.advance(r)
        except campaign.Pause:
            export(manager.root, manager.task, s, db.history())
            return False
        except (OSError, ValueError, RuntimeError, KeyError, TypeError,
                AttributeError, SyntaxError, subprocess.SubprocessError) as exc:
            manager.handle_error(r, exc)
    return True
