import json
import sys
from pathlib import Path


def build_model(source, config):
    sys.path.insert(0, str(source))
    from bridge import Margin
    return Margin(config)


def evaluate(model, validation_path, protocol, seed):
    from bridge import pairs
    from evaluate import evaluate_full_ranking

    seen = pairs(validation_path.with_name("train_pairs.tsv"))
    valid = pairs(validation_path)
    k = protocol["k"]
    if set(seen).intersection(valid) or len(valid) != protocol["n_valid"]:
        raise ValueError("invalid train/validation split")
    result = evaluate_full_ranking(model.base, seen, valid, protocol["n_items"], k)
    Path("ranking.json").write_text(json.dumps(result, allow_nan=False))
    return {key.replace("@K", f"@{k}"): result[key] for key in ("NDCG@K", "Hit@K", "Recall@K")}
