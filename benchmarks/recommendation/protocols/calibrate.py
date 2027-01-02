"""Two CPU smoke fits, then two independent three-seed Harness baselines. Never calls run/step."""
import argparse
from contextlib import chdir
from dataclasses import replace
import json
from pathlib import Path
import random
import time

import numpy as np
import torch

from .anchors import original_protocol
from ..datasets.prepare import CONFIG, ROOT, TaskSpec, digest, require
from ..evaluation.evaluate import measure, model_scores
from ..training import train
from mle_rec.harness import Harness
from mle_rec.schemas import dump


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def save(path, data):
    with path.open("x", encoding="utf-8") as out:
        out.write(dump(data))


def check_task(path):
    cfg = read(CONFIG)
    task = TaskSpec.load(path)
    p = task.protocol
    original_protocol(p)
    require(task.task_name == cfg["id"] and task.random_seeds == cfg["seeds"]
            and task.min_seed_wins == cfg["min_seed_wins"] and task.min_delta == cfg["min_delta"]
            and task.training_config == dict(cfg["training"], train_file=task.dataset_path,
                                             n_items=p["items"], n_users=p["users"])
            and task.training_config["device"] == "cpu"
            and digest(CONFIG) == p["config_sha256"],
            "unexpected calibration task")
    for key in ("dataset", "validation", "confirmation"):
        column = "train" if key == "dataset" else key
        require(digest(Path(getattr(task, key+"_path"))) == p[column+"_sha256"], "split changed")
    return task, cfg


def initialized(task, seed):
    random.seed(seed)
    np.random.seed(seed)
    torch.manual_seed(seed)
    return train.build_model(Path(task.source_dir), task.training_config)


def measure_control(folder, method, seed, path, protocol, score):
    start = time.perf_counter()
    with torch.inference_mode():
        metrics, users = measure(path, protocol, score)
    seconds = time.perf_counter() - start
    save(folder/f"{method}-{seed}-{path.stem}.json", dict(users=users, metrics=metrics, seconds=seconds))
    return metrics["NDCG@10"]


def references(task, folder, seeds, stage):
    cfg = task.training_config
    counts = np.bincount([i for row in train.histories(Path(task.dataset_path), cfg) for i in row])
    path, protocol = Path(task.validation_path), task.protocol
    if stage == "confirm":
        path = Path(task.confirmation_path)
        protocol = dict(protocol, validation_users=protocol["confirmation_users"])
    results = {}
    for name, sign in (("MostPop", 1), ("ReversePop", -1)):
        def pop(users, items):
            return np.broadcast_to(sign*counts[items], (len(users), len(items)))
        results[name] = measure_control(folder, name, None, path, protocol, pop)
    for seed in seeds:
        rng = np.random.default_rng(seed + (1000003 if stage == "confirm" else 0))
        results["Random", seed] = measure_control(folder, "Random", seed, path, protocol,
            lambda users, items: rng.random((len(users), len(items))))
        model = initialized(task, seed).eval()
        results["Init", seed] = measure_control(folder, "Init", seed, path, protocol, model_scores(model))
    return results


def screen(task, folder, seed):
    folder.mkdir()
    model = initialized(task, seed)
    with chdir(folder):
        start = time.perf_counter()
        train.train(model, Path(task.dataset_path), task.training_config, seed)
        elapsed = time.perf_counter()-start
        torch.save(model.state_dict(), "weights.pt")
    start = time.perf_counter()
    with torch.inference_mode():
        metrics, _ = measure(Path(task.validation_path), task.protocol, model_scores(model.eval()))
    save(folder/"result.json", dict(metrics=metrics, seed=seed, epochs=task.training_config["epochs"],
                                    train_seconds=elapsed, eval_seconds=time.perf_counter()-start))
    print(folder.name, metrics, flush=True)
    return metrics[task.primary_metric]


def run(path, root):
    task, cfg = check_task(path)
    seeds, limits = cfg["seeds"], cfg["acceptance"]
    require(len(seeds) == 3 and task.adapter == "torch" and task.primary_metric == "NDCG@10",
            "unexpected calibration design")
    seed = seeds[0]
    short = replace(task, campaign_id="short", training_config=dict(task.training_config, epochs=cfg["short_epochs"]))
    root.mkdir(parents=True, exist_ok=False)
    start = time.perf_counter()
    controls = root/"controls"
    controls.mkdir()
    save(root/"plan.json", dict(config=cfg, task=task.inputs(), screen_fits=2, confirmation_fits=6))
    refs = references(task, controls, [seed], "search")
    early = screen(short, root/"screen-short", seed)
    normal = screen(task, root/"screen-ml100k", seed)
    require(normal > max(early, refs["Init", seed], refs["ReversePop"])
            and normal-refs["Random", seed] >= limits["lift_over_random_min"],
            "BLOCKED: screen failed")
    require(min(task.protocol[key] for key in ("validation_users","confirmation_users"))
            /task.protocol["users"] >= limits["coverage_min"], "BLOCKED: coverage")
    # Do not re-run any control on the same population/seed.
    for s in seeds[1:]:
        rng = np.random.default_rng(s)
        for name, score in (("Random", lambda users, items: rng.random((len(users), len(items)))),
                            ("Init", model_scores(initialized(task, s).eval()))):
            measure_control(controls, name, s, Path(task.validation_path), task.protocol, score)
    references(task, controls, seeds, "confirm")
    timings = {}
    for spec in (short, task):
        begin = time.perf_counter()
        h = Harness.initialize(root/"arms"/spec.campaign_id, spec)
        state = h.run("baseline")
        elapsed = time.perf_counter()-begin
        require(state["status"] == "READY" and state["calls"] == 0, "BLOCKED: Harness failed")
        record = read(h.root/(spec.campaign_id+"-0000")/"record.json")
        require(all(gate["status"]=="PASS" for gate in record["verification"].values())
                and record["promotion_status"]=="BASELINE", "incomplete gates")
        trial = record["trials"][0]
        smoke = root/("screen-"+spec.campaign_id)
        a, b = [torch.load(p, map_location="cpu", weights_only=True)
                for p in (smoke/"weights.pt", trial["checkpoint"])]
        require(a.keys() == b.keys() and all(torch.equal(a[k], b[k]) for k in a)
                and trial["metrics"] == read(smoke/"result.json")["metrics"],
                "BLOCKED: same seed replay mismatch")
        timings[spec.campaign_id] = dict(wall=elapsed, device=state["seconds"],
                                         replay_tensors=len(a), calls=state["calls"])
        print(spec.campaign_id, timings[spec.campaign_id], record["primary_metric"], flush=True)
    save(root/"completed.json", dict(arms=timings, wall=time.perf_counter()-start))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("task", type=Path)
    parser.add_argument("root", type=Path)
    args = parser.parse_args()
    run(args.task.resolve(), args.root.resolve())
