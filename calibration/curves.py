"""Offline fixed-candidate calibration on fresh development users only."""
import argparse
import contextlib
import gc
import platform
import random
import sys
import tempfile
import time
from pathlib import Path

import numpy as np
import torch

from mle_rec.experiment.recommendation.adapter import BASE
from mle_rec.experiment.recommendation.training import train
from mle_rec.experiment.recommendation.evaluation import sampled as evaluate
from mle_rec.experiment.recommendation.datasets.amazon import DEFAULT_CSV, NEGATIVES, ROOT, SPLIT_SEED, digest, negatives
from .audit import STAGES, load, save_csv, save_json, split
from .reliability import analyze, random_reference

VALIDATION = STAGES[:2]


def materialize(part, folder):
    n = len(part.vocab)
    if not part.train or any(len(row) >= n for row in part.train):
        raise ValueError("insufficient training catalog")
    with (folder/"train.tsv").open("x", encoding="ascii", newline="") as f:
        for uid, prefix in enumerate(part.train):
            print(uid, *prefix, sep="\t", file=f)
    protocols = {}
    for j, stage in enumerate(VALIDATION):
        rng = random.Random(SPLIT_SEED+j)
        dest = folder/f"{stage}.tsv"
        count = 0
        with dest.open("x", encoding="ascii", newline="") as f:
            for uid, _, target, prefix, status in part.targets(stage):
                if status == "valid":
                    print(uid, target, *negatives(n, {*prefix, target}, rng), *prefix, sep="\t", file=f)
                    count += 1
        if not count:
            raise ValueError(f"no eligible {stage} users")
        protocols[stage] = dict(split="validation", ranking="fixed_unique_train_catalog",
            k=10, negatives=NEGATIVES, tie_break="item_id", sampling_seed=SPLIT_SEED+j,
            users=len(part.rows), items=n, validation_users=count, sha256=digest(dest))
    return protocols


class MostPop(torch.nn.Module):
    def __init__(self, part):
        super().__init__()
        counts = torch.bincount(torch.tensor([i for row in part.train for i in row]))
        # evaluate() obtains the device from the first parameter.
        self.counts = torch.nn.Parameter(counts, requires_grad=False)

    def score_candidates(self, users, histories, items):
        return self.counts[items]


class Ranking:
    def __init__(self):
        self.ranks, self.top = [], []

    def batch(self, scores, rank, candidates, lengths):
        order = np.lexsort((np.asarray(candidates), -scores.cpu().numpy()), axis=1)
        self.top.extend(map(set, order[:, :10].tolist()))
        self.ranks.extend(rank.tolist())

    def stability(self, previous):
        if previous is None:
            return dict(top10_overlap=None, target_rank_mae=None)
        return dict(top10_overlap=np.mean([len(a & b)/10 for a,b in zip(self.top, previous.top, strict=True)]),
                    target_rank_mae=np.abs(np.subtract(self.ranks, previous.ranks)).mean())


@torch.inference_mode()
def measure(folder, protocols, model, method, seed, epoch, previous, **cost):
    for j, (stage, protocol) in enumerate(protocols.items()):
        ranking = Ranking()
        start = time.perf_counter()
        generator = torch.Generator().manual_seed((seed or 0)+j*1_000_003+917)
        metrics = evaluate.evaluate(model, folder/f"{stage}.tsv", protocol, seed,
            predictions=lambda n: torch.rand((n, 101), generator=generator, dtype=torch.float64),
            observer=ranking, persist=False)
        metrics["Recall@10"] = metrics["Hit@10"]
        yield dict(method=method, seed=seed, epoch=epoch, stage=stage, users=len(ranking.ranks),
                   **metrics, **cost, eval_seconds=time.perf_counter()-start,
                   **ranking.stability(previous.get(stage)))
        previous[stage] = ranking


class Monitor:
    """Use the original trainer's observer seam without restarting Adam or the sampler."""
    def __init__(self, model, folder, protocols, method, seed, epochs):
        self.model, self.folder, self.protocols = model, folder, protocols
        self.method, self.seed, self.epochs = method, seed, epochs
        self.previous, self.results, self.trace = {}, [], []
        self.elapsed = 0
        self.gpu = next(model.parameters()).is_cuda
        self.parameters = sum(p.numel() for p in model.parameters())

    def backward_done(self):
        pass

    def epoch(self, loss, start, steps, lr):
        if loss is None:
            raise ValueError("nonfinite loss")
        if self.gpu:
            torch.cuda.synchronize()
        elapsed = time.perf_counter()-start
        self.elapsed += elapsed
        epoch = len(self.trace)+1
        self.trace.append(dict(method=self.method, seed=self.seed, epoch=epoch, steps=steps, lr=lr,
                               loss=loss, epoch_seconds=elapsed, train_seconds=self.elapsed))
        if epoch in self.epochs:
            self.model.eval()
            try:
                train.smoke_test(self.model, {})
                results = list(measure(self.folder, self.protocols, self.model, self.method,
                    self.seed, epoch, self.previous, loss=loss, train_seconds=self.elapsed,
                    parameters=self.parameters))
                for r in results:
                    r["peak_mib"] = torch.cuda.max_memory_allocated()/2**20 if self.gpu else None
                self.results.extend(results)
            finally:
                self.model.train()
        return {}


def fit(folder, protocols, method, seed, epochs, device):
    random.seed(seed)
    torch.manual_seed(seed)
    np.random.seed(seed)
    sequential = method != "bpr-mf"
    path = folder/"train.tsv"
    cfg = dict(model="sasrec" if sequential else "bpr-mf", modular=sequential,
               max_len=50, lr=.001 if sequential else .01, batch_size=128 if sequential else 1024,
               device=device, epochs=max(epochs), train_file=str(path),
               n_items=protocols["search"]["items"], n_users=protocols["search"]["users"])
    gc.collect()
    if device == "cuda":
        torch.cuda.reset_peak_memory_stats()
    model = train.build_model(ROOT, cfg)
    try:
        if method == "weak_position":
            # Exact P6.5 L1 embedding intervention, with identical RNG consumption.
            model.position_embedding.register_forward_hook(lambda layer, inputs, output: output * .5)
        monitor = Monitor(model, folder, protocols, method, seed, epochs)
        # train() creates an exclusive epochs.jsonl in its working directory.
        with tempfile.TemporaryDirectory(dir=folder) as work, contextlib.chdir(work):
            train.train(model, path, cfg, seed, observer=monitor)
        return monitor.results, monitor.trace
    finally:
        sys.path.pop(0)  # train.build_model prepends ROOT


def run(args):
    started = time.perf_counter()
    args.out.mkdir(parents=True, exist_ok=False)
    groups, histories, meta, _, _ = load(args.csv, args.sample_seed, args.users)
    if len(groups["dev"]) != args.users:
        raise ValueError("insufficient development users")
    part = split(groups["dev"], histories)
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp).resolve()
        protocols = materialize(part, folder)
        fixed = dict(loss=None, train_seconds=0., peak_mib=None, parameters=0)
        # The worker evaluator imports amazon.left_pad even for nonsequential models.
        sys.path.insert(0, str(ROOT))
        try:
            rows = list(measure(folder, protocols, MostPop(part).eval(), "mostpop", None, 0, {}, **fixed))
        finally:
            sys.path.pop(0)
        pop = {r["stage"]: r["NDCG@10"] for r in rows}
        trace = []
        for seed in args.seeds:
            rows.extend(measure(folder, protocols, None, "random", seed, 0, {}, **fixed))
            for method in ["bpr-mf", "sasrec"] + (["weak_position"] if args.paired else []):
                scores, epochs = fit(folder, protocols, method, seed, args.epochs, args.device)
                rows.extend(scores)
                trace.extend(epochs)
                print(method, seed, round(epochs[-1]["train_seconds"], 3), "train seconds", flush=True)
        references = {k: random_reference(p["validation_users"]) for k,p in protocols.items()}
        for row in rows:
            stage = row["stage"]
            for name, baseline in (("random", references[stage]["NDCG@10"]), ("mostpop", pop[stage])):
                row[f"delta_{name}"] = row["NDCG@10"]-baseline
                row[f"lift_{name}"] = row[f"delta_{name}"]/baseline if baseline else None
        save_csv(args.out/"measurements.csv", rows)
        save_csv(args.out/"training.csv", trace)
        save_json(args.out/"reliability.json", analyze(rows))
        files = [*BASE.rglob("*.py"), *Path(__file__).resolve().parent.glob("*.py")]
        save_json(args.out/"manifest.json", dict(**meta, **part.info, protocols=protocols,
            train_sha256=digest(folder/"train.tsv"), random_theory=references, epochs=args.epochs,
            seeds=args.seeds, paired=args.paired, device=args.device, python=platform.python_version(),
            torch=torch.__version__, numpy=np.__version__, cpu_threads=torch.get_num_threads(),
            gpu=torch.cuda.get_device_name() if args.device=="cuda" else None, cuda=torch.version.cuda,
            source={f"{p.parent.name}/{p.name}":digest(p) for p in sorted(files)},
            elapsed_seconds=time.perf_counter()-started))


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--csv", type=Path, default=DEFAULT_CSV)
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--users", type=int, required=True)
    p.add_argument("--sample-seed", type=int, default=66)
    p.add_argument("--epochs", type=int, nargs="+", required=True)
    p.add_argument("--seeds", type=int, nargs="+", required=True)
    p.add_argument("--device", choices=("cpu", "cuda"), default="cpu")
    p.add_argument("--paired", action="store_true", help="also fit the L1 weak_position modification")
    a = p.parse_args()
    if min(a.users, *a.epochs)<1 or sorted(set(a.epochs)) != a.epochs:
        p.error("positive user count and strictly increasing positive epochs required")
    if len(set(a.seeds)) != len(a.seeds) or not 0 <= min(a.seeds) <= max(a.seeds) < 2**32:
        p.error("distinct uint32 seeds required")
    if a.device == "cuda" and not torch.cuda.is_available():
        p.error("CUDA unavailable")
    run(a)


if __name__ == "__main__":
    main()
