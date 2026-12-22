"""One approved, credential-free baseline. No live transport, resume or research commands."""
import ctypes
import hashlib
import json
import os
from pathlib import Path
import sys
import threading

HERE = Path(__file__).resolve().parent
CONSENT = "2fe3bbd4948cfd07520ae345aa72dcf05f9f55e84eb0921e18cc03b401b4d08b"


def check(ok):
    if not ok:
        raise RuntimeError("C2 precondition failed")


def offline(event, args):
    if event.startswith("socket.") and event != "socket.gethostname":
        raise PermissionError("C2 offline")
    if event == "open" and isinstance(args[0], (str, bytes)):
        if Path(os.fsdecode(args[0])).name.lower().startswith(".env"):
            raise PermissionError("C2 credential file forbidden")
    if event == "subprocess.Popen":
        env = os.environ if args[3] is None else args[3]
        check(not any(k.upper().endswith(("_KEY", "_TOKEN", "_SECRET", "_PASSWORD"))
                      for k in env))
        command = args[1]
        executable = args[0] or (command.split('"')[1] if command.startswith('"') else command.split()[0])
        name = Path(executable).name.lower()
        check(name in {"git", "git.exe", "python.exe"} or
              (name == "cmd.exe" and command.lower().endswith('/c "ver"')))
        if name == "python.exe":
            check(args[3] is not None and env.get("CUDA_VISIBLE_DEVICES") == "-1"
                  and "-I" in args[1] and "-S" in args[1])


def watchdog():
    # Windows x64 JOBOBJECT_EXTENDED_LIMIT_INFORMATION. Kill all descendants on close.
    from ctypes import wintypes as w
    check(ctypes.sizeof(ctypes.c_void_p) == 8)
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateJobObjectW.restype = w.HANDLE
    kernel.GetCurrentProcess.restype = w.HANDLE
    kernel.SetInformationJobObject.argtypes = [w.HANDLE, ctypes.c_int, w.LPVOID, w.DWORD]
    kernel.AssignProcessToJobObject.argtypes = [w.HANDLE, w.HANDLE]
    kernel.TerminateJobObject.argtypes = [w.HANDLE, w.UINT]
    job = kernel.CreateJobObjectW(None, None)
    check(job)
    limits = ctypes.create_string_buffer(144)
    w.DWORD.from_buffer(limits, 16).value = 0x2000
    check(kernel.SetInformationJobObject(job, 9, limits, len(limits)))
    check(kernel.AssignProcessToJobObject(job, kernel.GetCurrentProcess()))
    timer = threading.Timer(4575, kernel.TerminateJobObject, (job, 124))
    timer.daemon = True
    timer.start()


def runtime():
    check(sys.flags.isolated and sys.flags.no_site and sys.dont_write_bytecode)
    sys.addaudithook(offline)
    for file, sha in (("live_a.py", "101e276951fb786fc560d1ba315f1c397ccadcb10659ddb3a5bd1adf5c92016c"),
                      ("credentials.py", "4b8c9b84886eaf0c38cef1bf6f3d92ce4c3b0693a00dd6caef11ad0294f18bc9")):
        check(hashlib.sha256((HERE / file).read_bytes()).hexdigest() == sha)
    sys.path.insert(0, str(HERE))
    import live_a as app
    runner, budget = app.load_runtime()
    return app, runner, budget


def main():
    app, runner, budget = runtime()
    grant = json.loads(app.pinned(app.ROOT / "docs/p201c/c2_baseline_consent.json", CONSENT))
    state = app.inspect(budget)
    check(grant["scope"] == "baseline-only" and grant["batch"] == state["batch"] == app.PIN
          and grant["candidate"] == app.CANDIDATE and grant["cell"] == app.CELL
          and grant["price_date"] == app.current_day() == app.DATE
          and grant["plan_sha256"] == app.PLAN and state["status"] == "FROZEN"
          and not any(state[k] for k in ("sealed", "baseline", "blocked", "active", "iterations",
                                         "reserved_calls", "calls", "unknown")))
    watchdog()
    if sys.argv[1:] == ["--check"]:
        print("FROZEN / OFFLINE / WATCHDOG_READY")
        return
    check(sys.argv[1:] == ["--authorize-baseline", "--approve-batch", app.PIN,
                           "--price-date", app.DATE, "--approval-pin", CONSENT])
    with (app.BASE / ("c2-" + CONSENT + ".used")).open("xb") as stamp:
        stamp.write(json.dumps(state, sort_keys=True).encode())
        stamp.flush()
        os.fsync(stamp.fileno())
    check(app.execute(runner, "baseline-only", state))
    final = app.inspect(budget)
    check(final["baseline"] and final["status"] == "READY" and not final["calls"]
          and not final["iterations"] and not final["active"] and not final["blocked"])
    print(json.dumps(final))


if __name__ == "__main__":
    main()
