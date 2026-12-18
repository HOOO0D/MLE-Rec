"""Build train-only IDs and hold out three complete rating timestamps per user."""
import argparse
import json
from collections import Counter, defaultdict
from pathlib import Path
from statistics import median
import sys

import yaml

from backbone.prepare import MODELS, ROOT, digest

sys.path.insert(0, str(ROOT.parent / "src"))
from mle_rec.schemas import TaskSpec, require

CONFIG = ROOT.parent / "configs/benchmarks/p7.json"


def partition(lines):
    users = defaultdict(dict)
    for line in lines:
        uid, item, rating, timestamp = map(int, line.split())
        require(uid > 0 and item > 0 and 1 <= rating <= 5 and timestamp > 0, "invalid rating")
        require(item not in users[uid], "duplicate user/item")
        users[uid][item] = timestamp
    rows = []
    for uid in sorted(users):
        groups = defaultdict(list)
        for item, timestamp in users[uid].items():
            groups[timestamp].append(item)
        baskets = [sorted(groups[t]) for t in sorted(groups)]
        prefix = [i for group in baskets[:-3] for i in group]
        if len(prefix) >= 2:
            rows.append([prefix, *baskets[-3:]])
    items = sorted({i for row in rows for i in row[0]})
    vocab = {i: j for j, i in enumerate(items, 1)}
    mapped = [[[vocab[i] for i in group if i in vocab] for group in row] for row in rows]
    return mapped, dict(raw_users=len(users), raw_events=sum(map(len, users.values())),
                        raw_items=len(set().union(*users.values())), users=len(rows), items=len(items))


def materialize(rows, public, vault, stats, k):
    counts = Counter(i for row in rows for i in row[0])
    sizes = [len(row[0]) for row in rows]
    n = stats["items"]
    total = sum(sizes)
    require(total and max(sizes) < n, "no train negatives")
    head = {i for i, _ in sorted(counts.items(), key=lambda p: (-p[1], p[0]))[:(n+4)//5]}
    stats.update(train_events=total, train_sparsity=1-total/(len(rows)*n),
                 length_min=min(sizes), length_median=median(sizes), length_max=max(sizes),
                 length_mean=total/len(sizes), head_train_share=sum(counts[i] for i in head)/total)
    with (public/"train.tsv").open("x", encoding="ascii", newline="") as stream:
        for uid, row in enumerate(rows):
            print(uid, *row[0], sep="\t", file=stream)
    splits = {}
    for j, path in enumerate((public/"search.tsv", public/"confirm.tsv", vault/"labels.tsv"), 1):
        eligible = targets = popular = 0
        with path.open("x", encoding="ascii", newline="") as stream:
            for uid, row in enumerate(rows):
                history = [i for group in row[:j] for i in group]
                positives = row[j]
                if not positives:
                    continue
                require(n-len(history) >= k, "insufficient unseen catalog")
                print(uid, " ".join(map(str, positives)), " ".join(map(str, history)), sep="\t", file=stream)
                eligible += 1
                targets += len(positives)
                popular += len(head.intersection(positives))
        require(eligible, "empty evaluation split")
        info = dict(sha256=digest(path), users=eligible, warm_targets=targets,
                    head_share=popular/targets, coverage=eligible/len(rows))
        if j == 3:
            # Only the commitment leaves the vault. No final population or scores in the public task.
            (vault/"commitment.json").write_text(json.dumps({"labels_sha256": info["sha256"]}))
        else:
            splits[path.stem] = info
    return splits


def prepare(raw, public, vault):
    cfg = json.loads(CONFIG.read_text(encoding="utf-8"))
    public, vault = public.resolve(), vault.resolve()
    require(not public.is_relative_to(vault) and not vault.is_relative_to(public), "separate vault required")
    require(not public.exists() and not vault.exists(), "new directories required")
    require(digest(raw) == cfg["ratings_sha256"], "unexpected MovieLens release")
    rows, stats = partition(raw.read_text(encoding="ascii").splitlines())
    require(digest(raw) == cfg["ratings_sha256"], "ratings changed during preparation")
    public.mkdir(parents=True)
    vault.mkdir(parents=True, mode=0o700)
    splits = materialize(rows, public, vault, stats, cfg["k"])
    train = public/"train.tsv"
    protocol = dict(split="validation", split_rule=cfg["split_rule"], ranking=cfg["ranking"],
                    k=cfg["k"], tie_break="item_id", users=stats["users"], items=stats["items"],
                    train_sha256=digest(train), validation_sha256=splits["search"]["sha256"],
                    confirmation_sha256=splits["confirm"]["sha256"], validation_users=splits["search"]["users"],
                    confirmation_users=splits["confirm"]["users"], config_sha256=digest(CONFIG),
                    prepare_sha256=digest(Path(__file__)))
    name, file, bindings = MODELS[cfg["training"]["model"]]
    cost = cfg["cost"]
    task = dict(campaign_id="ml100k", task_name=cfg["id"], task_type="next_rating_basket",
                backbone_name=name, dataset_name="MovieLens-100K", adapter="torch", provider="openai_compatible",
                dataset_path="train.tsv", validation_path="search.tsv", confirmation_path="confirm.tsv",
                source_dir=str(ROOT), train_entrypoint=str(ROOT/"train.py"),
                evaluation_entrypoint=str(Path(__file__).with_name("evaluate.py").resolve()),
                primary_metric="NDCG@10", secondary_metrics=["Recall@10", "Hit@10"], metric_direction="maximize",
                random_seeds=cfg["seeds"], min_delta=cfg["min_delta"], min_seed_wins=cfg["min_seed_wins"],
                max_iterations=cost["max_iterations"], experiment_timeout=cost["experiment_timeout"],
                gpu_budget={k: cost[k] for k in ("experiment_seconds", "campaign_seconds")},
                llm_call_budget=30, max_repairs=1, minimum_job_seconds=3, max_parameters=50000000,
                allowed_modifications={file:list(bindings)}, protected_files=["amazon.py"],
                module_bindings={file+":"+key:value for key,value in bindings.items()},
                verification_loss="bce_logits", context_mode="ENHANCED_CONTEXT", collect_diagnostics=False,
                training_config=dict(cfg["training"], n_users=stats["users"], n_items=stats["items"],
                                     train_file=str(train)), protocol=protocol)
    path = public/"task.yaml"
    path.write_text(yaml.safe_dump(task, sort_keys=False), encoding="utf-8")
    TaskSpec.load(path).inputs()
    (public/"profile.json").write_text(json.dumps(dict(stats=stats, splits=splits), indent=2))
    return path


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("raw", "public", "vault"):
        parser.add_argument("--"+key, type=Path, required=True)
    print(prepare(**vars(parser.parse_args())))
