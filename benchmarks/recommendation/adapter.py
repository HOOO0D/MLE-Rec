"""Trusted recommendation entrypoints. A task cannot supply a module or a plugin."""
from pathlib import Path

BASE = Path(__file__).resolve().parent
PROJECT = BASE.parents[1]
BACKBONES = BASE / "backbones"
TRAIN = BASE / "training/train.py"
EVALUATE = BASE / "evaluation/evaluate.py"
SAMPLED = BASE / "evaluation/sampled.py"
PREPARE = BASE / "datasets/prepare.py"


def matches(task, *, sampled=False):
    return (Path(task.source_dir) == BACKBONES and Path(task.train_entrypoint) == TRAIN
            and Path(task.evaluation_entrypoint) == (SAMPLED if sampled else EVALUATE))


def bind(request, task, workspace, job, record, checkpoint):
    from mle_rec.schemas import require
    from .training.jobs import bind as training
    from .evaluation.jobs import bind as evaluation

    require(bool(checkpoint) == (job["stage"] in ("evaluate", "confirm")),
            "evaluation requires a checkpoint and training must not receive one")
    training(request, task, workspace, job, record)
    if checkpoint:
        evaluation(request, task, job["stage"])
