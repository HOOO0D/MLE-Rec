"""Recommendation menus and immutable experiment profiles."""
from pathlib import Path
from types import SimpleNamespace

import pytest

from mle_rec import ablation, sampling
from mle_rec.experiment import jobs
from mle_rec.experiment.config import read_config
from mle_rec.experiment.recommendation.interventions import space


ROOT = Path(__file__).resolve().parents[1]


def test_original_menu_and_frozen_identity():
    assert ablation.transition is space.transition and ablation.registry is space.registry
    table = space.registry()
    assert len(table) == 12
    assert [space.choice_id(change) for change in table] == list(range(1, 13))
    assert [x["value"] for x in table] == [-1., 0., .5, 1., 16, 32, 64, 96, .01, .03, .05, .1]
    assert set(space.design_rules()) == {"score", "REGULARIZATION", "LOSS"}
    with pytest.raises(ValueError):
        space.choice_id(dict(table[1], value=False))
    with pytest.raises(ValueError):
        space.choice_id(dict(table[4], value=16.0))
    assert space.targets()[(sampling.FILE, sampling.VARIABLE)] == sampling.DOMAIN


@pytest.mark.parametrize("adapter", ["torch", "mock"])
@pytest.mark.parametrize("stage,split", [("evaluate", "search"), ("confirm", "confirm"), ("train", None)])
def test_single_job_input(stage, split, adapter):
    task = SimpleNamespace(adapter=adapter, collect_diagnostics=False, evaluation_entrypoint="evaluation",
                           protocol={"validation_users": 1, "confirmation_users": 2}, validation_path="search",
                           confirmation_path="confirm", dataset_path="training")
    req = {}
    jobs.bind(req, task, SimpleNamespace(sampling=False, generated=False),
              dict(stage=stage), {}, "checkpoint" if split else None)
    if split is None:
        assert req == {"dataset_path": "training"}
    else:
        assert req["validation_path"] == split and "dataset_path" not in req
        assert req["protocol"]["validation_users"] == (2 if stage == "confirm" else 1)
    assert task.protocol["validation_users"] == 1


def test_same_baseline_and_budget_for_memory_arms():
    folder = ROOT / "configs/experiments"
    records = [read_config(folder / (n + ".yaml")) for n in
               ("no_memory", "passive_memory", "related_memory", "active_memory")]
    for c in records:
        del c["experiment"]["name"], c["memory"], c["tools"]["history"]
    assert all(c == records[0] for c in records)
