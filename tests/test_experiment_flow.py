"""Exercises the same StudyRunner CLI and frozen batch checks used in production."""
from pathlib import Path
import sys

import pytest

import study_runner as cli
from acceptance.p17_sampler import fixture
from mle_rec import deepseek, live_protocol
from mle_rec.experiment.config import read_config
from mle_rec.skills import digest
from mle_rec.study_runner import checkpoint, load, history, read


CONFIGS = Path(__file__).resolve().parents[1] / "configs/experiments"


def invoke(monkeypatch, root, *args):
    monkeypatch.setattr(sys, "argv", ["study_runner.py", "--root", str(root), *map(str, args)])
    cli.main()


def freeze(tmp_path, monkeypatch, name):
    fixture(tmp_path)
    root, public = tmp_path / "batch", tmp_path / "public"
    invoke(monkeypatch, root, "freeze", public / "task.json", "--experiment", CONFIGS / (name + ".yaml"),
           "--commitment", public / "commitment.json", "--simulate")
    return root


@pytest.mark.parametrize("name,condition,learn", [
    ("no_memory", "M0", False), ("passive_memory", "M0", False),
    ("related_memory", "M1", False), ("active_memory", "M2", False),
    ("memory_with_skill", None, True),
])
def test_configured_freeze(tmp_path, monkeypatch, name, condition, learn):
    root = freeze(tmp_path, monkeypatch, name)
    spec, task = load(root)
    cfg = read_config(CONFIGS / (name + ".yaml"))
    lock = read(root / "experiment.lock.json")
    assert lock == dict(experiment=cfg, experiment_sha256=digest(cfg), batch_sha256=digest(spec))
    rt = spec["runtime"]
    assert rt["live"] is False and rt.get("memory_condition") == condition
    assert rt.get("history_disabled", False) == (name == "no_memory")
    assert ("decision_protocol" in rt) == learn
    t, _, campaign, _ = live_protocol.resolve(spec, task, spec["cells"][0])
    assert campaign.api_retries == campaign.invalid_retries == 0
    assert (campaign.skill_mode == "LEARNED_V1") == learn
    assert t.llm_call_budget == (37 if learn else 36)
    assert (root / "frozen-code/benchmarks/recommendation/interventions/space.py").is_file()
    assert not (root / "arms").exists()


def test_lock_and_budget_drift(tmp_path, monkeypatch):
    root = freeze(tmp_path, monkeypatch, "active_memory")
    spec, task = load(root)
    spec["experiment"]["budget"]["auto_retry"] = 1
    with pytest.raises(ValueError):
        live_protocol.resolve(spec, task, spec["cells"][0])
    (root / "experiment.lock.json").write_text("{}", encoding="utf-8")
    with pytest.raises(ValueError, match="lock drift"):
        load(root)


@pytest.mark.parametrize("name", ["no_memory", "passive_memory", "memory_with_skill"])
def test_configured_cycle(tmp_path, monkeypatch, name):
    from acceptance.simulated_transport import DesignWire, Wire, act

    class Abstain(Wire):
        def decide(self, view):
            assert view["operation"] == "research_action_enhanced"
            assert not set(view["tools"]) & {"memory", "skills", "history", "recall"}
            assert not any(view["retrieved_memory"].values())
            n = len(self.calls) - 1 if name == "passive_memory" else 0
            assert len(view["history_directory"]) == n
            assert ("previous" in view) == ("EV:previous" in view["action_index"].values()) == bool(n)
            return act("abstain", "No supported new contrast in the available evidence.", {})

    root = freeze(tmp_path, monkeypatch, name)
    cell = "LIVE-C_17"
    wire = (DesignWire if name == "memory_with_skill" else Abstain)("LIVE-C")
    with deepseek.simulated(wire):
        invoke(monkeypatch, root, "run", cell, "--simulate", "--baseline-only")
        assert not wire.calls
        invoke(monkeypatch, root, "run", cell, "--simulate", "--resume")
    folder = root / "arms" / cell / cell
    rows = history(folder)
    assert all(row["phase"] == "COMPLETED" for row in rows)
    if name == "memory_with_skill":
        assert len(rows) == 7 and len(wire.calls) == 30
    else:
        # Three uninformative abstentions must still stop an otherwise six-round study.
        assert checkpoint(folder)["reason"] == "CONSECUTIVE_UNINFORMATIVE"
        assert len(rows) == 4 and len(wire.calls) == 3
        assert all(row["actions"][-1]["status"] == "ABSTAINED" for row in rows[1:])
    invoke(monkeypatch, root, "seal")
    invoke(monkeypatch, root, "report", "--output", tmp_path / "report")
    report, = read(tmp_path / "report/development.json")["campaigns"]
    assert report["synthetic"] and not report["budget"]["blocked"]
