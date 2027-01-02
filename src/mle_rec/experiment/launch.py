"""Shared lifecycle routing. StudyRunner alone runs and seals campaigns."""
import time

from filelock import FileLock

from .. import deepseek, live_budget, live_protocol, study_runner
from ..schemas import require
from ..skills import digest
from . import batch as batches, presentation
from .batch import CELL
from .config import read_config


def preview(source, args):
    config = read_config(batches.profile(source, args.experiment or "memory_with_skill"))
    result = dict(experiment=config, experiment_sha256=digest(config))
    if args.live:
        result.update(transport="live", price_review_required=True,
                      pricing=live_budget.design("LIVE-C")["pricing"])
    return result


def baseline(batch, controls, *, resume=False):
    def reject(_):
        raise ValueError("unexpected baseline request")

    if controls:
        state = study_runner.run_cell(batch, CELL, baseline_only=True, resume=resume, **controls)
    else:
        with deepseek.simulated(reject):
            state = study_runner.run_cell(batch, CELL, baseline_only=True, resume=resume, simulate=True)
    require(state["status"] == "READY" and state["baseline"] and state["champion"] == 0
            and state["calls"] == state["iterations"] == 0, "baseline not ready")


def advance(args, folder, spec, task, credentials, guard):
    batch = folder / "batch"
    require(not (batch / "sealed.json").exists(), "already sealed")
    folder_db = batch / "arms" / CELL / CELL
    live_protocol.check_root(batch, folder_db)
    bill = live_budget.summary(batch)
    require(not any(bill[k] for k in ("blocked", "reserved_calls", "unknown", "overrun")),
            "blocked batch")
    new = args.command in ("baseline", "run")
    if new:
        require(not (batch / "arms").exists() and not bill["roles"], "use resume")
    else:
        require("main" in bill["roles"], "missing baseline")
    controls = None
    if args.live:
        from . import live
        from .transport_guard import watchdog
        controls = live.approval(args, spec)
        require(guard is not None and credentials is not None, "missing live guard")
        seconds = spec["wall"]
        if not new:
            seconds = min(seconds, bill["roles"]["main"]["started_at"] + seconds - time.time())
        require(seconds > 0, "wall budget expired")
        watchdog(seconds)
    interrupted = False
    if not new:
        saved, _ = live_budget._read(folder_db / "harness.sqlite3")
        interrupted = not saved["baseline"]
        if interrupted:
            require(args.command == "resume" and saved["iterations"] == bill["calls"] == 0
                    and saved["status"] != "FAILED", "invalid interrupted baseline")
    if new or interrupted:
        baseline(batch, controls, resume=interrupted)
        bill = live_budget.summary(batch)
        require(not bill["blocked"] and bill["calls"] == 0, "baseline used budget")
        if interrupted or args.command == "baseline" or args.baseline_only:
            if args.live:
                live.ready(batch, spec, task, bill)
            return presentation.status(batch, spec)
    state, _ = live_budget._read(folder_db / "harness.sqlite3")
    require(state["baseline"] and state["status"] != "FAILED", "invalid checkpoint")
    if args.command == "continue":
        require(state["status"] == "READY" and state["iterations"] == bill["calls"] == 0,
                "legacy continuation requires untouched baseline")
    if args.live:
        state = live.continue_live(batch, spec, task, bill, args, credentials, guard)
    else:
        from .demo import continue_simulation
        state = continue_simulation(batch, spec, bill)
    require(state["status"] == "COMPLETED", "preserve incomplete run for inspection")
    study_runner.seal(batch)
    return presentation.results(folder, spec, publish=True)


def execute(args, source, folder, info, credentials=None, guard=None):
    require(study_runner.ROOT == source, "unexpected study source")
    if args.command == "check":
        return info
    if args.command == "plan":
        return preview(source, args)
    if args.command == "freeze" or (args.command == "run" and not args.live and not folder.exists()):
        batches.freeze(folder, source, args)
    elif args.command == "run":
        require(not args.experiment, "frozen profile cannot be overridden")
    require(folder.is_dir() and folder.resolve() == folder, "missing or foreign folder")
    lock = folder / ".entry.lock"
    require(lock.resolve() == lock and (not lock.exists() or lock.stat().st_nlink == 1), "foreign lock")
    with FileLock(lock, timeout=0):
        spec, template = batches.load(folder, args.live)
        batch = folder / "batch"
        if args.command in ("freeze", "status"):
            return presentation.status(batch, spec)
        if args.command in ("seal", "results"):
            publish = args.command == "seal"
            if publish and not (batch / "sealed.json").exists():
                study_runner.seal(batch)
            return presentation.results(folder, spec, publish=publish)
        return advance(args, folder, spec, template, credentials, guard)
