"""Offline transport fixture. Uses the actual Amazon data, workers, gates and ledger."""
import argparse
import io
import json
import os
import sys
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from mle_rec.harness import Harness
from mle_rec.schemas import TaskSpec, dump, fingerprint, require
from mle_rec.storage import Store


class OfflineReplies:
    """Only the remote response is scripted. No network or paid calls."""

    def __init__(self, task: TaskSpec):
        self.task = task
        self.plans = self.reflections = 0

    def open(self, request, timeout):
        messages = json.loads(request.data)["messages"]
        context = json.loads(messages[-1]["content"])
        if "structure" in context:
            require(list(context["structure"]) == list(self.task.allowed_modifications)
                    and len(context["structure"]) == 1, "unexpected editable source")
            require(context["task"]["backbone_name"] == self.task.backbone_name,
                    "wrong task in prompt")
            if self.plans:
                require(any(e["id"] == f"{self.task.campaign_id}-0001"
                            for e in context["experiments"]), "missing previous experiment")
            file, = context["structure"]
            choices = {
                "SASRec": [("DROPOUT", 0.2, "Less dropout may reduce underfitting."),
                           ("DIM", 32, "A smaller embedding may reduce variance.")],
                "BPR-MF": [("INIT_STD", 0.03, "Lower initial noise may help short training."),
                           ("DIM", 64, "Extra factors may separate similar items.")],
            }
            field, value, hypothesis = choices[self.task.backbone_name][self.plans]
            self.plans += 1
            reply = dict(hypothesis="[offline] " + hypothesis,
                         plan=f"Change only {field} and compare paired validation NDCG.",
                         modification_summary=f"{field} -> {value}",
                         change=dict(file=file, variable=field, value=value))
        else:
            self.reflections += 1
            reply = dict(reflection=f"[offline] {context['promotion_status']}, "
                         f"delta={context['delta']}. Fixed validation only.")
        return io.BytesIO(json.dumps({"choices": [{"message": {
            "content": json.dumps(reply)}}]}).encode())


def run(config: Path, root: Path) -> dict:
    original = TaskSpec.load(config)
    task = replace(original, campaign_id="offline-" + original.campaign_id,
                   max_iterations=2, llm_call_budget=4, max_repairs=0)
    h = Harness.initialize(root, task)
    replies = OfflineReplies(task)
    env = dict(MLE_REC_ENDPOINT="https://offline.invalid", MLE_REC_MODEL="fixture",
               MLE_REC_API_KEY="offline-placeholder-only")
    with patch.dict(os.environ, env), patch("urllib.request.build_opener", return_value=replies):
        require(h.run("baseline")["status"] == "READY", "baseline failed")
        state = h.run("run", 2)
    db = Store(h.root)
    try:
        rows = db.history()
    finally:
        db.db.close()
    require(state["status"] == "COMPLETED" and len(rows) == 3
            and replies.plans == replies.reflections == 2 and state["calls"] == 4,
            "incomplete offline run")
    results = []
    champion = 0
    for row in rows:
        gates = {g: v["status"] for g, v in row["verification"].items()}
        require(all(gates[g] == "PASS" for g in ("G0", "G1", "G2"))
                and row["trials"] and row["phase"] == "COMPLETED", "incomplete training")
        require(set(row["manifest"]) == {*task.allowed_modifications, *task.protected_files},
                "unexpected source")
        if row["iteration"]:
            require(row["parent_experiment_id"] == rows[champion]["experiment_id"]
                    and row["changed_files"] == list(task.allowed_modifications)
                    and row["reflection"].startswith("[offline]"), "invalid candidate")
            if row["promotion_status"] == "PROMOTED":
                require(gates["G4"] == "PASS", "unconfirmed promotion")
                champion = row["iteration"]
            else:
                require(row["failure_type"] == "PERFORMANCE_FAILURE", "unexpected failure")
        trials = []
        for trial in row["trials"]:
            require(fingerprint(Path(trial["checkpoint"])) == trial["checkpoint_hash"],
                    "checkpoint changed")
            trials.append({k: trial[k] for k in ("seed", "metrics", "checkpoint_hash")})
        results.append(dict(gates=gates, trials=trials, **{k: row.get(k) for k in (
            "experiment_id", "parent_experiment_id", "git_commit", "manifest", "change",
            "promotion_status", "reason", "training_time", "peak_gpu_memory", "parameters")}))
    require(champion == state["champion"], "wrong final champion")
    report = dict(mode="offline scripted HTTP replies, real PyTorch workers",
                  backbone=task.backbone_name, protocol=task.protocol, champion=champion,
                  training={k: v for k, v in task.training_config.items() if k != "train_file"},
                  inputs={Path(k).name: v for k, v in state["inputs"].items()}, results=results)
    (h.root / "smoke.json").write_text(dump(report), encoding="utf-8")
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("config", type=Path)
    parser.add_argument("--root", type=Path, required=True)
    args = parser.parse_args()
    report = run(args.config, args.root)
    for item in report["results"]:
        print(item["experiment_id"], item["promotion_status"],
              [t["metrics"] for t in item["trials"]])
