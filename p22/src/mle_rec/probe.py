"""Harness-owned verification worker. The adapter supplies examples, never verdicts."""
import math
import time


def run(entry, model, request: dict, count: int) -> dict:
    results = {"G1": {}, "G2": {}}
    times = {}
    start = time.perf_counter()
    active = "G1"
    name = "contract"
    peak = 0.0

    def check(key, valid, detail=""):
        nonlocal name
        name = key
        if valid is None:
            results[active][key] = ["NOT_VERIFIABLE", detail]
        elif valid:
            results[active][key] = ["PASS", detail]
        else:
            raise ValueError(detail or key)

    config = request["config"]
    mock = request["adapter"] == "mock"
    try:
        check("hypothesis_mechanism", None, "natural-language causality requires review")
        check("data_leakage", None, "file fingerprints cannot establish absence of leakage")
        if not request.get("bindings"):
            check("model_structure", None, "no trusted attribute bindings")
        for path, expected in request.get("bindings", []):
            name = "model_structure." + path
            value = model
            for component in path.split("."):
                value = getattr(value, component)
            check(name, type(value) in (int, float) and value == expected,
                  f"expected {expected}, observed {value}")
        if mock:
            for key in ("embedding", "trainable_gradients", "negative_sampling", "unused_parameters",
                        "loss_definition"):
                check(key, None, "scalar fixture has no tensor training contract")
            name = "scalar_forward"
            value = model.update(0.0)
            check("scalar_forward", isinstance(value, float) and value == model.STEP_SIZE,
                  "update(0) must equal configured step")
        else:
            import torch
            import torch.nn.functional as F

            name = "verification_batch"
            if not hasattr(entry, name):
                check(name, None, "missing verification_batch(config, seed)")
                raise LookupError("required probe unavailable")
            batch = entry.verification_batch(config, request["seed"])
            if request.get("sampling"):
                sampler = entry.negative
                check("sampling_method", sampler.draws==batch["negatives"].numel() and
                      (not sampler.exponent or sampler.contrast) and
                      bool((batch["negatives"]>0).all()) and
                      bool((batch["negatives"]<=config["n_items"]).all()),
                      request["sampling"]["method_sha256"])
            if request.get("architecture"):
                from architecture import ArchitectureVerifier
                name = "architecture_contract"
                ArchitectureVerifier.check(model, config, batch, request["reference"])
                check(name, True, "shape, dtype, index, causality, padding, modes, candidate scores")
                if request["reference"]:
                    check("reference_equivalence", True, "forward, loss, scores, gradients, count")
                check("intended_mechanism", None, "natural-language mechanism needs review")
            args = batch["args"]
            shapes = batch["input_shapes"]
            check("input_shapes", bool(args) and len(args) == len(shapes) and all(
                list(x.shape) == list(s) for x, s in zip(args, shapes)),
                f"expected {shapes}, observed {[list(x.shape) for x in args]}")
            if "negatives" in batch and "forbidden_ids" in batch:
                neg, bad = batch["negatives"], batch["forbidden_ids"]
                name = "negative_sampling"
                check("negative_sampling", neg.ndim == bad.ndim == 2 and
                      neg.dtype in (torch.int32, torch.int64) and bad.dtype in (torch.int32, torch.int64) and
                      neg.size(0) == bad.size(0) and neg.numel() > 0 and
                      not (neg.unsqueeze(-1) == bad.unsqueeze(1)).any().item(),
                      "probe negatives must exclude per-row forbidden ids")
            else:
                check("negative_sampling", None, "no paired negative/forbidden tensors")
            model.train()
            params = {k: p for k, p in model.named_parameters() if p.requires_grad}
            check("trainable_parameters", bool(params), f"{len(params)} trainable tensors")
            model.zero_grad(set_to_none=True)
            called = set()
            embeddings = {k for k, m in model.named_modules() if isinstance(m, torch.nn.Embedding)}
            hooks = [m.register_forward_hook(lambda m, i, o, key=k: called.add(key))
                     for k, m in model.named_modules() if k in embeddings]
            name = "forward"
            try:
                prediction = model(*args)
            finally:
                for hook in hooks:
                    hook.remove()
            check("output_shape", list(prediction.shape) == list(batch["output_shape"]),
                  f"expected {batch['output_shape']}, observed {list(prediction.shape)}")
            check("embedding", not (embeddings - called) if embeddings else None,
                  f"not called: {sorted(embeddings - called)}" if embeddings else "no nn.Embedding")
            name = "finite_output"
            check("finite_output", torch.isfinite(prediction).all().item(), "NaN/Inf check on output")
            name = "loss"
            loss = entry.compute_loss(prediction, batch, config)
            check("scalar_loss", loss.ndim == 0 and torch.isfinite(loss).item(),
                  "expected finite scalar loss")
            ref = request["reference_loss"]
            if ref:
                fn = {"mse": F.mse_loss, "cross_entropy": F.cross_entropy,
                      "bce_logits": F.binary_cross_entropy_with_logits}[ref]
                expected = fn(prediction, batch["target"])
                if hasattr(entry, "design"):
                    if ref != "bce_logits" or not request.get("sampling"):
                        raise ValueError("unbound objective")
                    objective, reg = entry.design["loss"], entry.design["reg"]
                    shifted = prediction - objective["margin"]
                    if objective["kind"] == "softplus":
                        expected = fn(shifted, batch["target"])
                    else:
                        residual = torch.clamp_min(-shifted, 0.)
                        expected = residual.pow(2 if objective["kind"] == "squared_hinge" else 1).mean()
                    if reg["weight"]:
                        u, pos, neg = args
                        vectors = torch.cat((model.user_embedding.weight[u], model.item_embedding.weight[pos],
                                             model.item_embedding.weight[neg]), dim=1)
                        power = 1 if reg["kind"] == "l1" else 2
                        expected = expected + reg["weight"] * vectors.abs().pow(power).sum() / len(u)
                    ref = "independent pair loss and embedding penalty"
                check("loss_definition", torch.allclose(expected, loss), f"reference {ref}")
            else:
                check("loss_definition", None, "no trusted reference loss")
            check("autograd_graph", loss.requires_grad, "loss must be connected to autograd")
            name = "backward"
            loss.backward()
            missing = [k for k, p in params.items() if p.grad is None]
            check("unused_parameters", not missing, f"missing gradients: {missing}")
            grads = [p.grad.coalesce().values() if p.grad.is_sparse else p.grad
                     for p in params.values()]
            check("trainable_gradients", all(torch.isfinite(g).all().item() for g in grads),
                  "NaN/Inf check on gradients")
            check("nonzero_gradient", any(torch.count_nonzero(g).item() for g in grads),
                  "at least one gradient must be nonzero")
            if request.get("binding") or hasattr(entry, "design"):
                check("both_embeddings", all(torch.count_nonzero(g).item() for g in grads),
                      "both embeddings must have nonzero gradients")
                users, pos, neg = args
                with torch.no_grad():
                    scores = model.score_candidates(users, None, torch.stack([pos, neg], -1))
                    check("pair_catalog", torch.allclose(prediction, scores[:, 0]-scores[:, 1]),
                          "pair and catalog margins must agree")
                    if request.get("parent_spec"):
                        u = model.user_embedding(users)
                        prior = (model.parent_score(u, model.item_embedding(pos))
                                 - model.parent_score(u, model.item_embedding(neg)))
                        check("changed_margin", not torch.allclose(prior, prediction),
                              "indistinguishable from parent on probe")

        times["G1"] = time.perf_counter() - start
        active = "G2"
        start = time.perf_counter()
        check("import", True, "trusted entry loaded")
        check("initialization", True, f"{count} parameters")
        name = "smoke_training"
        if mock:
            check("forward", True, f"update(0)={value}")
            check("loss", math.isfinite((value - 1) ** 2), "finite scalar squared error")
            check("backward", None, "mock update is analytic, no autograd")
            check("optimizer_step", True, "scalar update executed")
            check("parameter_update", value != 0, "weight must change")
            check("finite", math.isfinite(value), "scalar must be finite")
            check("gpu_memory", None, "CPU fixture")
        else:
            check("forward", True, f"output shape {list(prediction.shape)}")
            check("loss", True, f"probe loss {loss.detach().item():.7g}")
            check("backward", True, "backpropagated G1 probe loss")
            before = {k: p.detach().clone() for k, p in params.items()}
            name = "optimizer_step"
            torch.optim.SGD(list(params.values()), lr=0.01).step()
            check(name, True, "one harness SGD step")
            check("parameter_update", any(not torch.equal(p, before[k]) for k, p in params.items()),
                  "at least one trainable tensor must change")
            check("finite", all(torch.isfinite(p).all().item() for p in params.values()),
                  "NaN/Inf check after update")
        name = "smoke_training"
        entry.smoke_test(model, config)
        check(name, True, "trusted smoke_test completed")
        if not mock:
            gpu = any(p.is_cuda for p in params.values())
            if gpu:
                peak = torch.cuda.max_memory_allocated() / 2**20
            cap = request["peak_limit"]
            check("gpu_memory", (cap is None or peak <= cap) if gpu else None,
                  f"{peak} MiB peak" if gpu else "CPU probe")
    except Exception as exc:
        if name not in results[active]:
            results[active][name] = ["FAIL", f"{type(exc).__name__}: {str(exc)[:400]}"]
    times[active] = time.perf_counter() - start
    return dict(parameters=count, peak_gpu_memory=peak, diagnostics=results, durations=times)
