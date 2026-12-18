"""Aggregate development receipts. No label-file argument or final evaluation."""
import argparse
import csv
import json
import math
from pathlib import Path
from statistics import mean, stdev

import numpy as np

from .calibrate import check_task, read, save
from .prepare import CONFIG, ROOT, digest, require
from mle_rec.skills import digest as object_digest

METRICS = ("NDCG@10", "Recall@10", "Hit@10")
METHODS = ("Random", "MostPop", "ReversePop", "Init", "short", "ml100k")
STAGES = ("search", "confirm")


def paired(model, other):
    # Hold training seeds fixed. Resample the same user indices on both sides.
    delta = model-other
    user = delta.mean(axis=0)
    rng = np.random.default_rng(700)
    estimates = rng.choice(user, size=(2000, len(user))).mean(axis=1)
    return dict(gain=float(user.mean()), wins=int((delta.mean(axis=1)>0).sum()),
                user_ci95=np.quantile(estimates, [.025, .975]).tolist())


def summarize(rows, values, seeds, limits):
    out = {}
    for stage in STAGES:
        scores, stats = {}, {}
        for method in METHODS:
            group = [r for r in rows if r["stage"] == stage and r["method"] == method]
            stats[method] = {m: mean(r[m] for r in group) for m in METRICS}
            stats[method]["ndcg_seed_sd"] = stdev(r[METRICS[0]] for r in group) if len(group)>1 else None
            scores[method] = np.array([values[stage, method, r["seed"]] for r in group])
        pairs = {m: paired(scores["ml100k"], scores[m]) for m in METHODS[:-1]}
        require(pairs["Random"]["gain"] >= limits["lift_over_random_min"]
                and pairs["Random"]["user_ci95"][0] > 0
                and all(pairs[m]["wins"]==len(seeds) for m in ("Random","Init","ReversePop"))
                and pairs["short"]["wins"] >= limits["min_paired_wins"]
                and pairs["short"]["gain"] >= limits["paired_gain_min"], "BLOCKED: reliability")
        out[stage] = dict(means=stats, paired_ndcg=pairs)
    return out


def export(task_path, root, commitment, out):
    task, cfg = check_task(task_path)
    plan, timing = read(root/"plan.json"), read(root/"completed.json")
    require(plan["config"] == cfg and plan["task"] == task.inputs(), "different inputs")
    require(timing["arms"]["ml100k"]["wall"] <= cfg["acceptance"]["max_full_round_seconds"],
            "BLOCKED: cost")
    profile = read(task_path.parent/"profile.json")
    cohort = {name: sorted(int(line.split()[0]) for line in Path(path).read_text().splitlines())
              for name, path in zip(STAGES, (task.validation_path, task.confirmation_path))}
    rows, values, arms = [], {}, {}

    def add(method, seed, epoch, stage, obs, metrics, train_seconds=None):
        users = cohort[stage]
        require(sorted(map(int, obs["users"])) == users, "population mismatch")
        for metric in METRICS:
            check = math.fsum(obs["users"][str(u)][metric] for u in users)/len(users)
            require(check == metrics[metric] and 0 <= check <= 1, "metric mismatch")
        values[stage,method,seed] = [obs["users"][str(u)][METRICS[0]] for u in users]
        rows.append(dict(benchmark="primary", method=method, seed=seed, epochs=epoch,
                         stage=stage, users=len(users), **metrics, train_seconds=train_seconds,
                         eval_seconds=obs["seconds"], source="P7"))

    for method in METHODS[:4]:
        for seed in ([None] if method in ("MostPop","ReversePop") else task.random_seeds):
            for stage in STAGES:
                obs = read(root/"controls"/f"{method}-{seed}-{stage}.json")
                add(method, seed, 0, stage, obs, obs["metrics"])

    for method in METHODS[4:]:
        folder = root/"arms"/method/method
        record = read(folder/(method+"-0000")/"record.json")
        env = read(folder/"environment.json")
        gates = {k:v["status"] for k,v in record["verification"].items()}
        epoch = record["training_config"]["epochs"]
        require(set(gates.values()) == {"PASS"} and record["provider_calls"] == 0
                and record["promotion_status"] == "BASELINE"
                and epoch == (cfg["short_epochs"] if method=="short" else cfg["training"]["epochs"]),
                "unexpected baseline")
        jobs = {(a["stage"],a["seed"]):Path(a["directory"]) for a in record["attempts"]}
        losses = {}
        for stage, key, job in zip(STAGES, ("trials","confirmation"), ("evaluate","confirm")):
            require([r["seed"] for r in record[key]] == task.random_seeds, "incomplete trials")
            for trial in record[key]:
                seed = trial["seed"]
                training = jobs["train", seed]
                if stage == "search":
                    require(digest(Path(trial["checkpoint"])) == trial["checkpoint_hash"], "weights changed")
                    trace = [json.loads(x) for x in (training/"epochs.jsonl").read_text().splitlines()]
                    require(len(trace)==epoch and all(x["positions"]==profile["stats"]["train_events"]
                                                     for x in trace), "incomplete training")
                    losses[str(seed)] = [trace[0]["loss"], trace[-1]["loss"]]
                add(method, seed, epoch, stage, read(jobs[job,seed]/"ranking.json"), trial["metrics"],
                    read(training/"output.json")["training_time"] if stage=="search" else None)
        arms[method] = dict(gates=gates, first_last_loss=losses, git_commit=record["git_commit"],
                            protocol_hash=record["protocol_hash"], parameters=record["parameters"],
                            checkpoints=[t["checkpoint_hash"] for t in record["trials"]],
                            screening=read(root/("screen-"+method)/"result.json"),
                            stage_seconds={stage:sum(a["seconds"] for a in record["attempts"] if a["stage"]==stage)
                                           for stage in ("verify","train","evaluate","confirm")})
    summary = summarize(rows, values, task.random_seeds, cfg["acceptance"])
    legacy = ROOT.parent/"docs/p66/dev1500"
    check = read(root/"compatibility.json")["dev"]
    require(check == read(legacy.parent/"checks.json")["dev"], "Amazon regression mismatch")
    with (legacy/"measurements.csv").open(encoding="utf-8") as f:
        for r in csv.DictReader(f):
            if r["method"] in ("random","mostpop") or (r["method"]=="bpr-mf" and r["epoch"]=="20"):
                rows.append(dict(benchmark="compatibility", method=r["method"], seed=r["seed"],
                    epochs=r["epoch"], stage=r["stage"], users=r["users"], **{m:r[m] for m in METRICS},
                    train_seconds=r["train_seconds"] if r["stage"]=="search" else None,
                    eval_seconds=r["eval_seconds"], source="P6.6 archived"))
    out.mkdir(parents=True, exist_ok=False)
    with (out/"baseline_results.csv").open("x", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    files = [CONFIG, ROOT/"train.py", ROOT/"amazon.py", ROOT/"bpr_mf.py",
             *sorted(Path(__file__).resolve().parent.glob("*.py"))]
    source = {f.relative_to(ROOT.parent).as_posix():digest(f) for f in files}
    require(commitment.name == "commitment.json", "expected a hash commitment, never labels")
    lock = read(commitment)
    require(set(lock) == {"labels_sha256"} and len(lock["labels_sha256"]) == 64, "bad commitment")
    primary = dict(config=cfg, dataset="MovieLens 100K (1998-04), ml-100k/u.data",
        version="p7-v1", numeric_settings=record["numeric_settings"],
        loss="mean softplus(-margin)", random="NumPy default_rng: seed + (1000003 for confirm else 0)",
        reference="group by user, equal weight across seeds, paired user bootstrap 2000 draws seed 700",
        origin="https://grouplens.org/datasets/movielens/100k/", model="backbone/bpr_mf.py BPRMF",
        preprocessing="All ratings implicit. At least two training items. Last three whole timestamps "
                      "held out. Train-only vocabulary. Roll forward observed warm history, exclude it "
                      "from ranking. Drop cold targets and empty baskets separately per split.",
        optimizer="Adam defaults with configured lr. One uniform unseen negative per positive per epoch.",
        checkpoint="last fixed epoch, no early stopping", profile=profile, protocol=task.protocol,
        metrics=list(METRICS), aggregation="binary relevance, macro users then equally weighted training seeds",
        final=dict(status="NOT_RUN", commitment=lock), allowed_modifications=task.allowed_modifications,
        budget=dict(screen_fits=2, harness_fits=6, gpu_hours=0, live_calls=0),
        source_sha256=source, harness_digest=object_digest(env["harness"]),
        environment={k:v for k,v in env.items() if k not in ("harness","executable")},
        arms=arms, timing_seconds=timing, summary=summary,
        limitations=["Warm item activity, not rating preference", "Per-user chronology, no global cutoff",
                     "Three optimization seeds, one population", "L0 only. No final scorer in P7."])
    archived = read(legacy/"manifest.json")
    compatibility = dict(id="amazon-p66-dev1500-bpr20", dataset="Sports_and_Outdoors.csv",
        dataset_sha256=archived["csv_sha256"], seeds=archived["seeds"], sampling_seed=archived["sampling_seed"],
        users=archived["eligible"], items=archived["train_items"], train_events=archived["train_events"],
        ranking=archived["protocols"], final="NOT_RUN",
        protocol="docs/p66/dev1500/manifest.json", protocol_sha256=digest(legacy/"manifest.json"),
        results_sha256=digest(legacy/"measurements.csv"), verification=check,
        model="BPR-MF DIM=32 INIT_STD=0.1, Adam lr=0.01 batch=1024, epoch 20",
        role="Fixed 101-candidate regression only. Archived five-seed measurements, no P7 retraining.")
    save(out/"benchmark_manifest.json", dict(status="PASS", primary=primary, compatibility=compatibility,
                                             results_sha256=digest(out/"baseline_results.csv")))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("task_path","root","commitment","out"):
        parser.add_argument(key, type=Path)
    export(**vars(parser.parse_args()))
