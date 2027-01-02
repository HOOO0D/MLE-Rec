"""Trusted full-catalog evaluator loaded in isolation by PyTorchAdapter."""
import json
import math
from pathlib import Path
import sys
import time

import numpy as np
import torch


def build_model(source, config):
    sys.path.insert(0, str(source))
    from amazon import build
    return build(config)


def metrics(top, targets, k):
    gains = [1 / math.log2(i+2) for i in range(k)]
    found = [i for i, item in enumerate(top) if item in targets]
    return {"NDCG@10": sum(gains[i] for i in found) / sum(gains[:len(targets)]),
            "Recall@10": len(found)/len(targets), "Hit@10": float(bool(found))}


def measure(path, protocol, score):
    n, k = protocol["items"], protocol["k"]
    if (protocol["split"], protocol["ranking"], protocol["tie_break"], k) != (
            "validation", "full-unseen-train-catalog", "item_id", 10):
        raise ValueError("unexpected protocol")
    records = {}
    for line in path.read_text(encoding="ascii").splitlines():
        uid, positives, prefix = line.split("\t")
        uid = int(uid)
        targets, seen = (list(map(int, field.split())) for field in (positives, prefix))
        items = targets + seen
        if (uid in records or not 0 <= uid < protocol["users"] or not targets or len(seen) < 2
                or len(set(items)) != len(items) or min(items) < 1 or max(items) > n or n-len(seen) < k):
            raise ValueError("invalid targets or prefix")
        records[uid] = (set(targets), seen)
    if not records or len(records) != protocol["validation_users"]:
        raise ValueError("invalid population")
    catalog = np.arange(1, n+1)
    results = {}
    users = list(records)
    for offset in range(0, len(users), 64):
        batch = users[offset:offset+64]
        scores = np.asarray(score(batch, catalog))
        if scores.shape != (len(batch), n) or not np.isfinite(scores).all():
            raise ValueError("invalid scores")
        for uid, row in zip(batch, scores, strict=True):
            targets, seen = records[uid]
            mask = np.ones(n, dtype=bool)
            mask[np.array(seen)-1] = False
            # Ascending catalog + stable descending score implements the specified tie rule.
            top = catalog[mask][np.argsort(-row[mask], kind="stable")[:k]]
            results[uid] = metrics(top, targets, k)
    means = {key: math.fsum(row[key] for row in results.values())/len(results)
             for key in next(iter(results.values()))}
    return means, results


def model_scores(model):
    if model.training:
        raise ValueError("evaluation requires eval mode")

    def score(users, catalog):
        ids = torch.tensor(users)
        items = torch.as_tensor(catalog).expand(len(users), -1)
        return model.score_candidates(ids, None, items).cpu().numpy()

    return score


def evaluate(model, validation_path, protocol, seed):
    start = time.perf_counter()
    means, users = measure(validation_path, protocol, model_scores(model))
    Path("ranking.json").write_text(json.dumps(dict(seconds=time.perf_counter()-start, users=users),
                                              allow_nan=False), encoding="ascii")
    return means
