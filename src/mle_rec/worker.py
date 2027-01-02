"""Trusted entrypoints only. Launched in a fresh isolated Python process."""
from __future__ import annotations

import importlib.util
import json
import random
import sys
import time
from pathlib import Path

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import worker_guard
    sys.path.pop(0)
    worker_guard.install()
    worker_guard.runtime()

from filelock import FileLock


def load_module(path: str):
    spec = importlib.util.spec_from_file_location("entry", path)
    module = importlib.util.module_from_spec(spec)
    sys.modules["entry"] = module
    spec.loader.exec_module(module)
    return module


def _recommendation(relative):
    # Isolated workers do not import application packages or use the candidate's sys.path.
    package = Path(__file__).resolve().parent
    base = package / "experiment/recommendation"
    if not base.is_dir():
        base = package.parents[1] / "benchmarks/recommendation"
    return load_module(str(base / relative))


def bind_design(entry, model, method, config, request):
    objective = _recommendation("training/objective.py")
    objective.bind_design(entry, model, method, config, request,
                          _recommendation("interventions/sampling.py"), check_gradient)


def check_gradient(grad):
    import torch
    if not torch.isfinite(grad).all().item():
        raise ValueError("non-finite training gradient")
    return grad


def execute(request: dict, progress=None) -> dict:
    if progress is None:
        progress = {}
    progress["probe_stage"] = "import"
    stage, seed, config = request["stage"], request["seed"], request["config"]
    random.seed(seed)
    source = Path(request["source"])
    checkpoint = Path(request["checkpoint"])
    mock = request["adapter"] == "mock"
    extra = {}
    binding = request.get("binding")
    method = request.get("sampling")

    def observed(result):
        if method:
            result["method_sha256"] = method["method_sha256"]
            if stage == "train":
                result["sampling_witness"] = dict(sampler.witness(sampler.events*config["epochs"]),
                    initial=initial, final=sampling.tensors(model))
        if binding:
            result["score_witness"] = scoring.witness(model)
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
        gpu = config.get("device") != "cpu" and torch.cuda.is_available()
        torch.manual_seed(seed)
        np.random.seed(seed)
        if gpu:
            torch.cuda.reset_peak_memory_stats()
        entry = load_module(request["entry"])
        if method:
            sampling = _recommendation("interventions/sampling.py")
            spec = json.loads((source/sampling.FILE).read_bytes())
            sampling.verify_method(source,spec,method["method_sha256"])
            sampling.check(method["source_sha256"]==sampling.source_hash() and method["seed"]==seed
                           and all(sampling.sha((source/k).read_bytes())==v
                                   for k,v in method["manifest"].items()), "sampling source integrity")
            if stage in ("verify","train"):
                prefix = Path(config["train_file"])
                sampling.check(sampling.sha(prefix.read_bytes())==request["prefix_sha256"], "prefix integrity")
                rows = entry.histories(prefix,config)
                sampler = sampling.Sampler(rows,config["n_items"],spec,seed,entry.negative,config["epochs"])
                # The module belongs only to this isolated job. Keep batch construction and optimizer intact.
                entry.negative = sampler
        progress["probe_stage"] = "initialization"
        model = entry.build_model(source, config)
        if method and (any(k in spec for k in sampling.DESIGNS) or request.get("parent_spec")):
            bind_design(entry, model, spec, config, request)
        if method and stage=="train":
            initial = sampling.tensors(model)
        if binding:
            progress["probe_stage"] = "binding"
            scoring = _recommendation("interventions/scoring.py")
            spec = json.loads((source / scoring.FILE).read_bytes())
            if scoring.sha(scoring.normalize(spec)[0]) != binding["score_sha256"]:
                raise ValueError("score integrity")
            scoring.bind(model, spec)
            if stage == "train":
                def finite_gradient(grad):
                    if not torch.isfinite(grad).all().item():
                        raise ValueError("non-finite training gradient")
                for parameter in model.parameters():
                    parameter.register_hook(finite_gradient)
            if request.get("parent_spec"):
                model.parent_score = scoring.compile_score(request["parent_spec"])
        if not isinstance(model, torch.nn.Module):
            raise TypeError("build_model must return a PyTorch Module")
        count = sum(p.numel() for p in model.parameters())
        if request.get("architecture"):
            sys.path.insert(0, str(Path(__file__).parent))
        if request.get("diagnostic_groups"):
            tools = _recommendation("diagnostics/measurements.py")
            if stage == "train":
                extra["observer"] = tools.TrainingDiagnostics(model, seed)
            elif stage == "evaluate":
                groups = json.loads(Path(request["diagnostic_groups"]).read_text())
                extra["observer"] = (tools.P7Search(groups) if groups.get("version")==tools.P7_VERSION
                                     else tools.EvaluationDiagnostics(groups))
            else:
                raise ValueError("diagnostics unavailable for this stage")
        if stage in ("evaluate", "confirm", "predict"):
            state = torch.load(checkpoint, map_location="cpu", weights_only=True)
            if method:
                sampling.check(isinstance(state,dict) and set(state)=={"sampling","weights"}
                               and state["sampling"]==method, "sampler checkpoint integrity")
                state = state["weights"]
            if binding:
                state = scoring.unpack(state, binding)
            model.load_state_dict(state, strict=True)
            model.eval()
            with torch.inference_mode():
                if stage == "predict":
                    from prediction import predict
                    predict(model, request)
                    peak = torch.cuda.max_memory_allocated() / 2**20 if gpu else 0
                    return {"peak_gpu_memory": peak, "parameters": count}
                if extra and isinstance(extra["observer"], tools.P7Search):
                    metrics = extra["observer"].evaluate(entry, model, Path(request["validation_path"]),
                                                         request["protocol"])
                else:
                    metrics = entry.evaluate(model, Path(request["validation_path"]),
                                             request["protocol"], seed, **extra)
            peak = torch.cuda.max_memory_allocated() / 2**20 if gpu else 0
            return observed({"metrics": metrics, "peak_gpu_memory": peak, "parameters": count})
    if stage == "verify":
        progress["probe_stage"] = "verify"
        probe = load_module(str(Path(__file__).with_name("probe.py")))
        result = probe.run(entry, model, request, count)
        if method:
            result["method_sha256"] = method["method_sha256"]
            result["sampling_witness"] = sampler.witness(min(8,sampler.events))
        return result
    if stage != "train":
        raise ValueError("unknown operation")
    started = time.perf_counter()
    data = None if mock else Path(request["dataset_path"])
    result = entry.train(model, data, config, seed, **extra)
    peak = 0
    if mock:
        checkpoint.write_text(json.dumps(result, allow_nan=False), encoding="utf-8")
    else:
        if gpu:
            torch.cuda.synchronize()
            peak = torch.cuda.max_memory_allocated() / 2**20
        if any(not torch.isfinite(p).all().item() for p in model.parameters()):
            raise ValueError("non-finite trained parameters")
        state = model.state_dict()
        if method:
            state = dict(sampling=method, weights=state)
        torch.save(dict(binding=binding, weights=state) if binding else state, checkpoint)
    return observed({"training_time": time.perf_counter() - started, "peak_gpu_memory": peak,
                     "parameters": count})


if __name__ == "__main__":
    with FileLock("worker.lock"):
        if Path("cancelled").exists():
            raise SystemExit(1)
        payload = json.loads(Path("request.json").read_text(encoding="utf-8"))
        progress = {}
        try:
            result = execute(payload, progress)
            if "deadline" in payload:
                result["worker_guard"] = worker_guard.VERSION
            Path("output.json").write_text(json.dumps(result, allow_nan=False), encoding="utf-8")
        except Exception as exc:
            info = {"type": type(exc).__name__, "message": str(exc)[:400]}
            if payload.get("stage") == "verify" and "deadline" in payload:
                info.update(progress)
            Path("error.json").write_text(json.dumps(info), encoding="utf-8")
            raise
