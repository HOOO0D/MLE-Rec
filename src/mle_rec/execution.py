"""Trusted broker for controlled SASRec jobs. Never imports Candidate Python."""
from __future__ import annotations

import importlib.util
import json
from pathlib import Path
import secrets
import shutil
import subprocess
import sys
import tempfile
from typing import Protocol

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import worker_guard
    sys.path.pop(0)
    worker_guard.runtime()
else:
    from . import worker_guard

from filelock import FileLock

HERE = Path(__file__).resolve().parent
BENCHMARK = HERE / "experiment/recommendation"
if not BENCHMARK.is_dir():
    BENCHMARK = HERE.parents[1] / "benchmarks/recommendation"
MEASUREMENTS = BENCHMARK / "diagnostics/measurements.py"


def trusted(path: Path):
    spec = importlib.util.spec_from_file_location("trusted", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class ExecutionBackend(Protocol):
    def run(self, stage: Path, output: Path, timeout: float) -> None: ...


class TrustedLocalNumeric:
    def run(self, stage, output, timeout):
        req = json.loads((output / "request.json").read_bytes())
        env = worker_guard.environment(output, req["config"])
        with (output / "sandbox.log").open("xb") as log:
            subprocess.run([sys.executable, "-I", "-B", "-S", str(stage/"worker.py")], cwd=output,
                           env=env, close_fds=True, stdin=subprocess.DEVNULL, stdout=log,
                           stderr=subprocess.STDOUT, check=True, timeout=timeout)


class IsolatedCodePatch:
    def run(self, stage, output, timeout):
        trusted(HERE/"sandbox.py").launch(stage, output, timeout)


class HiddenOrder:
    def __init__(self, validation, features, length):
        self.inverse = []
        self.offset = 0
        rng = secrets.SystemRandom()
        with validation.open(encoding="ascii") as stream, features.open("x") as dest:
            for line in stream:
                uid, *row = map(int, line.split())
                items = row[:101]
                history = row[101:][-length:]
                order = list(range(101))
                rng.shuffle(order)
                inverse = [0]*101
                for j, k in enumerate(order):
                    inverse[k] = j
                self.inverse.append(inverse)
                print(uid, *(items[k] for k in order), *([0]*(length-len(history))), *history, file=dest)

    def read(self, path, expected):
        import numpy as np
        import torch
        if len(self.inverse) != expected or path.stat().st_size != expected*101*4:
            raise ValueError("prediction count mismatch")
        x = torch.from_numpy(np.fromfile(path, dtype="<f4").reshape(expected, 101))
        if not torch.isfinite(x).all():
            raise ValueError("nonfinite predictions")
        self.scores = x.gather(1, torch.tensor(self.inverse))

    def __call__(self, count):
        self.offset += count
        return self.scores[self.offset-count:self.offset]


def broker(req, base):
    stage, output = base/"input", base/"output"
    stage.mkdir()
    output.mkdir()
    backend = {"trusted_local_numeric": TrustedLocalNumeric,
               "isolated_code_patch": IsolatedCodePatch}[req["backend"]]()
    isolated = isinstance(backend, IsolatedCodePatch)
    worker_root = Path("/input") if isolated else stage
    target = Path("/work") if isolated else output
    predicting = req["stage"] in ("evaluate", "confirm")
    for name in ("worker.py", "worker_guard.py", "guard.py", "architecture.py", "prediction.py",
                 "probe.py"):
        shutil.copyfile(HERE/name, stage/name)
    diagnostics = stage / "experiment/recommendation/diagnostics/measurements.py"
    diagnostics.parent.mkdir(parents=True)
    shutil.copyfile(MEASUREMENTS, diagnostics)
    (stage/"source").mkdir()
    for name in ("amazon.py", "components.py", "sasrec.py", "modular.py"):
        shutil.copyfile(Path(req["source"])/name, stage/"source"/name)
    # Only the factory is needed during inference. The evaluator never enters the guest.
    config = dict(req["config"])
    job = dict(config=config, stage=req["stage"], seed=req["seed"], adapter="torch",
               architecture=True, reference=req["reference"], source=str(worker_root/"source"),
               entry=str(worker_root/"entry.py"), checkpoint=str(target/"weights.pt"))
    if predicting:
        job.update(stage="predict", checkpoint=str(worker_root/"weights.pt"), features=str(worker_root/"features"))
        shutil.copyfile(req["checkpoint"], stage/"weights.pt")
        config.pop("train_file", None)
        order = HiddenOrder(Path(req["validation_path"]), stage/"features", config["max_len"])
        (stage/"entry.py").write_text(
            "import sys\ndef build_model(source, config):\n"
            "    sys.path.insert(0, str(source))\n    from amazon import build\n    return build(config)\n")
    else:
        shutil.copyfile(req["entry"], stage/"entry.py")
        shutil.copyfile(req["training_input"], stage/"training.tsv")
        config["train_file"] = str(worker_root/"training.tsv")
        if job["stage"] == "verify":
            job.update({k: req[k] for k in ("bindings", "reference_loss", "peak_limit")})
        else:
            job["dataset_path"] = config["train_file"]
            if req.get("diagnostic_groups"):
                job["diagnostic_groups"] = True
    path = stage/"request.json" if isolated else output/"request.json"
    path.write_text(json.dumps(job), encoding="utf-8")
    try:
        backend.run(stage, output, req["limit"])
    finally:
        for name in ("error.json", "isolation.json", "sandbox.log", "epochs.jsonl",
                     "diagnostics.json", "gradients.json", "weights.pt"):
            if (output/name).is_file():
                shutil.copyfile(output/name, name)
    result = json.loads((output/"output.json").read_text(encoding="utf-8"))
    if predicting:
        order.read(output/"scores.bin", req["protocol"]["validation_users"])
        observer = None
        if req.get("diagnostic_groups"):
            observer = trusted(MEASUREMENTS).EvaluationDiagnostics(
                json.loads(Path(req["diagnostic_groups"]).read_text()))
        metrics = trusted(Path(req["entry"])).evaluate(None, Path(req["validation_path"]),
            req["protocol"], req["seed"], observer=observer, predictions=order)
        if order.offset != len(order.inverse):
            raise ValueError("not all predictions consumed")
        result["metrics"] = metrics
        if observer:
            result["diagnostics"] = observer.finish()
            Path("diagnostics.json").write_text(json.dumps(result["diagnostics"], allow_nan=False))
    if isolated:
        result["isolation"] = json.loads(Path("isolation.json").read_text())
    Path("output.json").write_text(json.dumps(result, allow_nan=False))


if __name__ == "__main__":
    with FileLock("worker.lock"):
        if Path("cancelled").exists():
            raise SystemExit(1)
        with tempfile.TemporaryDirectory() as tmp:
            broker(json.loads(Path("request.json").read_text(encoding="utf-8")), Path(tmp))
