"""Enforce a reservation even if the CLI disappears. One durable receipt per job."""
from __future__ import annotations

import json
import hashlib
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import worker_guard
    sys.path.pop(0)
    worker_guard.runtime()
else:
    from . import worker_guard

from filelock import FileLock


def supervise() -> None:
    receipt = Path("receipt.json")
    if receipt.exists():
        return
    started = Path("started")
    req = json.loads(Path("request.json").read_text(encoding="utf-8"))
    if started.exists():
        # Lost supervisor, e.g. machine restart. Never trust a partial output or
        # dispatch a duplicate worker. Charge the entire unconfirmed reservation.
        with FileLock("worker.lock", timeout=req["limit"]):
            Path("cancelled").touch()
            tmp = Path("receipt.tmp")
            tmp.write_text(json.dumps(dict(status="INTERRUPTED", seconds=req["limit"],
                                           exit_code=None, estimated=True)))
            tmp.replace(receipt)
        return
    # Recovered reservations have the same absolute wall cutoff, not a fresh lease.
    limit = req["limit"]
    if "deadline" in req:
        limit = min(limit, req["deadline"] - time.time())
        if limit <= 0:
            tmp = Path("receipt.tmp")
            tmp.write_text(json.dumps(dict(status="TIMEOUT", seconds=0, exit_code=None)))
            tmp.replace(receipt)
            return
    env = worker_guard.environment(Path.cwd(), req["config"])
    started.touch(exist_ok=False)
    begin = time.perf_counter()
    status = "FAILED"
    with Path("worker.log").open("wb") as log:
        script = "execution.py" if req.get("architecture") else "worker.py"
        proc = subprocess.Popen([sys.executable, "-I", "-B", "-S", str(Path(__file__).with_name(script))],
                                env=env, close_fds=True, stdin=subprocess.DEVNULL, stdout=log,
                                stderr=subprocess.STDOUT, start_new_session=os.name != "nt")
        Path("pid").write_text(str(proc.pid))
        try:
            if proc.wait(timeout=max(0, limit - (time.perf_counter() - begin))) == 0:
                status = "OK"
        except subprocess.TimeoutExpired:
            status = "TIMEOUT"
            if os.name == "nt":
                taskkill = Path(env["SYSTEMROOT"]) / "System32/taskkill.exe"
                try:
                    subprocess.run([taskkill, "/PID", str(proc.pid), "/T", "/F"], env=env,
                                   stdin=subprocess.DEVNULL, close_fds=True, capture_output=True, timeout=10)
                except (OSError, subprocess.TimeoutExpired):
                    pass  # Direct kill below still applies.
            else:
                try:
                    os.killpg(proc.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
            if proc.poll() is None:
                proc.kill()
            proc.wait()
    duration = time.perf_counter() - begin
    if duration > limit or ("deadline" in req and time.time() >= req["deadline"]):
        status = "TIMEOUT"
    tmp = Path("receipt.tmp")
    result = dict(status=status, seconds=duration, exit_code=proc.returncode)
    if status == "OK" and ("binding" in req or "sampling" in req):
        result["output_sha256"] = hashlib.sha256(Path("output.json").read_bytes()).hexdigest()
    if "sampling" in req:
        result["method_sha256"] = req["sampling"]["method_sha256"]
        result["request_sha256"] = hashlib.sha256(Path("request.json").read_bytes()).hexdigest()
        if status=="OK" and req["stage"]=="train":
            result["weights_sha256"] = hashlib.sha256(Path("weights.pt").read_bytes()).hexdigest()
    tmp.write_text(json.dumps(result))
    tmp.replace(receipt)


if __name__ == "__main__":
    with FileLock("supervisor.lock"), FileLock(Path.cwd().parents[2] / ".device.lock", timeout=0):
        supervise()
