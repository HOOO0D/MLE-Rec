"""Independent LIVE-A replication with response diagnostics. One start, no retry."""
import hashlib
import json
import os
from pathlib import Path
import sys
import time

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
BASE = ROOT / "runs/c4-048e5e66"
BATCH = "36621f9cc1872ca4cbccea84aa36fb050a98e6a49c0ae77f0551408e2bcb2b53"
SOURCE_PIN = "3fa6b77f493ebee5e217af63c526c4e490b6c43ff96d84e2653b777a1f756594"
CONSENT = "048e5e66-44e8-4963-96fa-4ec0d3d7bf26"
DATE = "2026-12-22"


def check(ok):
    if not ok:
        raise RuntimeError("C4 verification failed")


def runtime():
    check(sys.flags.isolated and sys.flags.no_site and sys.dont_write_bytecode)
    check(ROOT == Path(r"E:\AI\MLE-Rec") and Path(sys.executable) == Path(r"E:\AI\envs\torch-learning\python.exe"))
    check(BASE.resolve() == BASE and (BASE / "source").resolve() == BASE / "source")
    for name, pin in (("live_a.py", "101e276951fb786fc560d1ba315f1c397ccadcb10659ddb3a5bd1adf5c92016c"),
                      ("credentials.py", "4b8c9b84886eaf0c38cef1bf6f3d92ce4c3b0693a00dd6caef11ad0294f18bc9"),
                      ("c2_baseline.py", "45fdcc503b6246b15a7e55d64377a61c5af6d2ec0046d51c68b5ebadf7d84e9e"),
                      ("c3_live.py", "d80964f0367a3cc508ca569d29b3a4aeec81a6fba1542847dbb764ff386d0e5c")):
        check(hashlib.sha256((HERE / name).read_bytes()).hexdigest() == pin)
    sys.path.insert(0, str(HERE))
    import credentials
    import c2_baseline
    import c3_live as guard
    import live_a as app
    guard.c2 = c2_baseline
    check(not credentials.ambient_conflict())
    sys.addaudithook(credentials.protect_children)
    sys.addaudithook(guard.guard)
    original = app.BATCH
    app.BASE, app.SOURCE, app.BATCH = BASE, BASE / "source", BASE / "A"
    app.CANDIDATE, app.PIN = SOURCE_PIN, BATCH
    os.chdir(app.SOURCE)
    os.environ.update(CUDA_VISIBLE_DEVICES="-1", OMP_NUM_THREADS="1", HF_HUB_OFFLINE="1",
                      TRANSFORMERS_OFFLINE="1", GIT_OPTIONAL_LOCKS="0")
    sys.path.append(str(Path(sys.executable).parent / "Lib/site-packages"))
    app.verify_source()
    sys.path[:0] = [str(app.SOURCE / "src"), str(app.SOURCE)]
    from mle_rec import study_runner as runner, live_budget as lb, v15, deepseek
    from mle_rec.skills import digest
    check(runner.ROOT == app.SOURCE and app.BATCH.resolve() == app.BATCH)
    check(digest(runner.read(app.BATCH / "batch.json")) == BATCH)
    spec, template = runner.load(app.BATCH)
    old = runner.read(original / "batch.json")
    check(digest(old) == guard.BATCH and digest(spec) == BATCH and set(spec) == set(old))
    check({k for k in spec if spec[k] != old[k]} == {"code","root_sha256","task","inputs","template_sha256"})
    for k in ("task", "inputs"):
        check(json.dumps(old[k],sort_keys=True).replace("paid-ae943988", BASE.name) == json.dumps(spec[k],sort_keys=True))
    check(spec["commitment"] == runner.read(BASE / "public/commitment.json"))
    files = spec["code"]["files"]
    before = old["code"]["files"]
    check(files.keys() == before.keys() and {k for k in files if files[k] != before[k]} == {"src/mle_rec/deepseek.py"})
    check(spec["provider"] == deepseek.profile() and spec["runtime"]["price_date"] == DATE)
    task, study, cfg, replies = v15.resolve(spec,template,spec["cells"][0])
    check(task.campaign_id == app.CELL and task.provider == "deepseek" and replies is None
          and study["comparison"]["memory"] and not cfg.actions and not cfg.literature
          and cfg.api_retries == cfg.invalid_retries == 0 and cfg.skill_mode == "STATIC")
    return app, runner, lb


def main(args):
    live = args == ["--authorize-live", "--approve-batch", BATCH, "--price-date", DATE, "--consent", CONSENT]
    check(live or args == ["--check"])
    app,runner,lb = runtime()
    import c3_live as guard
    from mle_rec import v15,live_protocol
    from mle_rec.schemas import fingerprint
    from acceptance.p8_campaign import check_baseline
    spec,template = runner.load(app.BATCH)
    task, study, cfg, _ = v15.resolve(spec,template,spec["cells"][0])
    check(app.current_day() == DATE)
    live_protocol.controls(spec,True,None,BATCH,DATE)
    state = app.inspect(lb)
    stamp = BASE / "start.used"
    check(state["status"] == "FROZEN" and state["date_valid"] and not stamp.exists() and
          not any(state[k] for k in ("baseline","iterations","calls","sealed","blocked","active","reserved_calls","unknown")))
    guard.c2.watchdog()
    print(json.dumps(state), flush=True)
    if not live:
        return 0
    check(app.credentials.credential()[0] == "PRESENT")
    with stamp.open("x",encoding="utf-8") as f:
        json.dump(dict(consent=CONSENT, batch=BATCH, candidate=SOURCE_PIN, start=time.time(),
                       scope="one independent five-round LIVE-A", external_controls_attested=False),f)
        f.flush()
        os.fsync(f.fileno())
    check(app.execute(runner,"baseline-only",state))
    ready = app.inspect(lb)
    folder = app.BATCH / "arms" / app.CELL / app.CELL
    live_protocol.check_resume(folder,task,study,cfg)
    s,rows = lb._read(folder / "harness.sqlite3")
    check(ready["status"] == "READY" and ready["baseline"] and not ready["calls"] and
          not ready["iterations"] and not ready["blocked"] and len(rows) == 1 and s["champion"] == 0)
    check_baseline(rows[0],task)
    v15.check_start(app.BATCH,task,folder,rows[0])
    check(fingerprint(app.BATCH / "baseline.json") == "1484bc98d7d00b0acab944ae9399e17f255a3097188d80949635a30792675f33")
    check(app.current_day() == DATE and s["started_at"] + spec["wall"] > time.time() + 45)
    print("BASELINE MATCH",flush=True)
    guard.ARMED = True
    try:
        app.execute(runner,"run-live-a",ready)
    finally:
        guard.ARMED = False
    final = app.inspect(lb)
    print(json.dumps(dict(state=final, posts=guard.POSTS, checked_children=guard.CHILDREN)),flush=True)
    return 0 if final["status"] == "COMPLETED" and not final["blocked"] else 2


if __name__ == "__main__":
    try:
        code = main(sys.argv[1:])
    except BaseException as error:
        trace = error.__traceback__
        locations = []
        while trace:
            locations.append([Path(trace.tb_frame.f_code.co_filename).name, trace.tb_lineno])
            trace = trace.tb_next
        print(json.dumps(dict(error=type(error).__name__,locations=locations)))
        code = 2
    sys.exit(code)
