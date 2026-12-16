"""P4 end-to-end driver. Only proposal fault injection is scripted; gates and decisions are real."""
import argparse
from contextlib import closing
from dataclasses import replace
import json
import math
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import time
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT / "src"))

from mle_rec.agent import MockProvider
from mle_rec.harness import Harness
from mle_rec.memory import Memory
from mle_rec.schemas import TaskSpec, dump, fingerprint, require, write
from mle_rec.storage import Store
from mle_rec.study import validate


def task():
    src = HERE / "ranking"
    spec = TaskSpec.load(ROOT / "configs/tasks/mock.yaml")
    return replace(spec, campaign_id="rec", task_name="Mock Top-2 recommendation",
                   task_type="implicit_ranking", backbone_name="four_item_mock", dataset_name="fixture",
                   source_dir=str(src), train_entrypoint=str(src / "train_entry.py"),
                   evaluation_entrypoint=str(src / "eval_entry.py"), protected_files=[],
                   primary_metric="NDCG@2", secondary_metrics=["Hit@2"],
                   protocol={"split": "validation", "k": 2},
                   training_config={"items": 4, "max_block": 32},
                   allowed_modifications={"model.py": ["STEP_SIZE", "WIDTH", "BLOCK_SIZE"]},
                   max_iterations=5, max_repairs=0, llm_call_budget=10)


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def stop_controller(root, h):
    # Stop the actual CLI after the training worker signals entry, before checkpoint write.
    proc = subprocess.Popen([sys.executable, "-B", str(ROOT / "mle.py"), "--root", str(root),
                             "step", "rec"])
    deadline = time.monotonic() + 35
    try:
        while not list(h.root.glob("rec-0001/train-*/training.started")):
            require(proc.poll() is None and time.monotonic() < deadline, "training marker timeout")
            time.sleep(0.02)
        proc.kill()
        proc.wait(timeout=10)
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait()
    db = Store(h.root)
    try:
        interrupted = db.get(1)
        require(interrupted["phase"] == "TRAINING" and interrupted["job"]["seed"] == 42,
                "interruption missed the training phase")
    finally:
        db.db.close()
    state = Harness(h.root).run("resume")
    require(state["champion"] == 1 and state["calls"] == 2, "promotion or call count after resume")
    require(h.run("resume")["seconds"] == state["seconds"], "resume charged twice")
    return interrupted


def execute(root):
    root.mkdir(parents=True, exist_ok=False)
    spec = task()
    h = Harness.initialize(root, spec)
    h.run("baseline")
    records = lambda i: read(h.root / f"rec-{i:04d}" / "record.json")
    baseline = records(0)
    original = fingerprint(Path(spec.source_dir) / "model.py")
    interrupted = stop_controller(root, h)
    promoted = records(1)
    require(promoted["primary_metric"] > baseline["primary_metric"]
            and promoted["promotion_status"] == "PROMOTED"
            and all(g["status"] == "PASS" for g in promoted["verification"].values()), "A")
    train_jobs = [j for j in promoted["attempts"] if j["stage"] == "train"]
    require(promoted["git_commit"] == interrupted["git_commit"]
            and train_jobs[0]["directory"] == interrupted["job"]["directory"]
            and [j["seed"] for j in train_jobs] == spec.random_seeds
            and len(list(h.root.glob("rec-0001/train-*/receipt.json"))) == 2, "repeated worker")
    contexts = []
    real = MockProvider.complete
    for i, injection in [(2, None), (3, ("BLOCK_SIZE", 128)), (4, None), (5, ("WIDTH", 3))]:
        def scripted(self, operation, context):
            contexts.append((i, operation, context))
            answer = real(self, operation, context)
            if operation == "plan":
                if injection:
                    name, value = injection
                    answer.update(hypothesis=f"{name}={value} may improve NDCG@2",
                                  plan=f"Compare {name} on fixed validation",
                                  modification_summary=f"Set {name} to {value}",
                                  change=dict(file="model.py", variable=name, value=value))
                # Provider has no authority over control fields.
                answer.update(verification={"G4": {"status": "PASS"}}, primary_metric=999,
                              promotion_status="PROMOTED", llm_call_budget=999, max_iterations=999,
                              protocol={"k": 999}, extra_file="unapproved.py")
            return answer

        with patch.object(MockProvider, "complete", scripted):
            state = h.run("run")
        require(state["champion"] == 1 and state["iterations"] == i, "champion changed")
        require(records(i)["parent_commit"] == promoted["git_commit"], "wrong parent commit")
        require(records(1) == promoted and records(0) == baseline, "stored record changed")
        for r in (baseline, promoted):
            require(all(fingerprint(Path(r["source"]) / k) == v for k, v in r["manifest"].items()),
                    "snapshot changed")
            for trial in r["trials"]:
                require(fingerprint(Path(trial["checkpoint"])) == trial["checkpoint_hash"], "weights changed")
    require(fingerprint(Path(spec.source_dir) / "model.py") == original, "source changed")
    rows = [records(i) for i in range(6)]
    _, a, b, d, e, c = rows
    require(b["promotion_status"] == "REJECTED" and b["primary_metric"] < a["primary_metric"], "B")
    require(c["verification"]["G2"]["status"] == "FAIL" and "dimension" in c["reason"]
            and [j["stage"] for j in c["attempts"]] == ["verify"], "C")
    require(d["failure_type"] == "RESOURCE_FAILURE" and d["failed_stage"] == "TRAINING"
            and [j["stage"] for j in d["attempts"]] == ["verify", "train"]
            and not d["trials"] and not d.get("checkpoint"), "D")
    prompt = next(ctx for i, op, ctx in contexts if i == 4 and op == "plan")
    reflection = next(ctx for i, op, ctx in contexts if i == 4 and op == "reflect")
    require(any(x["hypothesis"] == b["hypothesis"] for x in prompt["recent"])
            and any(x["id"] == b["experiment_id"] for x in prompt["failures"])
            and e["hypothesis"] == b["hypothesis"] and e["duplicate"]["status"] == "EXACT"
            and not e["attempts"] and "repeated_direction" in str(reflection["trajectory"]), "E")
    require(state["status"] == "COMPLETED" and state["calls"] == 10
            and h.run("run", 50)["iterations"] == 5, "limits bypassed")
    require(not list(root.rglob("unapproved.py")) and not any(
        key in str(contexts) for key in ("test_path", "test_set", "validation_path",
                                         "checkpoint", "artifact_paths")), "context/file boundary")
    require(math.isclose(state["seconds"], sum(j["seconds"] for r in rows for j in r["attempts"])),
            "resource reconciliation")
    with closing(sqlite3.connect(":memory:")) as db:
        memory = Memory(root, db)
        for r in rows:
            ep = memory.episode(r["experiment_id"])
            require(ep["OBSERVED_FACT"]["verification"] == r["verification"]
                    and ep["INTERPRETATION"]["reflection"] == r["reflection"] and r["reflection"],
                    "archive mismatch")
        skills = memory.skills.list()
        require(skills and all(s["validation_status"] == "CANDIDATE" and
                len(s["supporting_experiments"]) >= 2 for s in skills), "F")
        trigger = db.execute("SELECT triggers FROM mem.distillations WHERE episode='rec-0005'").fetchone()
        require(trigger and "PERIODIC" in json.loads(trigger[0]), "periodic distillation absent")
        candidate = next(s for s in skills if s["category"] == "REFLECTION")
        sid = candidate["skill_id"]
        study = validate(root, memory, sid, 1, replace(spec, random_seeds=[103, 104], max_iterations=3))
        require(study["decision"] == "REJECTED" and not memory.skills.list(status="ACTIVE")
                and memory.skills.get(sid, 1)["validation_status"] == "DEPRECATED", "G")
        failures = db.execute("SELECT episode,kind FROM mem.failures ORDER BY episode").fetchall()
        counts = {name: db.execute(f"SELECT COUNT(*) FROM mem.{name}").fetchone()[0]
                  for name in ("episodes", "failures", "semantic", "skills", "studies")}
        events = db.execute("SELECT id,version,status FROM mem.skill_events ORDER BY rowid").fetchall()
        require(counts["episodes"] == 6 and counts["failures"] == 4 and counts["studies"] == 1,
                "unexpected memory counts")
    require({x[0] for x in failures} == {r["experiment_id"] for r in [b, c, d, e]}, "failure archive")
    evidence = dict(status={k: "PASS" for k in "ABCDEFGH"}, campaign=state["status"],
                    provider_calls=state["calls"], charged_seconds=state["seconds"],
                    champion=a["experiment_id"], interrupted_phase=interrupted["phase"],
                    resumed_seeds=[j["seed"] for j in train_jobs], failures=failures,
                    repeated_warning=reflection["trajectory"]["verification_diagnostics"]["G1"],
                    candidates=skills, study=study, mock_protocol=spec.protocol,
                    memory_counts=counts, skill_events=events,
                    rows=[dict(id=r["experiment_id"], commit=r["git_commit"], parent=r["parent_commit"],
                               primary=r["primary_metric"], secondary=r["secondary_metrics"],
                               decision=r["promotion_status"], reason=r["reason"],
                               stages=[j["stage"] for j in r["attempts"]],
                               gates={k:v["status"] for k,v in r["verification"].items()}) for r in rows])
    return evidence


def run(output):
    token = "p4-offline-canary-8x7q"
    with patch.dict(os.environ, MLE_REC_API_KEY=token):
        evidence = execute(output)
    require(not any(token.encode() in path.read_bytes() for path in output.rglob("*") if path.is_file()),
            "credential in run artifacts")
    evidence["credential_canary_found"] = False
    write(output / "scenarios.json", dump(evidence))
    print(dump({k:evidence[k] for k in ("status", "champion", "rows", "failures")}))
    return evidence


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("output", type=Path)
    run(parser.parse_args().output.resolve())
