"""Preconditions for P7 diagnostic groups and training observations."""
from pathlib import Path

from mle_rec import sampling
from mle_rec.diagnostics import P7_VERSION
from mle_rec.schemas import require, fingerprint


def validate_task(task, mode):
    p, cfg = task.protocol, task.training_config
    root = Path(__file__).resolve().parents[3]
    require(mode == P7_VERSION and task.collect_diagnostics and task.adapter == "torch"
            and task.context_mode == "ENHANCED_CONTEXT" and task.mutation_mode in ("NUMERIC_ONLY", sampling.VERSION)
            and not task.mutation_policy and cfg.get("model") == "bpr-mf" and cfg.get("device") == "cpu"
            and Path(task.train_entrypoint).resolve() == root/"backbone/train.py"
            and Path(task.evaluation_entrypoint).resolve() == root/"benchmark_p7/evaluate.py"
            and cfg.get("train_file") == task.dataset_path and task.validation_path != task.confirmation_path
            and task.primary_metric == "NDCG@10" and task.secondary_metrics == ["Recall@10", "Hit@10"]
            and 1 <= len(task.random_seeds) <= 3
            and (p.get("ranking"), p.get("split"), p.get("tie_break"), p.get("k")) ==
                ("full-unseen-train-catalog", "validation", "item_id", 10)
            and p.get("validation_sha256") == fingerprint(Path(task.validation_path)),
            "invalid P7 diagnostic contract")
