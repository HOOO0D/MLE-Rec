"""Optional CPU plumbing check. No dataset, recommender, network or external provider."""
from dataclasses import replace
from pathlib import Path

import pytest

from mle_rec.harness import Harness
from mle_rec.schemas import TaskSpec
from mle_rec.storage import Store


def test_cpu_checkpoint_roundtrip(tmp_path, monkeypatch):
    pytest.importorskip("torch")
    monkeypatch.setenv("CUDA_VISIBLE_DEVICES", "-1")
    model_factory = """
import torch

def build_model(source, config):
    assert (source / "model.py").is_file()
    return torch.nn.Linear(1, 1, bias=False)
"""
    trainer = tmp_path / "train.py"
    trainer.write_text(model_factory + """
def verification_batch(config, seed):
    return dict(args=[torch.ones(2, 1)], target=torch.ones(2, 1),
                input_shapes=[[2, 1]], output_shape=[2, 1])

def compute_loss(output, batch, config):
    return torch.nn.functional.mse_loss(output, batch["target"])

def smoke_test(model, config):
    assert model.training

def train(model, path, config, seed):
    assert path.name == "train.marker"
    with torch.no_grad():
        model.weight.zero_()
    opt = torch.optim.SGD(model.parameters(), lr=0.5)
    (model.weight - 1).square().sum().backward()
    opt.step()
""")
    evaluator = tmp_path / "validate.py"
    evaluator.write_text(model_factory + """
def evaluate(model, path, protocol, seed):
    assert path.name == "validation.marker"
    assert not model.training and not torch.is_grad_enabled()
    assert model.weight.item() == 1.0
    return {"roundtrip": model.weight.item()}
""")
    train, val = tmp_path / "train.marker", tmp_path / "validation.marker"
    train.touch()
    val.touch()
    mock = TaskSpec.load(Path(__file__).resolve().parents[1] / "configs/tasks/mock.yaml")
    t = replace(mock, adapter="torch", provider="openai_compatible", primary_metric="roundtrip",
                random_seeds=[42], verification_loss="mse", module_bindings={},
                secondary_metrics=[], train_entrypoint=str(trainer), evaluation_entrypoint=str(evaluator),
                dataset_path=str(train), validation_path=str(val), experiment_timeout=90,
                gpu_budget={"experiment_seconds": 210, "campaign_seconds": 210})
    h = Harness.initialize(tmp_path, t)
    s = h.run("baseline")
    db = Store(h.root)
    r = db.get(0)
    db.db.close()
    assert s["status"] == "READY", [p.read_text(errors="replace") for p in h.root.rglob("worker.log")]
    assert r["primary_metric"] == 1 and r["parameters"] == 1
