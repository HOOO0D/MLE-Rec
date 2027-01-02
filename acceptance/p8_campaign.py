"""Offline P7 acceptance. Freeze a single finite arm, then use P6.5 execution and sealing."""
import argparse
import csv
from dataclasses import asdict, replace
import os
from pathlib import Path

from mle_rec.experiment.recommendation.protocols.check import verify
from mle_rec.experiment.recommendation.protocols.anchors import original_protocol
from mle_rec import study_runner as study
from mle_rec.schemas import dump, fingerprint, require, write
from mle_rec.skills import digest

MANIFEST = study.ROOT / "docs/p7/benchmark_manifest.json"
# P7 checks paths, split bytes and training. Pin the remaining TaskSpec fields too.
TASK_DIGEST = "9fb47d1aa2b78fb74c6df537914756fb26fbd2f5249ec5c689e435b58b8a2c4b"
SOURCE_DIGEST = "6ac462a32167aad552fff6f621b96d46c89794980638436314c58950ef56898a"


def check_contract(task):
    fields = asdict(task)
    fields["protocol"] = original_protocol(task.protocol)
    for key in ("source_dir", "dataset_path", "validation_path", "confirmation_path",
                "train_entrypoint", "evaluation_entrypoint"):
        fields.pop(key)
    fields["training_config"].pop("train_file")
    require(digest(fields) == TASK_DIGEST, "P7 task settings changed")


def freeze(root, path, commitment, group):
    require(group in ("G0", "G1", "G2", "G3", "G4"), "unknown offline control")
    public, vault = path.resolve().parent, commitment.resolve().parent
    for a, b in ((public, vault), (root.resolve(), public), (root.resolve(), vault)):
        require(not a.is_relative_to(b) and not b.is_relative_to(a), "overlapping directories")
    task = verify(path, MANIFEST, commitment)
    check_contract(task)
    require(all(Path(p).resolve().parent == public for p in
                (task.dataset_path, task.validation_path, task.confirmation_path)), "nonpublic split")
    hashes = study.sources()
    require(digest(hashes) == SOURCE_DIGEST, "P6.5 source changed")
    task = replace(task, max_iterations=5)
    root.mkdir(parents=True, exist_ok=False)
    spec = dict(version=study.PROMPT, task=asdict(task), groups=study.GROUPS, inputs=task.inputs(),
                live=False, wall=3600, source_snapshot=None, source=hashes, git=study.archive(root, hashes),
                environment=study.environment(), provider=dict(model="local_policy"),
                sampling=dict(temperature=.5, remote_seed=None, max_tokens=2048),
                cells=[dict(id=group+"_801", group=group, seed=801, variant=None)], search_seeds=[801],
                hidden=None, static=study.static_skills(), initial_memory=[], transfer={},
                search_space=study.NUMERIC, study_rounds=3, study_training_seeds=[1042, 1043],
                study_wall_per_arm=3600, study_boundary=task.distill_interval, study_limit=0,
                termination=dict(max_failures=3, uninformative=3, invalid=2, review_after=3),
                duplicate_guard="same parent and edit, every arm",
                p7_manifest_sha256=fingerprint(MANIFEST), driver_sha256=fingerprint(Path(__file__)),
                offline_limits=dict(api_calls=0, tokens=0, usd=0, gpu_seconds=0))
    write(root/"batch.json", dump(spec))
    write(root/"freeze.json", dump(dict(sha256=digest(spec))))
    return spec["cells"][0]


def check_baseline(row, task):
    with MANIFEST.with_name("baseline_results.csv").open(encoding="utf-8") as f:
        reference = {(r["stage"], int(r["seed"])): r for r in csv.DictReader(f)
                     if r["benchmark"] == "primary" and r["method"] == "ml100k"}
    require(row["promotion_status"] == "BASELINE", "missing baseline")
    for key, stage in (("trials", "search"), ("confirmation", "confirm")):
        require([r["seed"] for r in row[key]] == task.random_seeds, "wrong seeds")
        for trial in row[key]:
            for metric in [task.primary_metric, *task.secondary_metrics]:
                expected = float(reference[stage, trial["seed"]][metric])
                require(abs(trial["metrics"][metric] - expected) < 1e-12, "baseline drift")


def run(root, path, commitment, group):
    os.environ.update(CUDA_VISIBLE_DEVICES="-1", OMP_NUM_THREADS="1", MKL_NUM_THREADS="1")
    cell = freeze(root, path, commitment, group)
    state = study.run_cell(root, cell["id"])
    require(state["status"] == "COMPLETED" and state["calls"] == 0, "incomplete offline campaign")
    rows = study.history(study.directory(root, cell)/cell["id"])
    check_baseline(rows[0], study.load(root)[1])
    study.seal(root)
    print(dump(dict(cell=cell, iterations=state["iterations"], reason=state["reason"],
                    champion=state["champion"], calls=state["calls"], sealed=True)))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("task", type=Path)
    parser.add_argument("commitment", type=Path)
    parser.add_argument("root", type=Path)
    parser.add_argument("--group", choices=["G0", "G1", "G2", "G3", "G4"], default="G4")
    args = parser.parse_args()
    run(args.root, args.task, args.commitment, args.group)
