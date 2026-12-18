"""Verify a new P7 task before use. Optionally audit existing development checkpoints."""
import argparse
import json
import math
from pathlib import Path

import torch

from .calibrate import check_task, read
from .prepare import ROOT, digest, require
from mle_rec.harness import environment
from mle_rec.skills import digest as object_digest


def verify(path, manifest, commitment):
    task, cfg = check_task(path)
    frozen = read(manifest)
    p = frozen["primary"]
    require(frozen["status"] == "PASS" and p["config"] == cfg and task.protocol == p["protocol"]
            and task.allowed_modifications == p["allowed_modifications"]
            and [task.primary_metric, *task.secondary_metrics] == p["metrics"]
            and task.metric_direction == "maximize" and task.source_dir == str(ROOT)
            and Path(task.train_entrypoint) == ROOT/"train.py"
            and Path(task.evaluation_entrypoint) == Path(__file__).resolve().with_name("evaluate.py")
            and task.verification_loss == "bce_logits" and task.protected_files == ["amazon.py"]
            and task.module_bindings == {"bpr_mf.py:DIM":"user_embedding.embedding_dim",
                                         "bpr_mf.py:INIT_STD":"init_std"}, "unexpected task")
    require(commitment.name == "commitment.json" and read(commitment) == p["final"]["commitment"],
            "different held-out commitment")
    require(digest(manifest.with_name("baseline_results.csv")) == frozen["results_sha256"],
            "baseline table changed")
    require(all(digest(ROOT.parent/name)==sha for name,sha in p["source_sha256"].items())
            and object_digest(environment()["harness"])==p["harness_digest"], "source changed")
    return task


def reference(weights, path):
    """Count better unseen items per positive, without calling measure(), model code or argsort."""
    totals = []
    embeddings = weights["item_embedding.weight"][1:]
    ids = torch.arange(1, len(embeddings)+1)
    for line in path.read_text(encoding="ascii").splitlines():
        user, targets, history = line.split("\t")
        values = (embeddings * weights["user_embedding.weight"][int(user)]).sum(-1)
        values[[int(i)-1 for i in history.split()]] = -torch.inf
        ranks = []
        for i in map(int, targets.split()):
            score = values[i-1]
            better = (values > score) | ((values == score) & (ids < i))
            ranks.append(1 + int(better.sum()))
        hits = sum(r <= 10 for r in ranks)
        dcg = sum(1/math.log2(1+r) for r in ranks if r <= 10)
        ideal = sum(1/math.log2(2+j) for j in range(min(10, len(ranks))))
        totals.append((dcg/ideal, hits/len(ranks), float(hits>0)))
    return [math.fsum(x)/len(totals) for x in zip(*totals)]


def audit(task, root):
    torch.set_num_threads(1)
    errors = []
    for arm in ("short", "ml100k"):
        folder = root/"arms"/arm/arm
        row = read(folder/(arm+"-0000")/"record.json")
        require([t["seed"] for t in row["trials"]] == task.random_seeds, "wrong trials")
        for trial, confirm in zip(row["trials"], row["confirmation"], strict=True):
            path = Path(trial["checkpoint"])
            require(digest(path) == trial["checkpoint_hash"] and trial["seed"] == confirm["seed"],
                    "checkpoint or seed mismatch")
            weights = torch.load(path, weights_only=True, map_location="cpu")
            for split, obs in ((task.validation_path, trial), (task.confirmation_path, confirm)):
                actual = reference(weights, Path(split))
                expected = [obs["metrics"][m] for m in (task.primary_metric, *task.secondary_metrics)]
                errors.extend(abs(a-b) for a,b in zip(actual, expected, strict=True))
    require(max(errors) < 1e-12, "reference scoring mismatch")
    return dict(values=len(errors), max_abs_error=max(errors))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("task", type=Path)
    parser.add_argument("commitment", type=Path)
    parser.add_argument("--manifest", type=Path, default=ROOT.parent/"docs/p7/benchmark_manifest.json")
    parser.add_argument("--runs", type=Path)
    args = parser.parse_args()
    spec = verify(args.task, args.manifest, args.commitment)
    print(json.dumps(dict(verified=spec.task_name, audit=audit(spec, args.runs) if args.runs else None)))
