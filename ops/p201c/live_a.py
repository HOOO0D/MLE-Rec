"""Single-process launcher for the reviewed LIVE-A_17 batch. Start with -I -S -B."""
from contextlib import nullcontext
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import runpy
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import credentials

ROOT = HERE.parents[1]
BASE = ROOT / "runs/paid-ae943988"
SOURCE = BASE / "source"
BATCH = BASE / "A"
CELL = "LIVE-A_17"
PIN = "40e3192d0add7311be8b045572ccc8b682717bfb012dc5d73f0f8f5ffae1cbf6"
CANDIDATE = "3f764e5e92c46a4b204de69de0e416e47ca0877b14efa19a5df5bf91298470a5"
ENTRY = "3a103a262bf9cca129a203ea115b23e899395aa2b5fca3de3e3bf46ef656ef4d"
PLAN = "291c628cc03e5c9ad7e57f6b6630d3476fce8c5ade9c6120e0aa330361fbb923"
DATE = "2026-12-22"
READ = {"check-runtime", "prepare-live-a", "status"}
EXECUTE = {"baseline-only", "run-live-a", "resume-live-a"}


def require(ok):
    if not ok:
        raise ValueError("precondition failed")


def pinned(path, pin):
    require(path.absolute() == path.resolve() and path.is_file())
    raw = path.read_bytes()
    require(sha256(raw).hexdigest() == pin)
    return raw


def verify_source():
    # Run the pinned A verifier before importing any module from the flat tree.
    entry = SOURCE / "acceptance/p201_rc.py"
    pinned(entry, ENTRY)
    raw = pinned(SOURCE / "docs/p201/candidate-a.json", CANDIDATE)
    rc = runpy.run_path(str(entry))
    verifier = rc["validator"]()
    data = rc["snapshot"](verifier, SOURCE, flat=True)
    require(verifier["_encode"](rc["describe"](verifier, data)) == raw)


def load_runtime():
    require(not credentials.ambient_conflict())
    require(ROOT == Path(r"E:\AI\MLE-Rec") and Path(sys.executable) == Path(r"E:\AI\envs\torch-learning\python.exe"))
    require(BASE.resolve() == BASE and BATCH.resolve() == BATCH)
    os.chdir(SOURCE)
    os.environ.update(CUDA_VISIBLE_DEVICES="-1", OMP_NUM_THREADS="1",
                      HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1", GIT_OPTIONAL_LOCKS="0")
    sys.path.append(str(Path(sys.executable).parent / "Lib/site-packages"))
    plan = json.loads(pinned(ROOT / "docs/p201c/live_a_plan.json", PLAN))
    verify_source()
    sys.path[:0] = [str(SOURCE / "src"), str(SOURCE)]
    from mle_rec import live_budget, study_runner, v15
    from mle_rec.skills import digest

    require(study_runner.ROOT == SOURCE)
    for path in (BATCH / "batch.json", BATCH / "freeze.json", BASE / "public/task.yaml",
                 BASE / "public/commitment.json", *(BASE / "public" / (k + ".tsv")
                                                   for k in ("train", "search", "confirm"))):
        require(path.resolve() == path and path.is_file())
    # Bind the reviewed spec BEFORE any task path from it is consumed.
    require(digest(study_runner.read(BATCH / "batch.json")) == PIN == plan["batch_pin"])
    spec, template = study_runner.load(BATCH)
    require(digest(spec) == PIN and spec["live"] is True and spec["runtime"]["unit"] == "LIVE-A")
    task, study, cfg, replies = v15.resolve(spec, template, spec["cells"][0])
    require(task.campaign_id == CELL and task.provider == "deepseek" and replies is None
            and study["comparison"]["memory"] and not cfg.actions and not cfg.literature
            and cfg.api_retries == cfg.invalid_retries == 0 and cfg.skill_mode == "STATIC"
            and spec["runtime"]["price_date"] == DATE and spec["runtime"]["price_calendar"] == "regular")
    require(study_runner.read(BASE / "public/commitment.json") == spec["commitment"])
    for name, mod in list(sys.modules.items()):
        if name.split(".")[0] in {"mle_rec", "acceptance", "benchmark_p7", "backbone"}:
            if getattr(mod, "__file__", None):
                require(Path(mod.__file__).resolve().is_relative_to(SOURCE))
    return study_runner, live_budget


def current_day():
    return datetime.now(timezone(timedelta(hours=8))).date().isoformat()


def inspect(budget):
    bill = budget.summary(BATCH)
    folder = BATCH / "arms" / CELL / CELL
    state = {}
    if bill["roles"]:
        require(set(bill["roles"]) == {"main"})
        state, _ = budget._read(folder / "harness.sqlite3")
        require(state["status"] in {"READY", "CREATED", "BASELINE", "RUNNING", "PAUSED", "COMPLETED", "FAILED"})
    elif (BATCH / "arms").exists() or (BATCH / "baseline.json").exists():
        raise ValueError("incomplete checkpoint")
    return dict(cell=CELL, batch=PIN, date_valid=current_day() == DATE,
                sealed=(BATCH / "sealed.json").exists(), status=state.get("status", "FROZEN"),
                baseline=bool(state.get("baseline")) and (BATCH / "baseline.json").is_file(),
                iterations=state.get("iterations", 0), active=state.get("active") is not None,
                **{k: bill[k] for k in ("calls", "known_tokens", "reserved_calls", "unknown",
                                       "guarded_cny", "blocked")})


def authorize(action, args, state):
    # Fixed positional arguments prevent option abbreviation and accidental CLI passthrough.
    paid = action != "baseline-only"
    switch = "--authorize-live" if paid else "--authorize-baseline"
    require(action in EXECUTE and len(args) == 7 and args[:6] ==
            [switch, "--approve-batch", PIN, "--price-date", DATE, "--approval-pin"])
    require(state["batch"] == PIN and state["date_valid"] and current_day() == DATE
            and not state["sealed"] and not state["blocked"] and not state["reserved_calls"]
            and not state["unknown"] and state["calls"] < 15)
    if paid:
        require(state["baseline"] and state["status"] in {"READY", "PAUSED", "RUNNING"})
        if action == "run-live-a":
            require(state["status"] == "READY" and not state["iterations"]
                    and not state["calls"] and not state["active"])
        else:
            require(state["calls"] or state["active"] or state["iterations"])
    else:
        require(state["status"] in {"FROZEN", "CREATED", "BASELINE", "PAUSED", "READY"}
                and not state["calls"] and not state["baseline"] and not state["iterations"])
    # This digest must come from a separate operator review. It is not a signature.
    require(re.fullmatch("[0-9a-f]{64}", args[6]))
    grant = credentials.local_file(BASE / "approvals" / (args[6] + ".json"))
    record = json.loads(pinned(grant, args[6]))
    required = ["isolation", "wall_stop", "rollback_protection"]
    if paid:
        required += ["baseline", "price_calendar", "provider_terms", "egress", "external_limits"]
    require(re.fullmatch("[0-9a-f]{32}", record["approval_id"]))
    expected = dict(approval_id=record["approval_id"], action=action, price_date=DATE, plan_sha256=PLAN,
                    checkpoint=state, approved=required)
    require(json.dumps(record, sort_keys=True) == json.dumps(expected, sort_keys=True))
    return grant


def execute(runner, action, state):
    baseline = action == "baseline-only"
    with nullcontext() if baseline else credentials.injected():
        result = runner.run_cell(BATCH, CELL, authorize_live=True, approve_batch=PIN,
                                 price_date=DATE, baseline_only=baseline, resume=state["status"] != "FROZEN")
    return result["status"] in {"READY", "COMPLETED"}


def main(argv):
    action, *args = argv or ["status"]
    require(sys.flags.isolated and sys.flags.no_site and sys.dont_write_bytecode)
    if action == "check-env":
        status = (credentials.credential(args[0] if args else "all")[0]
                  if args in ([], ["--process"], ["--key"]) else credentials.INVALID)
        print(status)
        return 0 if status == "PRESENT" else 2
    require(action in EXECUTE or (action in READ and not args))
    if action in EXECUTE:
        require(len(args) == 7)
    sys.addaudithook(credentials.protect_children)
    runner, budget = load_runtime()
    state = inspect(budget)
    ok = True
    if action in EXECUTE:
        grant = authorize(action, args, state)
        # Consume once even on interruption. The independent ledger must still guard rollback.
        with grant.with_suffix(".used").open("xb") as stamp:
            stamp.write(action.encode("ascii"))
            stamp.flush()
            os.fsync(stamp.fileno())
        ok = execute(runner, action, state)
        state = inspect(budget)
        if action == "baseline-only":
            ok = ok and state["baseline"] and not state["calls"]
    elif action == "prepare-live-a":
        # Revalidate the existing batch only. No freeze, re-signing, or rollover.
        ok = state["status"] == "FROZEN" and state["date_valid"] and not state["sealed"]
    print(json.dumps(dict(runtime_verified=True, checkpoint=state, c0_live_admission="BLOCKED")))
    return 0 if ok and not state["blocked"] else 2


if __name__ == "__main__":
    try:
        code = main(sys.argv[1:])
    except BaseException:
        print(credentials.INVALID if sys.argv[1:2] == ["check-env"] else "BLOCKED")
        code = 2
    sys.exit(code)
