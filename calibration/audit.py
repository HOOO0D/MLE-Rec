"""Read-only Amazon census and P6.5 temporal coverage, without scoring any model."""
import argparse
import csv
import hashlib
import json
import statistics
from collections import Counter, defaultdict
from dataclasses import dataclass
from pathlib import Path

from mle_rec.experiment.recommendation.datasets.benchmark import VERSION
from mle_rec.experiment.recommendation.datasets.amazon import DEFAULT_CSV, NEGATIVES, digest

STAGES = ("search", "confirmation", "final_coverage_only")
EXCLUDE = 10_000  # Includes the historical P5 and P6.5 prefixes.


def events(path):
    with path.open(encoding="utf-8-sig", newline="") as f:
        reader = csv.reader(f)
        header = next(reader)
        u, i, t = map(header.index, ("user_id", "parent_asin", "timestamp"))
        for row in reader:
            if not row[u] or not row[i]:
                raise ValueError("missing user or item")
            yield row[u], row[i], int(row[t])


def distribution(counts):
    values = sorted(counts)
    return dict(mean=statistics.mean(values), histogram=dict(sorted(Counter(values).items())),
                **{f"p{p}": values[(len(values)-1)*p//100] for p in (0, 10, 25, 50, 75, 90, 95, 99, 100)})


def census(path):
    # Compact pair keys keep repeated clicks out of the density numerator.
    users, items, lengths, freq, pairs = {}, {}, Counter(), Counter(), set()
    for user, item, _ in events(path):
        uid = users.setdefault(user, len(users))
        iid = items.setdefault(item, len(items))
        pairs.add((uid << 32) | iid)
        lengths[uid] += 1
        freq[item] += 1
    if not users:
        raise ValueError("empty CSV")
    return list(users), freq, dict(users=len(users), items=len(items), events=lengths.total(),
        distinct_pairs=len(pairs), sparsity=1-len(pairs)/(len(users)*len(items)),
        raw_sequence_length=distribution(lengths.values()), item_frequency=distribution(freq.values()))


def sample(users, seed):
    # Partition membership is independent of the sampling seed. Never draw reserve users.
    def key(tag, user):
        return hashlib.sha256(f"p66/{tag}/{user}".encode()).digest()

    pool = [u for u in users[EXCLUDE:] if key("partition", u)[0] < 204]
    return sorted(pool, key=lambda u: (key(seed, u), u))


def load(path, seed, size, legacy=False, audit=False):
    sha = digest(path)
    if audit:
        users, freq, raw = census(path)
    else:
        users = list(dict.fromkeys(u for u, _, _ in events(path)))
        freq, raw = None, None
    dev = sample(users, seed)
    groups = {"dev": dev[:size]}
    if legacy:
        groups["legacy"] = users[:size]
    selected = {u: [] for group in groups.values() for u in group}
    for u, i, t in events(path):
        if u in selected:
            selected[u].append((t, i))
    if digest(path) != sha:
        raise ValueError("CSV changed while reading")
    histories = {}
    for user, values in selected.items():
        first = {}
        for t, item in sorted(values, key=lambda x: x[0]):
            first.setdefault(item, t)
        dates = list(first.values())
        if len(first) < 5:
            histories[user] = "short"
        elif any(dates[k] == dates[k-1] for k in (-3, -2, -1)):
            histories[user] = "tie"
        else:
            histories[user] = list(first)
    meta = dict(csv_sha256=sha, split_rule=VERSION, sampling_seed=seed, excluded_first=EXCLUDE,
                dev_pool=len(dev), outside_dev=len(users)-min(EXCLUDE, len(users))-len(dev))
    return groups, histories, meta, freq, raw


@dataclass
class Split:
    info: dict
    vocab: dict
    rows: list
    train: list

    def targets(self, stage):
        j = STAGES.index(stage)
        for uid, row in enumerate(self.rows):
            cut = len(row)-3+j
            target = self.vocab.get(row[cut])
            history = [self.vocab[i] for i in row[:cut] if i in self.vocab]
            status = "cold" if target is None else (
                "sparse" if len(self.vocab)-len(history)-1 < NEGATIVES else "valid")
            yield uid, row[cut], target, history, status


def split(users, histories):
    data = [histories[u] for u in users]
    rows = [r for r in data if isinstance(r, list)]
    vocab = {}
    train = [[vocab.setdefault(item, len(vocab)+1) for item in row[:-3]] for row in rows]
    info = dict(selected=len(users), short=data.count("short"), ties=data.count("tie"),
                eligible=len(rows), train_items=len(vocab), train_events=sum(map(len, train)),
                selection_sha256=hashlib.sha256(json.dumps(users).encode()).hexdigest())
    return Split(info, vocab, rows, train)


def coverage(part, freq, protocol):
    counts = defaultdict(Counter)
    train_counts = Counter(i for row in part.train for i in row)
    for stage in STAGES:
        for uid, item, target, history, status in part.targets(stage):
            length = len(part.train[uid])
            pop = freq[item]  # Descriptive only. Never used for selection, training or scoring.
            seen = train_counts[target]
            buckets = dict(all="all", prefix="2-4" if length < 5 else "5-14" if length < 15 else "15+",
                           raw_frequency="1-10" if pop <= 10 else "11-50" if pop <= 50 else "51+",
                           train_frequency="0" if not seen else "1" if seen == 1 else "2-4" if seen < 5 else "5+")
            for axis, bucket in buckets.items():
                counts[stage, axis, bucket][status] += 1
    for (stage, axis, bucket), c in counts.items():
        n = c.total()
        yield dict(protocol=protocol, **part.info, catalog_fraction=len(part.vocab)/len(freq),
                   stage=stage, axis=axis, bucket=bucket, targets=n, warm=n-c["cold"],
                   valid=c["valid"], cold=c["cold"], sparse=c["sparse"], cold_ratio=c["cold"]/n,
                   warm_ratio=1-c["cold"]/n, coverage=c["valid"]/n)


def save_csv(path, rows):
    with path.open("x", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=rows[0], lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def save_json(path, data):
    with path.open("x", encoding="utf-8", newline="\n") as f:
        json.dump(data, f, indent=2, allow_nan=False)
        f.write("\n")


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--csv", type=Path, default=DEFAULT_CSV)
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--sizes", type=int, nargs="+", default=[1500, 5000, 10000, 20000])
    p.add_argument("--sample-seed", type=int, default=66)
    p.add_argument("--legacy", action="store_true", help="also audit historical first-N splits")
    args = p.parse_args()
    if min(args.sizes) < 1:
        p.error("positive sizes required")
    args.out.mkdir(parents=True, exist_ok=False)
    groups, histories, meta, freq, raw = load(args.csv, args.sample_seed, max(args.sizes),
                                             args.legacy, audit=True)
    summary, rows = [], []
    for protocol, group in groups.items():
        for size in sorted(set(args.sizes)):
            record = dict(protocol=protocol, requested=size)
            if size > len(group):
                summary.append(dict(**record, status="NOT_RUN", available=len(group)))
                continue
            part = split(group[:size], histories)
            summary.append(dict(**record, **part.info, status="OK" if part.rows else "NO_ELIGIBLE_USERS"))
            rows.extend(coverage(part, freq, protocol))
    if rows:
        save_csv(args.out/"coverage.csv", rows)
    save_json(args.out/"audit.json", dict(**meta, raw=raw, samples=summary, tool_sha256=digest(Path(__file__))))
    print(args.out, meta)


if __name__ == "__main__":
    main()
