"""Trusted fixed-candidate validation entry. No training or test data required."""
import json
import sys
from itertools import islice
from pathlib import Path

import torch


def build_model(source: Path, config: dict) -> torch.nn.Module:
    sys.path.insert(0, str(source))
    from amazon import build
    return build(config)


def ranks(scores: torch.Tensor, items: torch.Tensor) -> torch.Tensor:
    if scores.shape != items.shape or not torch.isfinite(scores).all().item():
        raise ValueError("invalid candidate scores")
    target = scores[:, :1]
    better = (scores > target) | ((scores == target) & (items < items[:, :1]))
    return better.sum(dim=1) + 1


def evaluate(model, validation_path: Path, protocol: dict, seed: int) -> dict:
    from amazon import left_pad
    if (model.training or protocol["split"] != "validation" or protocol["k"] != 10
            or protocol["negatives"] != 100 or protocol["tie_break"] != "item_id"
            or protocol["ranking"] != "fixed_unique_train_catalog"):
        raise ValueError("invalid validation protocol")
    device = next(model.parameters()).device
    seen_users = set()
    hits = ndcg = 0
    with validation_path.open(encoding="ascii") as f:
        while lines := list(islice(f, 256)):
            users, histories, candidates = [], [], []
            for line in lines:
                uid, *values = map(int, line.split())
                items, prefix = values[:101], values[101:]
                if (uid in seen_users or not 0 <= uid < protocol["users"] or len(prefix) < 2
                        or len(set(values)) != len(values) or min(values) < 1
                        or max(values) > protocol["items"]):
                    raise ValueError("invalid validation row")
                seen_users.add(uid)
                users.append(uid)
                histories.append(left_pad(prefix, getattr(model, "max_len", 1)))
                candidates.append(items)
            args = [torch.tensor(v, device=device) for v in (users, histories, candidates)]
            rank = ranks(model.score_candidates(*args), args[2])
            hit = rank <= 10
            hits += hit.sum().item()
            ndcg += (hit / torch.log2(rank.double() + 1)).sum().item()
    count = len(seen_users)
    if count != protocol["validation_users"] or not count:
        raise ValueError("invalid validation population")
    metrics = {"NDCG@10": ndcg / count, "Hit@10": hits / count}
    Path("ranking.json").write_text(json.dumps(dict(users=count, **metrics)), encoding="utf-8")
    return metrics
