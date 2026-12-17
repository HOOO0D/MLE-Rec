"""Descriptive seed diagnostics. No changes to the promotion policy."""
from collections import defaultdict
from itertools import combinations
from math import log2, sqrt
from statistics import fmean, stdev, variance


def random_reference(n):
    gains = [1/log2(i+1) if i <= 10 else 0 for i in range(1, 102)]
    mu = fmean(gains)
    return {"NDCG@10": mu, "Hit@10": 10/101, "Recall@10": 10/101,
            "random_mean_sd": sqrt((fmean(x*x for x in gains)-mu*mu)/n)}


def describe(xs):
    return dict(n=len(xs), mean=fmean(xs), sd=stdev(xs) if len(xs)>1 else None,
                variance=variance(xs) if len(xs)>1 else None, minimum=min(xs), maximum=max(xs))


def passes(search, confirmation, threshold):
    # The extra-seed mean for a pair is exactly the second delta.
    return (all(x > 0 and x >= threshold for x in search)
            and fmean(search) >= threshold and min(confirmation) > 0
            and fmean(confirmation) >= threshold)


def analyze(rows):
    by_run = defaultdict(dict)
    for r in rows:
        key = (r["method"], r["epoch"], r["stage"])
        if r["seed"] in by_run[key]:
            raise ValueError("duplicate seed")
        by_run[key][r["seed"]] = r["NDCG@10"]
    summary, paired = [], []
    for (method, epoch, stage), scores in by_run.items():
        pop = by_run["mostpop", 0, stage][None]
        mu = random_reference(1)["NDCG@10"]
        summary.append(dict(method=method, epoch=epoch, stage=stage, **describe(scores.values()),
                            wins_random=sum(x > mu for x in scores.values()),
                            wins_mostpop=sum(x > pop for x in scores.values())))
        if method != "weak_position" or stage != "search":
            continue
        deltas = {}
        for s in ("search", "confirmation"):
            base, variant = (by_run[m, epoch, s] for m in ("sasrec", method))
            if not scores.keys() == base.keys() == variant.keys():
                raise ValueError("incomplete paired seeds")
            deltas[s] = {k: variant[k]-base[k] for k in scores}
        pairs = list(combinations(scores, 2))
        search, confirm = deltas.values()
        sensitivity = []
        for threshold in (0, .0005, .001, .002, .005):
            both = [(a,b) for a,b in pairs if min(search[a], search[b]) > 0
                    and min(search[a], search[b]) >= threshold]
            accepted = [[a,b] for a,b in pairs if passes([search[a], search[b]],
                                                        [confirm[a], confirm[b]], threshold)]
            sensitivity.append(dict(threshold=threshold,
                first_seed_passes=sum(x > 0 and x >= threshold for x in search.values()),
                both_search=len(both), all_gates=len(accepted), passing_pairs=accepted))
        paired.append(dict(epoch=epoch, deltas=deltas, pairs=len(pairs),
            search=describe(search.values()), confirmation=describe(confirm.values()),
            positive_search=sum(x>0 for x in search.values()),
            positive_both=sum(search[k]>0 and confirm[k]>0 for k in scores),
            sensitivity=sensitivity))
    return dict(summary=summary, paired=paired)
