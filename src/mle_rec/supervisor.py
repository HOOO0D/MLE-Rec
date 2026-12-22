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
    started.touch(exist_ok=False)
    begin = time.perf_counter()
    status = "FAILED"
    with Path("worker.log").open("wb") as log:
        script = "execution.py" if req.get("architecture") else "worker.py"
        proc = subprocess.Popen([sys.executable, "-I", "-B", str(Path(__file__).with_name(script))],
                                stdout=log, stderr=subprocess.STDOUT, start_new_session=os.name != "nt")
        Path("pid").write_text(str(proc.pid))
        try:
            if proc.wait(timeout=req["limit"]) == 0:
                status = "OK"
        except subprocess.TimeoutExpired:
            status = "TIMEOUT"
            if os.name == "nt":
                subprocess.run(["taskkill", "/PID", str(proc.pid), "/T", "/F"],
                               capture_output=True, timeout=10)
            else:
                try:
                    os.killpg(proc.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
            if proc.poll() is None:
                proc.kill()
            proc.wait()
    duration = time.perf_counter() - begin
    if duration > req["limit"] and status == "OK":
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
