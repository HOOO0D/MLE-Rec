"""One user-directed launch from the verified C2 checkpoint. No restart or retry command."""
import hashlib
import json
import os
from pathlib import Path
import sys
import threading
import time

HERE = Path(__file__).resolve().parent
BATCH = "40e3192d0add7311be8b045572ccc8b682717bfb012dc5d73f0f8f5ffae1cbf6"
DATE = "2026-12-22"
CONSENT = "134335e0-275d-4f5c-bf9b-e819177c44ea"
POSTS = 0
CHILDREN = 0
ARMED = False


def check(ok):
    if not ok:
        raise RuntimeError("C3 precondition failed")


def guard(event, args):
    global POSTS, CHILDREN
    if event == "subprocess.Popen":
        c2.offline(event, args)
        CHILDREN += 1
    elif event in ("os.system", "os.exec", "os.spawn", "os.startfile", "os.posix_spawn"):
        raise PermissionError
    elif event.startswith("socket.") and event != "socket.gethostname":
        check(ARMED)
        if event == "socket.getaddrinfo":
            check(args[0] == "api.deepseek.com" and args[1] == 443)
    elif event == "http.client.connect":
        check(ARMED and args[1:3] == ("api.deepseek.com", 443))
    elif event == "http.client.send":
        client, data = args
        check(ARMED and client.host == "api.deepseek.com" and client.port == 443)
        if data.startswith(b"POST "):
            check(data.startswith(b"POST /chat/completions HTTP/1.1\r\n") and POSTS < 15)
            POSTS += 1


def main():
    global c2, ARMED
    check(sys.flags.isolated and sys.flags.no_site and sys.dont_write_bytecode)
    execute = sys.argv[1:] == ["--authorize-live", "--approve-batch", BATCH,
                               "--price-date", DATE, "--consent", CONSENT]
    check(execute or sys.argv[1:] == ["--check"])
    for name, pin in (("live_a.py", "101e276951fb786fc560d1ba315f1c397ccadcb10659ddb3a5bd1adf5c92016c"),
                      ("credentials.py", "4b8c9b84886eaf0c38cef1bf6f3d92ce4c3b0693a00dd6caef11ad0294f18bc9"),
                      ("c2_baseline.py", "45fdcc503b6246b15a7e55d64377a61c5af6d2ec0046d51c68b5ebadf7d84e9e")):
        check(hashlib.sha256((HERE / name).read_bytes()).hexdigest() == pin)
    sys.path.insert(0, str(HERE))
    import c2_baseline as c2
    import live_a as app
    import credentials
    sys.addaudithook(credentials.protect_children)
    sys.addaudithook(guard)
    runner, lb = app.load_runtime()
    checkpoint = app.inspect(lb)
    check(checkpoint["batch"] == app.PIN == BATCH and checkpoint["cell"] == "LIVE-A_17"
          and app.current_day() == app.DATE == DATE and checkpoint["date_valid"]
          and checkpoint["status"] == "READY" and checkpoint["baseline"]
          and not any(checkpoint[k] for k in ("sealed", "active", "iterations", "blocked", "calls",
                                             "reserved_calls", "unknown", "known_tokens", "guarded_cny")))
    c1 = json.loads(app.pinned(app.ROOT / "runs/c1-deepseek-20261222/connection_receipt.json",
                    "2d1b5eaf39973931834e5896fbb10ed5d471981ddeaa05a276cd469003c2e8de"))
    check(c1["mode"] == "real" and c1["receipt"]["status"] == "OK" and not c1["unsettled"])
    spec, template = runner.load(app.BATCH)
    from mle_rec import v15, live_protocol
    task, study, cfg, _ = v15.resolve(spec, template, spec["cells"][0])
    folder = app.BATCH / "arms" / app.CELL / app.CELL
    live_protocol.controls(spec, True, None, BATCH, DATE)
    live_protocol.check_root(app.BATCH, folder)
    live_protocol.check_resume(folder, task, study, cfg)
    state, rows = lb._read(folder / "harness.sqlite3")
    check(len(rows) == 1 and state["baseline"] == "LIVE-A_17-0000" and spec["wall"] == 4575)
    v15.check_start(app.BATCH, task, folder, rows[0])
    deadline = state["started_at"] + spec["wall"]
    check(abs(deadline - 1797926322.763841) < 0.01 and deadline > time.time() + 45)
    check(credentials.credential()[0] == "PRESENT")
    stamp = app.BASE / ("c3-" + CONSENT + ".used")
    check(not stamp.exists())
    c2.watchdog()
    print(json.dumps(dict(checkpoint=checkpoint, seconds_left=round(deadline-time.time(), 2))), flush=True)
    if not execute:
        return 0
    timer = threading.Timer(deadline-time.time(), os._exit, args=(124,))
    timer.daemon = True
    timer.start()
    with stamp.open("x", encoding="utf-8") as f:
        json.dump(dict(action="run-live-a", annotation=CONSENT, basis="user_chat", checkpoint=checkpoint,
                       external_controls_attested=False, deadline=deadline, date=DATE,
                       plan_sha256=app.PLAN, candidate=app.CANDIDATE), f)
        f.flush()
        os.fsync(f.fileno())
    ARMED = True
    try:
        ok = app.execute(runner, "run-live-a", checkpoint)
    finally:
        ARMED = False
    result = app.inspect(lb)
    print(json.dumps(dict(checkpoint=result, posts=POSTS, checked_children=CHILDREN)), flush=True)
    return 0 if ok and not result["blocked"] and result["status"] == "COMPLETED" else 2


if __name__ == "__main__":
    try:
        code = main()
    except BaseException as error:
        trace = error.__traceback__
        locations = []
        while trace:
            locations.append([Path(trace.tb_frame.f_code.co_filename).name, trace.tb_lineno])
            trace = trace.tb_next
        print(json.dumps(dict(error=type(error).__name__, locations=locations, posts=POSTS,
                              checked_children=CHILDREN)))
        code = 2
    sys.exit(code)
