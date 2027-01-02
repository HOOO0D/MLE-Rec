"""One offline development round. No vault, network or final evaluator."""
import argparse
from dataclasses import asdict, replace
import os
from pathlib import Path
import shutil

from acceptance.p8_campaign import MANIFEST, check_baseline, check_contract
from mle_rec.experiment.recommendation.protocols.calibrate import check_task
from mle_rec.experiment.recommendation.protocols.anchors import original_protocol, verify_sources
from mle_rec.experiment.recommendation.adapter import matches
from mle_rec import scoring, study_runner as study
from mle_rec.campaign import CampaignSpec
from mle_rec.harness import Harness
from mle_rec.schemas import TaskSpec, dump, fingerprint, require, write

ROOT = study.ROOT
REPLY = ROOT/"configs/benchmarks/p9_reply.json"


def development(path, mode):
    public = path.resolve().parent
    task = TaskSpec.load(path)
    for name, value in (("train", task.dataset_path), ("search", task.validation_path),
                        ("confirm", task.confirmation_path)):
        require(Path(value) == public/(name+".tsv"), "unexpected public path")
    require(matches(task), "unexpected entry")
    check_contract(task)
    task, cfg = check_task(path)
    frozen = study.read(MANIFEST)
    p = frozen["primary"]
    require(frozen["status"] == "PASS" and p["config"] == cfg and original_protocol(task.protocol) == p["protocol"]
            and fingerprint(MANIFEST.with_name("baseline_results.csv")) == frozen["results_sha256"]
            and verify_sources(p["source_sha256"]), "P7 drift")
    require(mode in ("fixed", scoring.VERSION), "invalid generation mode")
    return replace(task, campaign_id="p9-"+mode, task_name=task.task_name+"-p9-"+mode,
                   provider="offline_reply", mutation_mode="NUMERIC_ONLY" if mode == "fixed" else mode)


def reply(mode):
    data = study.read(REPLY)
    if mode == "fixed":
        plan = data["plan_enhanced"]
        plan["change"] = dict(file="bpr_mf.py", variable="INIT_STD", value=0.05)
        plan["hypothesis"].update(target_component="INIT_STD", proposed_intervention="Reduce INIT_STD.",
                                  uncertainty="Small initial gradients may slow learning.")
        plan["novelty_check"]["justification"] = "Isolate initialization scale."
    return data


def run(root, path, mode, resume=False):
    os.environ["CUDA_VISIBLE_DEVICES"] = "-1"
    task = development(path, mode)
    hashes = study.sources()
    if mode == scoring.VERSION:
        hashes["benchmarks/recommendation/backbones/score.json"] = fingerprint(ROOT/"benchmarks/recommendation/backbones/score.json")
    for name in ("acceptance/p9_campaign.py", "acceptance/p8_campaign.py",
                 "configs/benchmarks/p9_reply.json", "docs/p7/benchmark_manifest.json",
                 "docs/p7/baseline_results.csv"):
        hashes[name] = fingerprint(ROOT/name)
    hashes.update(verify_sources(study.read(MANIFEST)["primary"]["source_sha256"]))
    frozen = dict(source=hashes, task=asdict(task), inputs=task.inputs(), mode=mode)
    code = root/"frozen-code"
    if resume:
        require(study.read(root/"freeze.json") == frozen and all(
            fingerprint(code/k) == v for k, v in hashes.items()), "P9 freeze changed")
        runner = Harness(root/task.campaign_id)
        state = runner.run("resume")
    else:
        root.mkdir(parents=True, exist_ok=False)
        for name, expected in hashes.items():
            dest = code/name
            dest.parent.mkdir(exist_ok=True, parents=True)
            shutil.copyfile(ROOT/name, dest)
            require(fingerprint(dest) == expected, "source drift during freeze")
        write(root/"freeze.json", dump(frozen))
        config = CampaignSpec("One matched BPR scoring intervention", 3600,
                              skill_mode="STATIC", invalid_retries=0, api_retries=0)
        runner = Harness.initialize(root, task, config=config, replies=[reply(mode)])
        state = runner.run("baseline")
    rows = study.history(runner.root)
    check_baseline(rows[0], task)
    if len(rows) == 1 and state["status"] == "READY":
        state = runner.run("run", 1)
    base, row = study.history(runner.root)
    require(row["phase"] == "COMPLETED" and row["trials"] and
            (row.get("failure_type") == "PERFORMANCE_FAILURE" or row["promotion_status"] == "PROMOTED")
            and row["new_memory_items"]["episode"] == row["experiment_id"], "incomplete candidate")
    if mode == scoring.VERSION:
        for trial in row["trials"]:
            proof = row["score_witnesses"][str(trial["seed"])]
            require(proof["train"] == proof["evaluate"], "reconstruction mismatch")
    require(state["status"] == "COMPLETED" and state["calls"] == 2
            and all(x["status"] == "LOCAL" for x in row["llm_calls"]), "offline accounting mismatch")
    summary = {k: row.get(k) for k in (
        "experiment_id", "protocol_hash", "parent_commit", "git_commit", "proposal_sha256",
        "parent_score_sha256", "score_spec", "score_sha256", "score_witnesses", "changed_files",
        "promotion_status", "reason", "delta", "training_time", "gpu_seconds", "new_memory_items")}
    summary.update(mode=mode, provider=task.provider, champion=state["champion"], status=state["status"],
                   baseline_confirm=base["confirmation"], search_ndcg=row["primary_metric"],
                   calls=state["calls"], worker_seconds=state["seconds"],
                   baseline_seconds=base["gpu_seconds"], baseline_mean=base["primary_metric"],
                   gates={k: v["status"] for k, v in row["verification"].items()},
                   search=[{k: t[k] for k in ("seed", "metrics", "checkpoint_hash")} for t in row["trials"]],
                   confirm=row["confirmation"], baseline_first=base["trials"][0]["metrics"],
                   freeze_sha256=fingerprint(root/"freeze.json"))
    if not (root/"summary.json").exists():
        write(root/"summary.json", dump(summary))
    require(study.read(root/"summary.json") == summary, "evidence drift")
    print(dump(summary))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("task", type=Path)
    parser.add_argument("root", type=Path)
    parser.add_argument("--mode", choices=["fixed", scoring.VERSION], default="fixed")
    parser.add_argument("--resume", action="store_true")
    args = parser.parse_args()
    run(args.root, args.task, args.mode, args.resume)
