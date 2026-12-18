"""P6.9 offline checks. All campaigns and inputs are temporary."""
from dataclasses import asdict, replace
from pathlib import Path

import pytest

from acceptance.pipeline_replay import replay_proposal
from mle_rec.ablation import LocalPolicy
from mle_rec.agent import OpenAICompatible
from mle_rec.campaign import FidelityObservation
from mle_rec.policy import PromotionPolicy
from mle_rec.schemas import TaskSpec, fingerprint
from mle_rec.study_runner import directory, freeze, history, read, run_cell


@pytest.fixture
def task():
    base = TaskSpec.load(Path(__file__).resolve().parents[1] / "configs/tasks/mock.yaml")
    return replace(base, max_iterations=3, context_mode="ENHANCED_CONTEXT")


def test_replay_visible_memory_and_candidate_selection(tmp_path, task):
    root = tmp_path / "batch"
    cell, = freeze(root, task, ["G2"], [17])["cells"]
    state = run_cell(root, cell["id"])
    assert state["campaign"]["verification_policy"]["proxy"] == "DISABLED"
    folder = directory(root, cell) / cell["id"]
    row = history(folder)[3]
    receipt = row["research_contexts"][0]
    path = folder / row["experiment_id"] / receipt["file"]
    assert fingerprint(path) == receipt["sha256"]
    view = read(path)
    refs = view["retrieved_memory"]["experiments"]
    assert len(refs) == 2

    class ChooseByReference(LocalPolicy):
        def complete(self, operation, context):
            visible = context["retrieved_memory"].get("experiments", [])
            self.draw = int(bool(visible and visible[0]["id"] == refs[1]["id"]))
            return super().complete(operation, context)

    policy = ChooseByReference(dict(policy="agent"))
    menu = view["legal_changes"]
    assert replay_proposal(task, view, policy)["change"] == menu[0]
    assert replay_proposal(task, view, policy, rank=lambda items: [1, 0])["change"] == menu[1]
    assert replay_proposal(task, view, policy, rank=lambda items: [])["change"] == menu[0]
    for order in ([0, 0], [-1], [2], [False]):
        with pytest.raises(ValueError, match="reference selection"):
            replay_proposal(task, view, policy, rank=lambda items: order)

    class ChangeMenu(LocalPolicy):
        def complete(self, operation, context):
            context["legal_changes"][0]["value"] = 0.123
            return super().complete(operation, context)

    with pytest.raises(ValueError, match="outside registered"):
        replay_proposal(task, view, ChangeMenu(dict(policy="agent")))
    with pytest.raises(ValueError, match="offline"):
        replay_proposal(task, view, OpenAICompatible())
    assert view == read(path)


def test_proxy_cannot_supply_a_missing_trial(task):
    observation = FidelityObservation(fidelity_level="PROXY", proxy_metric="mock_score",
                                      proxy_cost=0.01, proxy_prediction=1.0)
    policy = PromotionPolicy(task)

    def trials(score):
        return [dict(seed=s, metrics=dict(mock_score=score, mock_error=1-score))
                for s in task.random_seeds]

    parent = dict(experiment_id="base", protocol_hash="same", trials=trials(0.5))
    row = dict(execution_status="SUCCESS", gpu_seconds=0, trials=trials(0.7)[:1],
               protocol_hash="same", parent_experiment_id="base", fidelity=asdict(observation))
    with pytest.raises(ValueError, match="incomplete trials"):
        policy.decide(row, parent)
    row["trials"] = trials(0.4)
    assert policy.decide(row, parent)[0] == "REJECTED"
    assert row["primary_metric"] == 0.4
