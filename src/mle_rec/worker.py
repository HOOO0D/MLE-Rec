"""Trusted entrypoints only. Launched with python -I -B in a fresh process."""
from __future__ import annotations

import importlib.util
import json
import random
import sys
import time
from pathlib import Path

from filelock import FileLock


def load_module(path: str):
    spec = importlib.util.spec_from_file_location("entry", path)
    module = importlib.util.module_from_spec(spec)
    sys.modules["entry"] = module
    spec.loader.exec_module(module)
    return module


def execute(request: dict) -> dict:
    stage, seed, config = request["stage"], request["seed"], request["config"]
    random.seed(seed)
    source = Path(request["source"])
    checkpoint = Path(request["checkpoint"])
    mock = request["adapter"] == "mock"
    extra = {}

    def observed(result):
        if extra:
            result["diagnostics"] = extra["observer"].finish()
            Path("diagnostics.json").write_text(json.dumps(result["diagnostics"], allow_nan=False))
        return result

    if mock:
        entry = load_module(request["entry"])
        if stage in ("evaluate", "confirm"):
            weights = json.loads(checkpoint.read_text(encoding="utf-8"))
            return {"metrics": entry.evaluate(weights, request["validation_path"],
                                              request["protocol"], seed)}
        sys.path.insert(0, str(source))
        import model
        count = 1
    else:
        import torch
        import numpy as np
        torch.manual_seed(seed)
        np.random.seed(seed)
        if torch.cuda.is_available():
            torch.cuda.reset_peak_memory_stats()
        entry = load_module(request["entry"])
        model = entry.build_model(source, config)
        if not isinstance(model, torch.nn.Module):
            raise TypeError("build_model must return a PyTorch Module")
        count = sum(p.numel() for p in model.parameters())
        if request.get("architecture"):
            sys.path.insert(0, str(Path(__file__).parent))
        if request.get("diagnostic_groups"):
            tools = load_module(str(Path(__file__).with_name("diagnostics.py")))
            extra["observer"] = (tools.TrainingDiagnostics(model, seed) if stage == "train" else
                                 tools.EvaluationDiagnostics(json.loads(
                                     Path(request["diagnostic_groups"]).read_text())))
        if stage in ("evaluate", "confirm", "predict"):
            state = torch.load(checkpoint, map_location="cpu", weights_only=True)
            model.load_state_dict(state, strict=True)
            model.eval()
            with torch.inference_mode():
                if stage == "predict":
                    from prediction import predict
                    predict(model, request)
                    peak = torch.cuda.max_memory_allocated() / 2**20 if torch.cuda.is_available() else 0
                    return {"peak_gpu_memory": peak, "parameters": count}
                metrics = entry.evaluate(model, Path(request["validation_path"]),
                                         request["protocol"], seed, **extra)
            peak = torch.cuda.max_memory_allocated() / 2**20 if torch.cuda.is_available() else 0
            return observed({"metrics": metrics, "peak_gpu_memory": peak, "parameters": count})
    if stage == "verify":
        probe = load_module(str(Path(__file__).with_name("probe.py")))
        return probe.run(entry, model, request, count)
    if stage != "train":
        raise ValueError("unknown operation")
    started = time.perf_counter()
    data = None if mock else Path(request["dataset_path"])
    result = entry.train(model, data, config, seed, **extra)
    peak = 0
    if mock:
        checkpoint.write_text(json.dumps(result, allow_nan=False), encoding="utf-8")
    else:
        if torch.cuda.is_available():
            torch.cuda.synchronize()
            peak = torch.cuda.max_memory_allocated() / 2**20
        if any(not torch.isfinite(p).all().item() for p in model.parameters()):
            raise ValueError("non-finite trained parameters")
        torch.save(model.state_dict(), checkpoint)
    return observed({"training_time": time.perf_counter() - started, "peak_gpu_memory": peak,
                     "parameters": count})


if __name__ == "__main__":
    with FileLock("worker.lock"):
        if Path("cancelled").exists():
            raise SystemExit(1)
        payload = json.loads(Path("request.json").read_text(encoding="utf-8"))
        try:
            result = execute(payload)
            Path("output.json").write_text(json.dumps(result, allow_nan=False), encoding="utf-8")
        except Exception as exc:
            Path("error.json").write_text(json.dumps({"type": type(exc).__name__,
                "message": str(exc)[:400]}), encoding="utf-8")
            raise
