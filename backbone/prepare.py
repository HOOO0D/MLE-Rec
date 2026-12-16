"""Create one immutable Amazon split and a single-backbone TaskSpec."""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import random
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent
DEFAULT_CSV = ROOT.parents[1] / "rec-learning/SASRec/data/Sports_and_Outdoors.csv"
MODELS = {
    "sasrec": ("SASRec", "sasrec.py", {
        "DIM": "item_embedding.embedding_dim", "HEADS": "blocks.0.attention.num_heads",
        "BLOCKS": "depth", "DROPOUT": "dropout.p"}),
    "bpr-mf": ("BPR-MF", "bpr_mf.py", {
        "DIM": "user_embedding.embedding_dim", "INIT_STD": "init_std"}),
}
NEGATIVES = 100
SPLIT_SEED = 1729


def digest(path: Path) -> str:
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def histories(path: Path, limit: int) -> list[list[str]]:
    # Adapted from rec-learning/SASRec/sampler.py. Scan even non-contiguous users.
    events = {}
    with path.open(encoding="utf-8-sig", newline="") as f:
        reader = csv.reader(f)
        header = next(reader)
        u, i, t = map(header.index, ("user_id", "parent_asin", "timestamp"))
        for row in reader:
            user = row[u]
            if limit and len(events) >= limit and user not in events:
                continue
            if not user or not row[i]:
                raise ValueError("empty Amazon ID")
            events.setdefault(user, []).append((int(row[t]), row[i]))
    result = []
    for values in events.values():
        values.sort(key=lambda pair: pair[0])
        items = list(dict.fromkeys(item for _, item in values))
        if len(items) >= 4:
            # Discard the last event before constructing vocabulary or candidates.
            result.append(items[:-1])
    return result


def negatives(n: int, excluded: set[int], rng: random.Random) -> list[int]:
    if n - len(excluded) < NEGATIVES:
        raise ValueError("insufficient distinct negatives")
    if n - len(excluded) < max(2 * NEGATIVES, n // 2):
        return rng.sample([i for i in range(1, n + 1) if i not in excluded], NEGATIVES)
    chosen = []
    used = excluded.copy()
    while len(chosen) < NEGATIVES:
        item = rng.randint(1, n)
        if item not in used:
            chosen.append(item)
            used.add(item)
    return chosen


def split(path: Path, out: Path, limit: int) -> dict:
    if limit < 0:
        raise ValueError("users must be nonnegative")
    sha = digest(path)
    rows = histories(path, limit)
    vocab = {}
    for row in rows:
        for item in row[:-1]:
            vocab.setdefault(item, len(vocab) + 1)
    n = len(vocab)
    if n < NEGATIVES + 3 or any(len(row) - 1 == n for row in rows):
        raise ValueError("insufficient training catalog, increase --users")
    rng = random.Random(SPLIT_SEED)
    valid = cold = sparse = count = 0
    with (out / "train.tsv").open("x", encoding="ascii", newline="") as train, \
            (out / "validation.tsv").open("x", encoding="ascii", newline="") as val:
        for uid, row in enumerate(rows):
            prefix = [vocab[item] for item in row[:-1]]
            count += len(prefix)
            print(uid, *prefix, sep="\t", file=train)
            target = vocab.get(row[-1])
            if target is None:
                cold += 1
                continue
            seen = {*prefix, target}
            if n - len(seen) < NEGATIVES:
                sparse += 1
                continue
            candidates = negatives(n, seen, rng)
            # Separate evaluator gets a self-contained prefix and fixed candidate list.
            print(uid, target, *candidates, *prefix, sep="\t", file=val)
            valid += 1
    if not valid:
        raise ValueError("no warm validation users, increase --users")
    if digest(path) != sha:
        raise ValueError("CSV changed during preparation")
    return dict(csv_sha256=sha, prepare_sha256=digest(Path(__file__)), user_limit=limit,
                users=len(rows), items=n, train_events=count, validation_users=valid,
                cold_targets=cold, insufficient_negatives=sparse,
                train_sha256=digest(out / "train.tsv"), validation_sha256=digest(out / "validation.tsv"))


def prepare(path: Path, out: Path, model: str, *, users: int = 10000, epochs: int = 3,
            device: str = "cpu", campaign_id: str | None = None,
            context_mode: str = "BASIC_CONTEXT", diagnostics: bool = False, level: str = "L0") -> Path:
    label, filename, bindings = MODELS[model]
    if level != "L0" and (model != "sasrec" or level not in ("L1", "L2") or
                          (level == "L2" and device != "cpu")):
        raise ValueError("controlled mode requires SASRec and L2 requires CPU")
    if epochs < 1 or device not in ("cpu", "cuda"):
        raise ValueError("invalid training options")
    out = out.resolve()
    out.mkdir(parents=True, exist_ok=False)
    stats = split(path, out, users)
    (out / "manifest.json").write_text(json.dumps(stats, indent=2), encoding="utf-8")
    task = dict(
        campaign_id=campaign_id or f"amazon-{model}", task_name="Amazon next item",
        task_type="next_item", backbone_name=label,
        dataset_name=f"Amazon-{path.stem}-{stats['train_sha256'][:12]}",
        dataset_path="train.tsv", validation_path="validation.tsv",
        source_dir=str(ROOT), train_entrypoint=str(ROOT / "train.py"),
        evaluation_entrypoint=str(ROOT / "evaluate.py"),
        adapter="torch", provider="openai_compatible",
        context_mode=context_mode, collect_diagnostics=diagnostics or context_mode == "ENHANCED_CONTEXT",
        primary_metric="NDCG@10", secondary_metrics=["Hit@10"], metric_direction="maximize",
        random_seeds=[42, 43], min_seed_wins=2, min_delta=0.001,
        gpu_budget=dict(experiment_seconds=3600, campaign_seconds=14400),
        max_iterations=5, experiment_timeout=1200, minimum_job_seconds=3,
        peak_gpu_limit_mb=6144, max_parameters=50000000, llm_call_budget=12, max_repairs=1,
        allowed_modifications={filename: list(bindings)}, protected_files=["amazon.py"],
        module_bindings={f"{filename}:{k}": v for k, v in bindings.items()},
        verification_loss="bce_logits",
        training_config=dict(model=model, n_users=stats["users"], n_items=stats["items"],
                             train_file=str(out / "train.tsv"), max_len=50, device=device,
                             batch_size=128 if model == "sasrec" else 1024, epochs=epochs,
                             lr=0.001 if model == "sasrec" else 0.01),
        protocol=dict(split="validation", ranking="fixed_unique_train_catalog", k=10,
                      negatives=NEGATIVES, sampling_seed=SPLIT_SEED, tie_break="item_id",
                      split_rule="chronological_first_occurrence_penultimate", **stats))
    if level != "L0":
        task.update(mutation_mode="CONTROLLED_CODE_EVOLUTION", mutation_policy=dict(level=level),
                    max_repairs=2, context_mode="ENHANCED_CONTEXT", collect_diagnostics=True)
        task["training_config"]["modular"] = True
        task["protected_files"].append("modular.py")
    spec = out / "task.yaml"
    spec.write_text(yaml.safe_dump(task, sort_keys=False), encoding="utf-8")
    return spec


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--csv", type=Path, default=DEFAULT_CSV)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--model", required=True, choices=MODELS)
    parser.add_argument("--users", type=int, default=10000, help="first N users, 0 for all")
    parser.add_argument("--epochs", type=int, default=3)
    parser.add_argument("--device", choices=["cpu", "cuda"], default="cpu")
    parser.add_argument("--campaign-id")
    parser.add_argument("--level", choices=["L0", "L1", "L2"], default="L0")
    parser.add_argument("--context-mode", choices=["BASIC_CONTEXT", "ENHANCED_CONTEXT"],
                        default="BASIC_CONTEXT")
    parser.add_argument("--diagnostics", action="store_true")
    args = parser.parse_args()
    print(prepare(args.csv, args.output, args.model, users=args.users, epochs=args.epochs,
                  device=args.device, campaign_id=args.campaign_id,
                  context_mode=args.context_mode, diagnostics=args.diagnostics, level=args.level))
