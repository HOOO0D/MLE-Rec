"""No credentials until the approved batch, historical baseline and ledger agree."""
import time

from .. import live_budget, live_protocol, study_runner
from ..schemas import fingerprint, require
from ..skills import digest
from .batch import CELL
from .integrity import check_start

BASELINE = "1484bc98d7d00b0acab944ae9399e17f255a3097188d80949635a30792675f33"


def approval(args, spec):
    require(args.live is True and args.authorize_live is True and args.attest_controls is True
            and spec["live"] is True and args.approve_batch == digest(spec), "missing live approval")
    live_protocol.controls(spec, True, None, args.approve_batch, args.price_date)
    return dict(authorize_live=True, approve_batch=args.approve_batch, price_date=args.price_date)


def ready(batch, spec, template, bill):
    task, study, cfg, replies = live_protocol.resolve(spec, template, spec["cells"][0])
    require(cfg.api_retries == cfg.invalid_retries == 0 and not cfg.literature and replies is None
            and task.provider == "deepseek" and task.random_seeds == [42, 43, 44], "unexpected live assignment")
    folder = batch / "arms" / CELL / CELL
    live_protocol.check_root(batch, folder)
    live_protocol.check_resume(folder, task, study, cfg)
    state, rows = live_budget._read(folder / "harness.sqlite3")
    require(state["baseline"] and state["study"] == study and rows and
            state["calls"] == bill["roles"]["main"]["calls"], "inconsistent starting point")
    require(fingerprint(batch / "baseline.json") == BASELINE, "baseline mismatch")
    check_start(batch, task, folder, rows[0])
    remaining = state["started_at"] + spec["wall"] - time.time()
    require(remaining > spec["runtime"]["budget"]["request_seconds"], "insufficient remaining wall time")


def continue_live(batch, spec, template, bill, args, credentials, guard):
    controls = approval(args, spec)
    require(bill["live"] and not any(bill[k] for k in ("blocked", "unknown", "reserved_calls", "overrun")),
            "unsettled budget")
    ready(batch, spec, template, bill)
    maximum = sum(role["calls"] for role in spec["runtime"]["budget"]["roles"].values())
    live_protocol.check_date(args.price_date)
    with guard.authorized(credentials, maximum - bill["calls"]):
        state = study_runner.run_cell(batch, CELL, resume=True, **controls)
    after = live_budget.summary(batch)
    require(not after["blocked"] and after["calls"] == bill["calls"] + guard.posts,
            "unexpected live receipt count")
    return state
