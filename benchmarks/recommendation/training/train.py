"""Trusted PyTorch training entry. Only training prefixes are read here."""
import json
import random
import sys
import time
from itertools import islice
from pathlib import Path

import torch
from torch.nn import functional as F


def build_model(source: Path, config: dict) -> torch.nn.Module:
    sys.path.insert(0, str(source))
    from amazon import build
    return build(config)


def histories(path: Path, config: dict, limit: int | None = None) -> list[list[int]]:
    if path != Path(config["train_file"]):
        raise ValueError("inconsistent training path")
    rows = []
    n = config["n_items"]
    with path.open(encoding="ascii") as f:
        for line in islice(f, limit):
            user, *items = map(int, line.split())
            if (user != len(rows) or not 2 <= len(items) < n or len(set(items)) != len(items)
                    or min(items) < 1 or max(items) > n):
                raise ValueError("invalid training prefix")
            rows.append(items)
    if not rows or (limit is None and len(rows) != config["n_users"]):
        raise ValueError("invalid user count")
    return rows


def negative(n: int, seen: set[int], rng: random.Random) -> int:
    for _ in range(32):
        item = rng.randint(1, n)
        if item not in seen:
            return item
    return rng.choice([i for i in range(1, n + 1) if i not in seen])


def examples(rows: list[list[int]], config: dict) -> list[tuple[int, int]]:
    if config["model"] == "sasrec":
        return [(u, 0) for u in range(len(rows))]
    return [(u, i) for u, row in enumerate(rows) for i in row]


def batch_for(rows, examples, config: dict, rng: random.Random, *, probe=False) -> dict:
    from amazon import left_pad
    inputs, positives, negatives, forbidden = [], [], [], []
    sequential = config["model"] == "sasrec"
    length, n = config["max_len"], config["n_items"]
    positions = 0
    for u, i in examples:
        row = rows[u]
        seen = set(row)
        if sequential:
            items = row[1:][-length:]
            inputs.append(left_pad(row[:-1], length))
            positives.append(left_pad(items, length))
            negatives.append(left_pad([negative(n, seen, rng) for _ in items], length))
            positions += len(items)
        else:
            inputs.append(u)
            positives.append(i)
            negatives.append(negative(n, seen, rng))
        if probe:
            forbidden.append(torch.tensor(row))
    device = config["device"]
    args = [torch.tensor(values, device=device) for values in (inputs, positives, negatives)]
    b = len(examples)
    if sequential:
        target = torch.tensor([1., 0.], device=device).expand(positions, 2)
    else:
        target = torch.ones(b, device=device)
    batch = dict(args=args, target=target)
    if probe:
        bad = torch.nn.utils.rnn.pad_sequence(forbidden, batch_first=True, padding_value=-1)
        batch.update(input_shapes=([[b, length]] if sequential else [[b]]) * 3,
                     output_shape=[positions, 2] if sequential else [b],
                     negatives=args[2].reshape(b, -1), forbidden_ids=bad.to(device))
    return batch


def verification_batch(config: dict, seed: int) -> dict:
    rows = histories(Path(config["train_file"]), config, limit=8)
    return batch_for(rows, examples(rows, config)[:8], config, random.Random(seed), probe=True)


def compute_loss(prediction, batch, config):
    if config["model"] == "bpr-mf":
        # -log sigmoid(positive - negative), equivalent to BCE(margin, 1).
        return F.softplus(-prediction).mean()
    return F.binary_cross_entropy_with_logits(prediction, batch["target"])


def smoke_test(model, config):
    if torch.count_nonzero(model.item_embedding.weight[0]).item():
        raise ValueError("padding row changed")


def train(model, train_path: Path, config: dict, seed: int, *, observer=None) -> None:
    rows = histories(train_path, config)
    samples = examples(rows, config)
    rng = random.Random(seed)
    optimizer = torch.optim.Adam(model.parameters(), lr=config["lr"])
    size = config["batch_size"]
    model.train()
    with Path("epochs.jsonl").open("x", encoding="utf-8") as log:
        for epoch in range(config["epochs"]):
            start = time.perf_counter()
            rng.shuffle(samples)
            total = count = 0
            for offset in range(0, len(samples), size):
                batch = batch_for(rows, samples[offset:offset+size], config, rng)
                optimizer.zero_grad(set_to_none=True)
                loss = compute_loss(model(*batch["args"]), batch, config)
                if not torch.isfinite(loss).item():
                    if observer:
                        failed = observer.epoch(None, start, offset//size, optimizer.param_groups[0]["lr"])
                        print(json.dumps(dict(epoch=epoch+1, **failed)), file=log, flush=True)
                    raise ValueError("non-finite training loss")
                loss.backward()
                if observer:
                    observer.backward_done()
                optimizer.step()
                weight = len(batch["target"])
                total += loss.item() * weight
                count += weight
            row = dict(epoch=epoch+1, positions=count, loss=total/count)
            if observer:
                row.update(observer.epoch(row["loss"], start, (len(samples)+size-1)//size,
                                          optimizer.param_groups[0]["lr"]))
            print(json.dumps(row, allow_nan=False), file=log, flush=True)
