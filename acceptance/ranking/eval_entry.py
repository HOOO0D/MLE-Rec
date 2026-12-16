"""Independent one-user full ranking with a held-out positive at item zero."""
import math


def evaluate(weights, validation_path, protocol, seed):
    scores = weights["scores"]
    if len(scores) != 4 or protocol != {"split": "validation", "k": 2}:
        raise ValueError("ranking protocol mismatch")
    ranking = sorted(range(4), key=lambda i: (-scores[i], i))
    rank = ranking.index(0) + 1
    hit = float(rank <= protocol["k"])
    return {"NDCG@2": hit / math.log2(rank + 1), "Hit@2": hit}
