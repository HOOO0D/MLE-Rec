"""Cross-check P6.6 against the public P6.5 split and quantify popularity ties."""
import argparse
from collections import Counter
import csv
import json
import math
from pathlib import Path
from statistics import mean
import sys
import tempfile

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from mle_rec.experiment.recommendation.datasets.amazon import DEFAULT_CSV, digest
from calibration.audit import load, save_json, split
from calibration.curves import materialize


def ties(path, counts):
    peers, gains, hits = [], [], []
    with path.open(encoding="ascii") as f:
        for line in f:
            _, target, *values = map(int, line.split())
            candidates = values[:100]
            peers.append(sum(counts[i] == counts[target] for i in candidates))
            rank = 1+sum((counts[i], -i) > (counts[target], -target) for i in candidates)
            gains.append(1/math.log2(1+rank) if rank<=10 else 0)
            hits.append(rank<=10)
    return dict(users=len(peers), targets_tied=sum(p>0 for p in peers), mean_tied_negatives=mean(peers),
                ndcg=mean(gains), hit=mean(hits))


def check(src, smoke, legacy):
    meta = json.loads((smoke/"manifest.json").read_text())
    with (smoke/"measurements.csv").open(encoding="utf-8") as f:
        scores = {r["stage"]:r for r in csv.DictReader(f) if r["method"]=="mostpop"}
    public = yaml.safe_load(legacy.read_text(encoding="utf-8"))["protocol"]
    groups, histories, data, _, _ = load(src, meta["sampling_seed"], max(meta["selected"],1500), True)
    if data["csv_sha256"] != public["csv_sha256"] or data["csv_sha256"] != meta["csv_sha256"]:
        raise ValueError("CSV mismatch")
    if set(groups["legacy"][:1500]) & set(groups["dev"]):
        raise ValueError("overlapping cohorts")
    results = {}
    for name, size in (("legacy",1500), ("dev",meta["selected"])):
        part = split(groups[name][:size], histories)
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            protocols = materialize(part, folder)
            hashes = dict(train=digest(folder/"train.tsv"), search=protocols["search"]["sha256"],
                          confirmation=protocols["confirmation"]["sha256"])
            expected = (dict(train=public["train_sha256"], search=public["validation_sha256"],
                             confirmation=public["confirmation_sha256"]) if name=="legacy"
                        else dict(train=meta["train_sha256"], **{s:p["sha256"] for s,p in meta["protocols"].items()}))
            if hashes != expected:
                raise ValueError("split mismatch")
            results[name] = dict(matched=hashes)
            if name=="dev":
                counts = Counter(i for row in part.train for i in row)
                results[name]["singleton_items"] = sum(n==1 for n in counts.values())
                for stage in protocols:
                    stats = ties(folder/f"{stage}.tsv", counts)
                    for key, metric in (("ndcg","NDCG@10"), ("hit","Hit@10")):
                        if not math.isclose(stats[key], float(scores[stage][metric]), abs_tol=1e-12):
                            raise ValueError("MostPop mismatch")
                    results[name][stage] = stats
    return results


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--csv", type=Path, default=DEFAULT_CSV)
    p.add_argument("--public", type=Path, required=True)
    p.add_argument("--smoke", type=Path, required=True)
    p.add_argument("--out", type=Path, required=True)
    args = p.parse_args()
    save_json(args.out, check(args.csv, args.smoke, args.public))
