"""Memory, crash consistency, lifecycle and serial validation acceptance."""
import json
import sqlite3
from contextlib import closing
from dataclasses import replace
from pathlib import Path

import pytest

from mle_rec.agent import MockProvider
from mle_rec.harness import Harness
from mle_rec.memory import Memory, scope_of, size
from mle_rec.schemas import TaskSpec
from mle_rec.storage import Store
from mle_rec.study import passes, validate

CONFIG = Path(__file__).resolve().parents[1] / "configs/tasks"


@pytest.fixture
def task():
    return TaskSpec.load(CONFIG / "mock.yaml")


@pytest.fixture
def memory(tmp_path):
    with closing(sqlite3.connect(":memory:")) as db:
        yield Memory(tmp_path, db)


def test_atomic_recovery(task, tmp_path, memory, monkeypatch):
    h = Harness.initialize(tmp_path, task)
    real = Memory.archive

    def crash(self, *args):
        real(self, *args)
        raise sqlite3.OperationalError("simulated interrupted commit")

    monkeypatch.setattr(Memory, "archive", crash)
    with pytest.raises(sqlite3.OperationalError):
        h.run("baseline")
    db = Store(h.root)
    assert db.get(0)["phase"] == "MEMORY_UPDATE"
    db.db.close()
    assert memory.db.execute("SELECT count(*) FROM mem.episodes").fetchone()[0] == 0
    monkeypatch.setattr(Memory, "archive", real)
    assert Harness(h.root).run("resume")["status"] == "READY"
    Harness(h.root).run("resume")
    row = memory.episode("demo-0000")
    assert row["OBSERVED_FACT"]["primary_metric"] == 0.25
    assert memory.db.execute("SELECT count(*) FROM mem.episodes").fetchone()[0] == 1


def test_retrieval_and_lifecycle(task, tmp_path, memory, monkeypatch):
    task = replace(task, max_iterations=5)
    h = Harness.initialize(tmp_path, task)
    h.run("baseline")
    h.run("run", 1)
    assert not memory.skills.list()
    state = h.run("run", 4)
    scope = scope_of(task, state)
    row = memory.episode("demo-0002")
    facts = row["OBSERVED_FACT"]
    assert facts["trials"][0]["metrics"]["mock_score"] == 0.5
    assert facts["verification"]["G3"]["status"] == "FAIL"
    assert "hypothesis" not in facts and "reflection" not in facts
    assert row["HYPOTHESIS"]["hypothesis"] and row["INTERPRETATION"]["reflection"]
    assert facts["code_diff"] and Path(facts["checkpoint"]).exists()
    assert memory.episode("demo-0003")["OBSERVED_FACT"]["duplicate"]["status"] == "EXACT"
    assert json.loads(memory.db.execute("SELECT triggers FROM mem.distillations WHERE episode=?",
                                        ("demo-0005",)).fetchone()[0]).count("PERIODIC") == 1
    failure = json.loads(memory.db.execute("SELECT data FROM mem.failures WHERE episode=?",
                                           ("demo-0002",)).fetchone()[0])
    assert failure["failed_modification"]["value"] == 0.5 and failure["scope"]["dataset"] == "none"
    assert failure["supporting_evidence"]["gate_id"] == "G3"
    with memory.db:
        memory.external.register("PAPER", "fixture:local", "local abstract", "scalar")
    same = replace(task, campaign_id="subsequent")
    context = memory.retrieve(same, state, "scalar")
    assert not context["skills"] and context["semantic"] and context["failures"]
    assert context["external"][0]["citation"] == "fixture:local"
    assert context["experiments"][0]["applicability"] == "SAME_SCOPE"
    assert "checkpoint" not in str(context) and "validation_path" not in str(context)
    tiny = memory.retrieve(replace(task, memory_context_bytes=512), state, "error")
    assert size(tiny) <= 512
    cross = memory.retrieve(replace(same, backbone_name="alternative"), state, "step")
    assert not cross["failures"] and not cross["skills"]
    assert cross["experiments"] and all(p["applicability"] == "CROSS_BACKBONE_REFERENCE"
                                       for p in cross["experiments"])
    assert not memory.retrieve(replace(same, dataset_name="other"), state, "scalar")["failures"]
    lib = memory.skills
    by_type = {s["category"]: s for s in lib.list(scope)}
    assert {"DIAGNOSIS", "REFLECTION", "EXPERIMENT_DESIGN"} <= set(by_type)
    sid = by_type["EXPERIMENT_DESIGN"]["skill_id"]
    with pytest.raises(ValueError, match="independent validation"):
        lib.activate(sid, 1)
    study = TaskSpec.load(CONFIG / "skill-study.yaml")
    with pytest.raises(ValueError, match="scope"):
        validate(tmp_path, memory, sid, 1, replace(study, dataset_name="other"))

    original = MockProvider.complete

    def exploration(self, kind, ctx):
        # A deliberately repetitive fixture. No access to arm IDs or scores.
        response = original(self, kind, ctx)
        if kind == "plan":
            value = 0.125
            if ctx["skills"] and ctx["failures"] and ctx["structure"]["model.py"]["editable"]["STEP_SIZE"] < 0.5:
                value = 0.75
            response.update(hypothesis=f"Step {value} could improve mock_score",
                            modification_summary=f"Try {value}")
            response["change"]["value"] = value
        return response

    monkeypatch.setattr(MockProvider, "complete", exploration)
    report = validate(tmp_path, memory, sid, 1, study)
    assert report["decision"] == "VALIDATED" and report["held_out_seeds"]
    assert report["arms"]["A"]["net_validation_gain"] == 0
    assert report["arms"]["B"]["net_validation_gain"] > 0
    assert len(report["arms"]["A"]["experiments"]) == 3
    assert report["arms"]["A"]["provider_calls"] == report["arms"]["B"]["provider_calls"]
    assert not memory.retrieve(same, state, "scalar")["skills"]
    with memory.db:
        active = lib.activate(sid, 1)
        revised = lib.revise(sid, 1, "Compare evidence across untried values first.")
        assert revised["validation_status"] == "PROPOSED"
        lib.organize(sid, 2)
    assert lib.get(sid, 1) == active
    with pytest.raises(ValueError):
        lib.activate(sid, 2)
    with closing(sqlite3.connect(":memory:")) as db:
        restored = Memory(tmp_path, db)
        assert restored.episode("demo-0002") == row
        assert restored.skills.get(sid, 2)["validation_status"] == "CANDIDATE"
        assert restored.retrieve(same, state, "scalar")["skills"][0]["version"] == 1
        h2 = Harness.initialize(tmp_path, same)
        h2.run("baseline")
        h2.run("run", 2)
        followup = restored.episode("subsequent-0002")["OBSERVED_FACT"]
        assert [sid, 1] in followup["skills_used"] and followup["failure_type"]
        with db:
            updated = restored.skills.counter(sid, 1, "subsequent-0002")
            assert updated["confidence"] < active["confidence"]
            restored.skills.deprecate(sid, 1)
        assert not restored.retrieve(same, state, "scalar")["skills"]


def test_rejected_and_evidence_integrity(tmp_path, task, memory):
    h = Harness.initialize(tmp_path, task)
    h.run("baseline")
    state = h.run("run", 3)
    skill = next(s for s in memory.skills.list() if s["category"] == "DIAGNOSIS")
    sid = skill["skill_id"]
    result = validate(tmp_path, memory, sid, 1, TaskSpec.load(CONFIG / "skill-study.yaml"))
    assert result["decision"] == "REJECTED"
    assert memory.skills.get(sid, 1)["validation_status"] == "DEPRECATED"
    assert len(memory.skills.get(sid, 1)["counter_evidence"]) == 1
    with pytest.raises(ValueError):
        memory.skills.activate(sid, 1)
    subject = dict(backbone=task.backbone_name, dataset=task.dataset_name, task=task.task_type)
    with memory.db:
        draft = memory.skills.propose(scope_of(task, state), subject, "RESEARCH",
                                      ["demo-0001", "demo-0001"], "single example")
    with pytest.raises(ValueError, match="two distinct"):
        memory.skills.organize(draft["skill_id"], 1)
    p = memory.episode("demo-0001")["OBSERVED_FACT"]
    record = dict(change=dict(file="model.py", variable="STEP_SIZE", value=0.51),
                  hypothesis="A step of 0.51 may reduce scalar validation error.")
    assert memory.match(task, scope_of(task, state), p, record)["status"] == "SIMILAR"


def test_no_timing_only_pass():
    arm = dict(net_validation_gain=0.25, experiment_success_rate=0.5, execution_success_rate=1,
               duplicate_experiment_rate=0, hypothesis_quality=0.8, improvement_per_gpu_hour=1)
    assert not passes(arm, dict(arm, improvement_per_gpu_hour=100))
    assert not passes(arm, dict(arm, net_validation_gain=1, experiment_success_rate=1,
                                duplicate_experiment_rate=0.5))


def test_readonly_retry_does_not_replay_workers(tmp_path, task, memory, monkeypatch):
    h = Harness.initialize(tmp_path, task)
    real = Memory.archive
    writes = []

    def readonly_once(self, t, s, record):
        real(self, t, s, record)
        writes.append(record["git_commit"])
        if len(writes) == 1:
            error = sqlite3.OperationalError("transient readonly")
            error.sqlite_errorcode = sqlite3.SQLITE_READONLY
            raise error

    monkeypatch.setattr(Memory, "archive", readonly_once)
    state = h.run("baseline")
    assert state["status"] == "READY" and len(writes) == 2 and len(set(writes)) == 1
    assert memory.db.execute("SELECT count(*) FROM mem.episodes").fetchone()[0] == 1
    assert len(list(h.root.glob("demo-0000/train-*/receipt.json"))) == 2
