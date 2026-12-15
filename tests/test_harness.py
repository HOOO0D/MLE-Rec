import json
import subprocess
import sys
import time
from dataclasses import replace
from pathlib import Path

import pytest
from filelock import Timeout

from mle_rec.adapters import EvaluationAdapter
from mle_rec.agent import MockProvider
from mle_rec.harness import ExperimentManager, Harness
from mle_rec.policy import BudgetManager, PromotionPolicy
from mle_rec.schemas import TaskSpec
from mle_rec.storage import Store
from mle_rec.workspace import edit

REPO = Path(__file__).resolve().parents[1]


@pytest.fixture
def task():
    return TaskSpec.load(REPO / "configs/tasks/mock.yaml")


def history(h):
    db = Store(h.root)
    try:
        return db.history()
    finally:
        db.db.close()


def test_full_loop_git_and_isolation(tmp_path, task, monkeypatch):
    key = "fake-credential-do-not-persist"
    monkeypatch.setenv("MLE_REC_API_KEY", key)
    contexts = []
    original = MockProvider.complete

    def capture(self, operation, context):
        contexts.append(context)
        return original(self, operation, context)

    monkeypatch.setattr(MockProvider, "complete", capture)
    h = Harness.initialize(tmp_path, replace(task, max_iterations=2))
    with pytest.raises(FileExistsError):
        Harness.initialize(tmp_path, task)
    with pytest.raises(ValueError):
        h.run("run")
    assert h.run("baseline")["status"] == "READY"
    assert h.run("run")["champion"] == 1
    h.pause()
    with pytest.raises(ValueError):
        h.run("run")
    h.run("resume")
    state = h.run("run", 50)
    assert state["status"] == "COMPLETED" and state["reason"] == "iterations"
    assert state["champion"] == 1 and state["calls"] == 4
    assert state["baseline"] == "demo-0000"
    baseline, promoted, rejected = history(h)
    assert [r["primary_metric"] for r in history(h)] == [0.25, 0.75, 0.5]
    assert [r["promotion_status"] for r in history(h)] == ["BASELINE", "PROMOTED", "REJECTED"]
    assert rejected["parent_experiment_id"] == promoted["experiment_id"]
    assert promoted["parent_commit"] == baseline["git_commit"]
    assert "+STEP_SIZE = 0.75" in promoted["code_diff"]
    assert promoted["changed_files"] == ["model.py"]
    assert len({r["source"] for r in history(h)}) == 3
    assert (Path(baseline["source"]) / "model.py").read_bytes() == (
        Path(task.source_dir) / "model.py").read_bytes()
    assert "STEP_SIZE = 0.75" in (Path(promoted["source"]) / "model.py").read_text()
    assert json.loads((h.root / "champion.json").read_text()) == promoted
    for r in history(h):
        assert r["reflection"] and r["execution_status"] == "SUCCESS"
        expected = ["verify", "train", "evaluate"]
        if r["iteration"] != 2:
            expected += ["train", "evaluate"]
        assert [j["stage"] for j in r["attempts"]] == expected
        assert json.loads((h.root / r["experiment_id"] / "record.json").read_text()) == r
        assert all(Path(p).exists() for p in r["artifact_paths"])
        assert Path(r["checkpoint"]).is_file()
        train_request = (Path(r["attempts"][1]["directory"]) / "request.json").read_text()
        assert "validation_path" not in train_request
    assert "REJECTED" in (h.root / "report.md").read_text(encoding="utf-8")
    assert len(contexts) == 4 and contexts[2]["recent"][-1]["iteration"] == 1
    assert "validation_path" not in str(contexts) and "checkpoint" not in str(contexts)
    for path in h.root.rglob("*"):
        if path.is_file():
            assert key.encode() not in path.read_bytes()
    parent = subprocess.check_output(["git", "--git-dir", str(h.root / "versions.git"),
                                      "rev-parse", rejected["git_commit"] + "^"], text=True)
    assert parent.strip() == promoted["git_commit"]


def test_kill_cli_during_training_and_resume(tmp_path, task):
    h = Harness.initialize(tmp_path, replace(task, training_config={"steps": 1, "sleep": 1.5}))
    h.run("baseline")
    command = [sys.executable, "-B", str(REPO / "mle.py"), "--root", str(tmp_path)]
    process = subprocess.Popen([*command, "step", "demo"])
    try:
        deadline = time.monotonic() + 25
        while not list((h.root / "demo-0001").glob("train-*/pid")):
            assert time.monotonic() < deadline and process.poll() is None
            time.sleep(0.02)
        with pytest.raises(Timeout):
            Harness(h.root).run("run")
        process.kill()
        process.wait(timeout=10)
        assert history(h)[1]["phase"] == "TRAINING"
    finally:
        if process.poll() is None:
            process.kill()
            process.wait()
    state = json.loads(subprocess.check_output([*command, "resume", "demo"], timeout=40))
    assert state["champion"] == 1 and state["calls"] == 2
    rows = history(h)
    assert len(list((h.root / "demo-0001").glob("train-*/receipt.json"))) == 2
    assert [j["seed"] for j in rows[1]["attempts"] if j["stage"] == "train"] == [42, 43]
    assert state["seconds"] == pytest.approx(sum(j["seconds"] for r in rows for j in r["attempts"]))
    assert h.run("resume")["seconds"] == state["seconds"]
    assert len(history(h)) == 2


def test_crash_after_promotion(tmp_path, task, monkeypatch):
    h = Harness.initialize(tmp_path, task)
    h.run("baseline")
    advance = ExperimentManager.advance

    def crash(self, r):
        if r["phase"] == "PROMOTED":
            raise KeyboardInterrupt()
        advance(self, r)

    monkeypatch.setattr(ExperimentManager, "advance", crash)
    with pytest.raises(KeyboardInterrupt):
        h.run("run")
    monkeypatch.setattr(ExperimentManager, "advance", advance)
    assert Harness(h.root).run("resume")["champion"] == 1
    db = Store(h.root)
    assert db.db.execute("SELECT count(*) FROM events WHERE phase='PROMOTED' AND action='transition'"
                         " AND experiment='demo-0001'").fetchone()[0] == 1
    db.db.close()


def test_worker_timeout(tmp_path, task):
    t = replace(task, experiment_timeout=0.6, training_config={"sleep": 3, "steps": 1})
    h = Harness.initialize(tmp_path, t)
    s = h.run("baseline")
    r = history(h)[0]
    assert s["status"] == "FAILED" and s["champion"] is None
    assert r["failed_stage"] == "TRAINING" and r["attempts"][-1]["status"] == "TIMEOUT"
    assert s["seconds"] >= 0.6


def test_llm_budget_and_seeds(tmp_path, task):
    h = Harness.initialize(tmp_path, replace(task, llm_call_budget=2, random_seeds=[1, 2],
                                             min_seed_wins=2))
    h.run("baseline")
    state = h.run("run", 100)
    assert state["reason"] == "calls" and state["calls"] == 2 and state["iterations"] == 1
    assert history(h)[1]["seed_wins"] == 2


def test_campaign_budget_exhaustion(tmp_path, task):
    h = Harness.initialize(tmp_path, replace(task, gpu_budget={"experiment_seconds": 5,
                                                               "campaign_seconds": 0.01}))
    s = h.run("baseline")
    assert s["status"] == "FAILED" and s["champion"] is None
    assert s["seconds"] == 0 and history(h)[0]["attempts"] == []
    assert history(h)[0]["failure_type"] == "RESOURCE_FAILURE"


def test_budget_bounds_and_overrun(task):
    b = BudgetManager(task, dict(iterations=0, seconds=238, calls=0))
    r = dict(gpu_seconds=59, trials=[])
    assert b.reserve(r, "train", ".")["limit"] == 1
    b.settle(r, 2.1)
    assert b.remaining()["seconds"] < 0
    with pytest.raises(ValueError):
        b.reserve(r, "train", ".")


def test_insufficient_calls_for_entire_round(tmp_path, task):
    h = Harness.initialize(tmp_path, replace(task, llm_call_budget=1))
    s = h.run("baseline")
    assert s["champion"] == 0 and s["reason"] == "calls"
    assert h.run("run")["calls"] == 0 and len(history(h)) == 1


def test_lost_supervisor_accounts_unknown_reservation(tmp_path, task, monkeypatch):
    h = Harness.initialize(tmp_path, task)
    h.run("baseline")
    from mle_rec.adapters import MockAdapter

    original = MockAdapter.train

    def lost_supervisor(self, job, record):
        directory = Path(job["directory"])
        directory.mkdir()
        (directory / "started").touch()
        raise KeyboardInterrupt()

    monkeypatch.setattr(MockAdapter, "train", lost_supervisor)
    with pytest.raises(KeyboardInterrupt):
        h.run("run")
    monkeypatch.setattr(MockAdapter, "train", original)
    s = h.run("resume")
    assert s["champion"] == 0 and s["reason"] == "worker interrupted"
    r = history(h)[1]
    assert r["execution_status"] == "FAILED"
    assert r["attempts"][-1]["estimated"] and r["gpu_seconds"] >= task.experiment_timeout


def test_retry_then_promote(tmp_path, task, monkeypatch):
    h = Harness.initialize(tmp_path, task)
    h.run("baseline")
    original = MockProvider.complete

    def retry(self, operation, context):
        result = original(self, operation, context)
        if operation == "plan" and not context["previous_problem"]:
            result["change"]["value"] = 0.25  # invalid no-op, repairable
        return result

    monkeypatch.setattr(MockProvider, "complete", retry)
    s = h.run("run")
    assert s["calls"] == 3 and s["champion"] == 1
    assert history(h)[1]["repairs"] == 1


def test_resource_limits(task):
    t = replace(task, peak_gpu_limit_mb=10, max_parameters=5)
    for memory, parameters in [(11, 5), (10, 6)]:
        with pytest.raises(ValueError):
            PromotionPolicy(t).check_resources(dict(gpu_seconds=0, peak_gpu_memory=memory,
                                                   parameters=parameters))


def test_unsafe_change_is_protocol_violation(tmp_path, task, monkeypatch):
    h = Harness.initialize(tmp_path, task)
    h.run("baseline")
    original = MockProvider.complete

    def forbidden(self, kind, context):
        result = original(self, kind, context)
        if kind == "plan":
            result["change"]["file"] = "../validate.py"
        return result

    monkeypatch.setattr(MockProvider, "complete", forbidden)
    s = h.run("run", 3)
    assert s["champion"] == 0 and s["reason"] == "protocol violation"
    r = history(h)[1]
    assert r["repairs"] == 0 and r["attempts"] == [] and r["execution_status"] == "FAILED"
    assert r["security_event"]["check"] == "allowed_modifications"


def test_evaluator_change_blocks_promotion(tmp_path, task):
    script = tmp_path / "evaluator.py"
    script.write_bytes(Path(task.evaluation_entrypoint).read_bytes())
    h = Harness.initialize(tmp_path, replace(task, evaluation_entrypoint=str(script)))
    h.run("baseline")
    script.write_text("raise RuntimeError()")
    s = h.run("run", 2)
    assert s["champion"] == 0 and history(h)[1]["execution_status"] == "FAILED"


@pytest.mark.parametrize("override", [
    dict(metric_direction="other"), dict(random_seeds=[]), dict(max_iterations=-1),
    dict(random_seeds=[1, 1]), dict(protected_files=["MODEL.py"]), dict(min_seed_wins=3),
    dict(allowed_modifications={"../model.py": ["X"]}), dict(experiment_timeout=float("nan")),
    dict(training_config={"api_key": "forbidden"}), dict(max_repairs=-1),
])
def test_task_validation(task, override):
    with pytest.raises(ValueError):
        replace(task, **override)


def test_numeric_only_edits():
    assert edit(b"X: float = 2.5\n", "X", 0.75) == b"X: float = 0.75\n"
    for bad in (float("nan"), "import os", None, True, 2.5):
        with pytest.raises(ValueError):
            edit(b"X = 2.5", "X", bad)


def test_policy_minimize_and_threshold(task):
    policy = PromotionPolicy(replace(task, metric_direction="minimize", random_seeds=[42]))
    def row(score):
        return dict(protocol_hash="fixed", gpu_seconds=0, execution_status="SUCCESS",
                    parent_experiment_id="p", experiment_id="p",
                    trials=[dict(seed=42, metrics=dict(mock_score=score, mock_error=0))])
    assert policy.decide(row(0.5), row(0.7))[0] == "PROMOTED"
    for value in (0.695, 0.7, 0.9):
        assert policy.decide(row(value), row(0.7))[0] == "REJECTED"
    with pytest.raises(ValueError):
        policy.decide(row(0.5), dict(row(0.7), protocol_hash="different"))
    with pytest.raises(ValueError):
        policy.decide(dict(row(0.5), gpu_seconds=61), row(0.7))


@pytest.mark.parametrize("metrics", [dict(mock_score=0), dict(mock_score=0, mock_error=1, test=3),
                                     dict(mock_score=float("inf"), mock_error=1)])
def test_validation_metric_contract(task, metrics):
    with pytest.raises(ValueError):
        EvaluationAdapter(task).metrics({"metrics": metrics})
