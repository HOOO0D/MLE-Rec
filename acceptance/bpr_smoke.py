"""Run the existing week02 BPR-MF with its original frozen training/validation files twice."""
import argparse
import json
import os
from pathlib import Path
import shutil
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "src"))

from mle_rec.harness import Harness
from mle_rec.schemas import TaskSpec, dump, fingerprint, require, write

CODE = ("bpr_model.py", "train.py", "negative_sampling.py", "evaluate.py")
DATA = ("train_pairs.tsv", "valid_pairs.tsv")


def read(file):
    return json.loads(file.read_text(encoding="utf-8"))


def run(source: Path, root: Path):
    os.environ["CUDA_VISIBLE_DEVICES"] = "-1"
    original = source / "runs/day7_sgd_ml100k"
    config = read(original / "config.json")
    require(config["optimizer"] == "sgd" and config["epochs"] == 1 and config["dataset"] == "ml100k",
            "expected the original one-epoch SGD run")
    root.mkdir(parents=True, exist_ok=False)
    code = root / "model"
    code.mkdir()
    files = {**{name: source / name for name in CODE}, **{name: original / name for name in DATA}}
    before = {name: fingerprint(path) for name, path in files.items()}
    for name, path in files.items():
        copy = (code if name in CODE else root) / name
        shutil.copyfile(path, copy)
        require(fingerprint(copy) == before[name], "copy differs")
    shutil.copyfile(HERE / "bpr/bridge.py", code / "bridge.py")
    (code / "settings.py").write_text(f"DIM = {int(config['embedding_dim'])}\n")
    train = root / DATA[0]
    cfg = {k: config[k] for k in ("optimizer", "lr", "epochs", "n_users", "n_items", "n_train",
                                   "steps_per_epoch", "batch_size", "l2_weight", "device", "sampler")}
    cfg["train_file"] = str(train)
    seed = config["seed"]
    spec = TaskSpec(campaign_id="bpr", task_type="implicit_ranking", task_name="BPR smoke",
        adapter="torch", provider="openai_compatible", source_dir=str(code), backbone_name="BPRMF",
        dataset_name="MovieLens-100K", dataset_path=str(train), validation_path=str(root / DATA[1]),
        train_entrypoint=str(HERE / "bpr/trainer.py"), evaluation_entrypoint=str(HERE / "bpr/evaluator.py"),
        training_config=cfg, protocol=dict(split="validation", k=10, n_items=cfg["n_items"],
        n_valid=config["n_valid"], candidates="full_sort", mask="train", ties="item_id_asc"),
        primary_metric="NDCG@10", metric_direction="maximize", secondary_metrics=["Recall@10", "Hit@10"],
        random_seeds=[seed, seed+1], gpu_budget={"experiment_seconds": 600, "campaign_seconds": 600},
        max_iterations=1, experiment_timeout=120, llm_call_budget=2, max_repairs=0, min_delta=0.001,
        min_seed_wins=2, verification_loss="bce_logits", allowed_modifications={"settings.py": ["DIM"]},
        module_bindings={"settings.py:DIM": "base.user_embedding.embedding_dim"},
        protected_files=[*CODE, "bridge.py"])
    results = []
    for name in ("first", "replay"):
        resolved = (TaskSpec.load(root / "first/bpr/task.resolved.json") if name == "replay" else spec)
        require(resolved == spec, "saved task differs")
        h = Harness.initialize(root / name, resolved)
        state = h.run("baseline")
        r = read(h.root / "bpr-0000/record.json")
        require(state["calls"] == 0 and state["champion"] == 0, r.get("reason", "baseline failed"))
        gates = {g: x["status"] for g, x in r["verification"].items()}
        require(set(gates.values()) == {"PASS"}, "gate failure")
        trials = []
        for trial in r["trials"]:
            folder = Path(trial["checkpoint"]).parent
            stats = read(folder / "epoch.json")
            ev = next(a for a in r["attempts"] if a["seed"] == trial["seed"] and a["stage"] == "evaluate")
            ranking = read(Path(ev["directory"]) / "ranking.json")
            require(ranking["candidate_mode"] == "full_sort" and ranking["K"] == 10, "ranking protocol")
            require(fingerprint(Path(trial["checkpoint"])) == trial["checkpoint_hash"], "weight integrity")
            trials.append(dict(seed=trial["seed"], epoch=stats, ranking=ranking, metrics=trial["metrics"]))
        results.append(dict(gates=gates, trials=trials, protocol_hash=r["protocol_hash"],
                            task_sha256=fingerprint(h.root / "task.resolved.json"),
                            environment_sha256=fingerprint(h.root / "environment.json"),
                            calls=state["calls"], seeds=r["random_seeds"],
                            commit=r["git_commit"], parameters=r["parameters"], seconds=r["training_time"],
                            manifest=r["manifest"], checkpoint_hashes=[x["checkpoint_hash"] for x in r["trials"]]))
    original_stats = read(original / "history.jsonl")
    first = results[0]["trials"][0]["epoch"]
    require(first["initial"] == config["initial_weight_sha256"] and
            first["sample_sha256"] == original_stats["sample_sha256"], "source RNG mismatch")
    require(first["loss"] == original_stats["loss"], "historical training loss mismatch")
    for field in ("trials", "protocol_hash", "manifest", "parameters", "task_sha256",
                  "environment_sha256", "checkpoint_hashes", "seeds"):
        require(results[0][field] == results[1][field], f"replay mismatch: {field}")
    require(before == {n: fingerprint(p) for n, p in files.items()}, "original input changed")
    evidence = dict(source_hashes=before, config={**{k:v for k,v in cfg.items() if k != "train_file"},
                                                "embedding_dim": config["embedding_dim"]},
                    validation_pairs=config["n_valid"], protocol=spec.protocol,
                    original_loss=original_stats["loss"], runs=results, status="PASS")
    write(root / "bpr-evidence.json", dump(evidence))
    print(dump(evidence))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    run(args.source.resolve(), args.output.resolve())
