"""Trusted, read-only measurements. Also loaded by isolated workers without package imports."""
from __future__ import annotations

import hashlib
import json
import math
import random
import statistics as stats
import time
from collections import Counter, defaultdict
from pathlib import Path


def quantile(ordered, p):
    """Nearest rank, including endpoint p=1."""
    return ordered[max(0, math.ceil(len(ordered) * p) - 1)]


P7_VERSION = "p7-observe-v1"


def prefix_hash(items):
    return hashlib.sha256(" ".join(map(str, items)).encode("ascii")).hexdigest()


class DatasetProfiler:
    def profile(self, train: Path, manifest: dict, *, p7=False) -> tuple[dict, dict]:
        start = time.perf_counter()
        counts, lengths = Counter(), []
        prefixes = []
        sha = hashlib.sha256()
        with train.open("rb") as f:
            for line in f:
                sha.update(line)
                user, *items = map(int, line.split())
                if user != len(lengths) or not items or len(items) != len(set(items)):
                    raise ValueError("invalid training histories")
                lengths.append(len(items))
                if p7:
                    prefixes.append(prefix_hash(items))
                counts.update(items)
        lengths.sort()
        n, m, total = len(lengths), len(counts), sum(lengths)
        if not n or not m or min(counts) != 1 or max(counts) != m:
            raise ValueError("invalid training catalog")
        for k, v in dict(users=n, items=m, train_events=total, train_sha256=sha.hexdigest()).items():
            if manifest.get(k, v) != v:
                raise ValueError("training manifest mismatch")
        head = sorted(counts, key=lambda i: (-counts[i], i))[:math.ceil(m * .2)]
        groups = dict(head=head, activity_cut=stats.median(lengths), length_cut=quantile(lengths, .90))
        if p7:
            active = sum(x > groups["activity_cut"] for x in lengths)
            groups.update(version=P7_VERSION, prefixes=prefixes,
                          population=dict(active=active, less_active=n-active))
        density = total / (n*m)
        values = dict(number_of_users=n, number_of_items=m, number_of_interactions=total,
                      interaction_density=density, sparsity=1-density,
                      mean_interactions_per_user=total/n, median_interactions_per_user=stats.median(lengths),
                      sequence_length_min=lengths[0], sequence_length_mean=total/n,
                      sequence_length_median=stats.median(lengths), sequence_length_max=lengths[-1],
                      sequence_length_p90=groups["length_cut"], sequence_length_p95=quantile(lengths, .95),
                      item_popularity_distribution=dict(Counter(counts.values())),
                      user_activity_distribution=dict(Counter(lengths)),
                      head_item_ratio=len(head)/m, tail_item_ratio=(m-len(head))/m,
                      interaction_concentration=sum(counts[i] for i in head)/total)
        valid = manifest.get("validation_users")
        cold, few = manifest.get("cold_targets"), manifest.get("insufficient_negatives")
        if valid is not None and (not 0 <= valid <= n or
                (cold is not None and few is not None and cold + few + valid != n)):
            raise ValueError("invalid validation coverage")
        values.update(eligible_validation_users=valid, cold_start_target_count=cold,
                      insufficient_negatives_count=few,
                      excluded_validation_users=n-valid if valid is not None else None,
                      validation_coverage=valid/n if valid is not None else None)
        methods = dict(general="train.tsv rows U, distinct items I, events N. Density=N/(U*I), "
                               "sparsity=1-density. Mean=N/U, median=middle or middle pair average.",
                       sequence="Full deduplicated training prefix lengths over U. Nearest-rank p90/p95.",
                       histograms="Frequency -> item count over I or prefix length -> user count over U.",
                       popularity="Head=ceil(0.2*I) most frequent items, ascending ID breaks ties. "
                                  "Ratios divide by I. Concentration=head events/N.",
                       coverage="Frozen manifest: eligible/U, excluded=U-eligible. Cold and insufficient "
                                "counts among U. No validation labels read.")
        return dict(dataset_hash=sha.hexdigest(), values=values, methods=methods,
                    seconds=time.perf_counter()-start), groups


def dynamics(rows: list[dict], direction="maximize") -> list[str]:
    # Descriptive flags only. No convergence or overfitting verdicts.
    flags = []
    losses = [r["training_loss"] for r in rows if r.get("training_loss") is not None]
    if any(r.get("nonfinite_loss_count") for r in rows):
        flags.append("NONFINITE_LOSS")
    changes = [(b-a)/max(abs(a), 1e-12) for a, b in zip(losses, losses[1:])]
    if any(d > .2 for d in changes):
        flags.append("SUDDEN_LOSS_INCREASE")
    if len(changes) >= 4:
        last = changes[-4:]
        if max(map(abs, last)) <= .005:
            flags.append("LOSS_PLATEAU")
        elif all(-.02 <= d <= 0 for d in last):
            flags.append("SLOW_CONVERGENCE")
        if sum(a*b < 0 for a, b in zip(last, last[1:])) >= 2 and max(map(abs, last)) > .1:
            flags.append("TRAINING_INSTABILITY")
    val = [r["validation_metric_if_scheduled"] for r in rows if r.get("validation_metric_if_scheduled") is not None]
    if len(val) > 1 and (val[-1] - val[-2]) * (1 if direction == "maximize" else -1) < 0:
        flags.append("VALIDATION_DEGRADATION")
    return flags


def sync(model):
    import torch
    device = next(model.parameters()).device
    if device.type == "cuda":
        torch.cuda.synchronize(device)


class GradientCollector:
    """Read detached gradients immediately after backward. Current trainers use FP32, no AMP."""
    def __init__(self, model, interval=50):
        import torch.nn as nn
        self.interval = interval
        self.parts = []
        for name, module in model.named_modules():
            kind = ("embedding" if isinstance(module, nn.Embedding) else
                    "normalization" if isinstance(module, nn.LayerNorm) else
                    "attention" if "attention" in name.lower() else
                    "ffn" if "ffn" in name.lower() else "other")
            self.parts.extend((kind, p) for p in module.parameters(recurse=False) if p.requires_grad)

    def sample(self, step: int, *, scale_state="fp32"):
        import torch
        if (step-1) % self.interval:
            return None
        if scale_state not in ("fp32", "unscaled"):
            raise ValueError("collect AMP gradients only after unscale")
        parts, missing, total = [], 0, 0
        kinds = []
        for kind, param in self.parts:
            grad = param.grad
            if grad is None:
                missing += 1
                continue
            grad = grad.detach()
            total += grad.numel()
            if grad.is_sparse:
                grad = grad.coalesce().values()
            g = grad.float()
            parts.append(torch.stack([g.norm(), g.abs().sum(), g.abs().max(),
                                      g.count_nonzero(), g.isnan().sum(), g.isinf().sum()]).double())
            kinds.append(kind)
        values = torch.stack(parts).cpu().tolist() if parts else []
        norms = defaultdict(float)
        for kind, row in zip(kinds, values):
            norms[kind] += row[0] ** 2
        nan, inf = (int(sum(x[k] for x in values)) for k in (4, 5))
        valid = total > 0 and not nan and not inf
        return dict(step=step, scale_state=scale_state, missing_gradient_count=missing,
                    nan_gradient_count=nan, inf_gradient_count=inf,
                    global_gradient_l2_norm=math.sqrt(sum(norms.values())) if valid else None,
                    per_module_gradient_norm={k: math.sqrt(v) if math.isfinite(v) else None
                                              for k, v in norms.items()},
                    mean_absolute_gradient=sum(x[1] for x in values)/total if valid else None,
                    max_absolute_gradient=max(x[2] for x in values) if valid else None,
                    nonzero_gradient_ratio=sum(x[3] for x in values)/total if total else None)


class EmbeddingProfiler:
    def profile(self, model, seed: int, limit=512) -> dict:
        import torch
        rng = random.Random(seed)
        result = {}
        for name, module in model.named_modules():
            if not isinstance(module, torch.nn.Embedding):
                continue
            start = time.perf_counter()
            n, dim = module.weight.shape
            pad = module.padding_idx
            size = n - int(pad is not None)
            indices = rng.sample(range(size), min(limit, size))
            if pad is not None:
                indices = [i + int(i >= pad) for i in indices]
            if not indices:
                continue
            x = module.weight.detach()[indices].cpu().double()
            norms = x.norm(dim=1)
            pairs = len(x)//2
            cosine = torch.nn.functional.cosine_similarity(x[:pairs], x[pairs:2*pairs])
            result[name] = dict(matrix_shape=[n, dim], embedding_dimension=dim, seed=seed,
                sampling="local RNG, uniform without replacement, exclude PAD, disjoint pairs",
                sampled_embedding_count=len(x), pair_count=pairs, norm_mean=norms.mean().item(),
                norm_std=norms.std(unbiased=False).item(),
                norm_quantiles={str(p): norms.quantile(p).item() for p in (.1, .5, .9)},
                near_zero_vector_ratio=(norms < 1e-8).double().mean().item(),
                sampled_pairwise_cosine_similarity=cosine.mean().item() if pairs else None,
                seconds=time.perf_counter()-start)
        return result


class TrainingDiagnostics:
    def __init__(self, model, seed):
        self.model, self.seed = model, seed
        self.collector = GradientCollector(model)
        self.samples = []
        self.step = self.seconds = 0

    def backward_done(self):
        self.step += 1
        if (self.step-1) % self.collector.interval:
            return
        sync(self.model)
        start = time.perf_counter()
        self.samples.append(self.collector.sample(self.step))
        self.seconds += time.perf_counter()-start

    def epoch(self, loss, start, steps, lr):
        import torch
        device = next(self.model.parameters()).device
        return dict(training_loss=loss, validation_metric_if_scheduled=None,
                    learning_rate=lr, optimizer_steps=steps, training_time=time.perf_counter()-start,
                    peak_gpu_memory=torch.cuda.max_memory_allocated(device)/2**20 if device.type=="cuda" else None,
                    parameter_count=sum(p.numel() for p in self.model.parameters()),
                    nonfinite_loss_count=int(loss is None))

    def finish(self):
        rows = [json.loads(s) for s in Path("epochs.jsonl").read_text().splitlines()]
        embeddings = EmbeddingProfiler().profile(self.model, self.seed)
        Path("gradients.json").write_text(json.dumps(self.samples, allow_nan=False))
        def mean(seq):
            finite = [v for v in seq if v is not None]
            return stats.fmean(finite) if finite else None
        kinds = {k for row in self.samples for k in row["per_module_gradient_norm"]}
        grad = {k: mean(x[k] for x in self.samples) for k in self.samples[0]
                if k not in ("scale_state", "step", "per_module_gradient_norm")}
        grad["per_module_gradient_norm"] = {k: mean(x["per_module_gradient_norm"].get(k)
                                                   for x in self.samples) for k in sorted(kinds)}
        grad.update(samples=len(self.samples), interval=self.collector.interval, seconds=self.seconds)
        return dict(training_diagnostics=dict(epochs=rows, observations=dynamics(rows)),
                    gradient_statistics=grad, embedding_statistics=embeddings)


class P7Search:
    """Observe the same score batches as measure(). Never evaluate an extra candidate."""

    def __init__(self, groups):
        self.groups = groups
        self.head = set(groups["head"])

    def measure(self, entry, path, protocol, score):
        import numpy as np
        start = time.perf_counter()
        records = {}
        for line in path.read_text(encoding="ascii").splitlines():
            uid, targets, prefix = line.split("\t")
            uid = int(uid)
            seen = list(map(int, prefix.split()))
            if (not 0 <= uid < len(self.groups["prefixes"])
                    or prefix_hash(seen) != self.groups["prefixes"][uid]):
                raise ValueError("Search prefix mismatch")
            records[uid] = (set(map(int, targets.split())), seen)
        activity = {name: [] for name in self.groups["population"]}
        counts = {name: Counter() for name in ("head", "tail")}
        self.seconds = time.perf_counter()-start

        def observe(users, catalog):
            scores = score(users, catalog)
            tick = time.perf_counter()
            if scores.shape != (len(users), len(catalog)) or not np.isfinite(scores).all():
                raise ValueError("invalid scores")
            for uid, row in zip(users, scores, strict=True):
                targets, seen = records[uid]
                mask = np.ones(len(catalog), dtype=bool)
                mask[np.asarray(seen)-1] = False
                top = set(catalog[mask][np.argsort(-row[mask], kind="stable")[:10]])
                for name, subset in (("head", targets & self.head), ("tail", targets - self.head)):
                    if subset:
                        counts[name].update(users=1, targets=len(subset), hits=len(top & subset))
            self.seconds += time.perf_counter()-tick
            return scores

        means, results = entry.measure(path, protocol, observe)
        tick = time.perf_counter()
        for uid, metrics in results.items():
            key = "active" if len(records[uid][1]) > self.groups["activity_cut"] else "less_active"
            activity[key].append(metrics)
        total = sum(c["targets"] for c in counts.values())
        groups = {}
        for key, rows in activity.items():
            n, base = len(rows), self.groups["population"][key]
            groups[key] = dict(users=n, train_users=base, coverage=n/base if base else None,
                               metrics={k: stats.fmean(r[k] for r in rows) for k in means} if n >= 2 else None,
                               missing=None if n >= 2 else "empty" if not n else "fewer than two users")
        for key, c in counts.items():
            n = c["targets"]
            groups[key] = dict(users=c["users"], targets=n, share=n/total,
                               recall=c["hits"]/n if c["users"] >= 2 else None,
                               missing=None if c["users"] >= 2 else "empty" if not n else "fewer than two users")
        self.seconds += time.perf_counter()-tick
        self.result = dict(version=P7_VERSION, activity_cut=self.groups["activity_cut"],
                           head_items=len(self.head), groups=groups, seconds=self.seconds)
        return means, results

    def evaluate(self, entry, model, path, protocol):
        start = time.perf_counter()
        means, users = self.measure(entry, path, protocol, entry.model_scores(model))
        Path("ranking.json").write_text(json.dumps(dict(seconds=time.perf_counter()-start, users=users),
                                                   allow_nan=False), encoding="ascii")
        return means

    def finish(self):
        return dict(evaluation_diagnostics=self.result)


class EvaluationDiagnostics:
    def __init__(self, groups):
        self.head = set(groups["head"])
        self.cuts = {k: groups[k] for k in ("activity_cut", "length_cut")}
        self.groups = {k: [0, 0, 0.] for k in ("head", "tail", "active", "less_active", "short", "long")}
        self.scores = {k: [0, 0., 0., math.inf, -math.inf] for k in ("candidates", "positive", "negative", "margin")}
        self.seconds = 0.

    def batch(self, scores, rank, candidates, lengths):
        start = time.perf_counter()
        x = scores.detach().cpu().double()
        for items, length, r in zip(candidates, lengths, rank.cpu().tolist(), strict=True):
            keys = ("head" if items[0] in self.head else "tail",
                    "active" if length > self.cuts["activity_cut"] else "less_active",
                    "long" if length > self.cuts["length_cut"] else "short")
            for k in keys:
                self.groups[k][0] += 1
                self.groups[k][1] += int(r <= 10)
                self.groups[k][2] += 1/math.log2(r+1) if r <= 10 else 0.
        for name, y in zip(self.scores, (x, x[:, 0], x[:, 1:], x[:, 0]-x[:, 1:].mean(1))):
            acc = self.scores[name]
            acc[0] += y.numel()
            acc[1] += y.sum().item()
            acc[2] += y.square().sum().item()
            acc[3] = min(acc[3], y.min().item())
            acc[4] = max(acc[4], y.max().item())
        self.seconds += time.perf_counter()-start

    def finish(self):
        groups = {k: {"n": n, "NDCG@10": d/n if n else None, "Hit@10": h/n if n else None}
                  for k, (n, h, d) in self.groups.items()}
        scores = {k: dict(n=n, mean=s/n, std=math.sqrt(max(0, sq/n-(s/n)**2)), min=lo, max=hi)
                  for k, (n, s, sq, lo, hi) in self.scores.items()}
        return dict(evaluation_diagnostics=dict(groups=groups, thresholds=self.cuts,
                                                scores=scores, seconds=self.seconds))
