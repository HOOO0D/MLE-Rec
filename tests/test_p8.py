"""P8 offline demonstrations. Neither the scalar fixture nor its proxy measures research quality."""
from dataclasses import replace
from io import BytesIO
from pathlib import Path
from unittest.mock import patch

import pytest

from acceptance.p8_fidelity import Estimate, observe, pair
from mle_rec.adapters import MockAdapter
from mle_rec.agent import OpenAICompatible, ResearchAgent
from mle_rec.schemas import TaskSpec, dump
from mle_rec.study_runner import directory, freeze, history, read, run_cell, seal


@pytest.fixture
def task():
    base = TaskSpec.load(Path(__file__).resolve().parents[1]/"configs/tasks/mock.yaml")
    return replace(base, max_iterations=1, context_mode="ENHANCED_CONTEXT")


def test_selector_controls(task, tmp_path, monkeypatch):
    monkeypatch.setenv("MLE_REC_ENDPOINT", "https://fixture.invalid/v1/chat/completions")
    monkeypatch.setenv("MLE_REC_MODEL", "offline")
    monkeypatch.setenv("MLE_REC_API_KEY", "offline-canary-p8")
    monkeypatch.setenv("MLE_REC_INPUT_USD_PER_MILLION", "")
    monkeypatch.setenv("MLE_REC_OUTPUT_USD_PER_MILLION", "")
    root = tmp_path/"study"
    batch = freeze(root, task, ["G0", "G1", "G2", "G3", "G4"], [17])
    results = {}
    for cell in batch["cells"]:
        state = run_cell(root, cell["id"])
        folder = directory(root, cell)/cell["id"]
        base, row = history(folder)
        settings = read(folder/"task.resolved.json")
        assert settings.pop("campaign_id") == cell["id"]
        assert not state["calls"] and state["iterations"] == 1
        assert row["parent_commit"] == base["git_commit"]
        assert row["change"] in row["injection"]["legal_changes"]
        assert row["local_operations"] == ["plan_enhanced", "reflect_enhanced"]
        assert row["structured_reflection"] and row["new_memory_items"]["episode"] == row["experiment_id"]
        assert all(row["verification"][g]["status"] == "PASS" for g in ("G0", "G1", "G2"))
        assert bool(row["injection"]["skills"]) == batch["groups"][cell["group"]]["static"]
        assert bool(row["injection"]["recent"]) == batch["groups"][cell["group"]]["memory"]
        if cell["group"] != "G0":
            # Replay the exact bounded views through the LLM connector with intercepted HTTP.
            path = folder/row["experiment_id"]
            view = read(path/row["research_contexts"][0]["file"])
            feedback = read(path/"reflection_context_0.json")
            provider = OpenAICompatible()
            provider.sampling = batch["sampling"]
            agent = ResearchAgent(provider)
            with patch("mle_rec.agent.urllib.request.build_opener") as opener:
                requests = opener.return_value.open
                requests.side_effect = [
                    BytesIO(dump({"choices": [{"message": {"content": dump(reply)}}]}).encode())
                    for reply in (row["structured_proposal"], row["structured_reflection"])]
                assert agent.propose_structured(task, view)["change"] == row["change"]
                assert agent.reflect_structured(feedback) == row["structured_reflection"]
                assert requests.call_count == 2
        common = (settings, base["manifest"], base["primary_metric"], row["injection"]["legal_changes"],
                  state["campaign"]["verification_policy"], state["campaign"]["promotion_policy"])
        results[cell["group"]] = (dump(common), row["change"])
    assert len({common for common, _ in results.values()}) == 1
    assert results["G0"][1] != results["G1"][1]
    seal(root)
    with pytest.raises(ValueError, match="sealed"):
        run_cell(root, "G0_17", resume=True)


def test_optional_proxy_join_and_disabled_parity(task, tmp_path, monkeypatch):
    original = MockAdapter.train
    observed = {}
    calls = []

    def stub(candidate):
        calls.append(candidate["experiment_id"])
        candidate["change"]["value"] = -1  # only a copy reaches the callback
        return Estimate("fixture", 1.0, epochs=1, checkpoint_sha256="a"*64, diagnostics={"fixture": True})

    def train(adapter, job, row):
        if row["iteration"] and not row["trials"]:
            observation = observe(row, stub if enabled else None)
            if enabled:
                observed[row["experiment_id"]] = observation
            else:
                assert observation is None
        return original(adapter, job, row)

    monkeypatch.setattr(MockAdapter, "train", train)
    decisions = {}
    for enabled in (False, True):
        root = tmp_path/str(enabled)
        cells = freeze(root, task, ["G0", "G1"], [17])["cells"]
        for cell in cells:
            state = run_cell(root, cell["id"])
            _, row = history(directory(root, cell)/cell["id"])
            key = row["experiment_id"]
            result = (state["champion"], row["promotion_status"], row["change"],
                      [x["metrics"] for x in row["trials"]])
            if not enabled:
                assert calls == []
                decisions[key] = result
                continue
            assert result == decisions[key] and calls.count(key) == 1
            assert "fidelity" not in row and row["change"]["value"] != -1
            record = pair(observed[key], task, row)
            path = root/(key+".json")
            path.write_text(dump(record), encoding="utf-8")
            data = read(path)
            f = data["fidelity"]
            assert f["proxy_cost"] >= 0 and data["full_worker_seconds"] == row["gpu_seconds"] > 0
            assert data["partial"]["epochs"] == 1 and f["proxy_prediction"] == 1
            if cell["group"] == "G0":
                assert f["calibration_status"] == "PAIRED" and state["champion"] == 1
                assert f["full_evaluation_result"] == row["primary_metric"] < 1
            else:
                assert f["calibration_status"] == "INCOMPLETE" and state["champion"] == 0
                assert f["full_evaluation_result"] is None
            for change in (dict(protocol_hash="changed"), dict(git_commit="changed"), dict(phase="TRAIN")):
                with pytest.raises(ValueError, match="different or unfinished"):
                    pair(observed[key], task, dict(row, **change))
            with pytest.raises(ValueError, match="untrained"):
                observe(row, stub)


def test_p7_acceptance_rejects_overlap_and_unregistered_arms(tmp_path):
    pytest.importorskip("torch")
    from acceptance.p8_campaign import freeze as freeze_p7

    public = tmp_path/"public"
    args = (tmp_path/"run", public/"task.yaml", public/"commitment.json")
    with pytest.raises(ValueError, match="overlapping"):
        freeze_p7(*args, "G0")
    with pytest.raises(ValueError, match="control"):
        freeze_p7(*args, "G6")
    assert not args[0].exists()
