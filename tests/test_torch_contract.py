"""Optional CPU plumbing checks with synthetic inputs and no network."""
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


def test_item_bias_candidate_with_separate_confirmation(tmp_path, monkeypatch):
    """L0 with a new filename, rating data, minimizing metric and independent split."""
    pytest.importorskip("torch")
    from mle_rec.agent import MockProvider, OpenAICompatible
    from mle_rec.study_runner import history

    monkeypatch.setenv("CUDA_VISIBLE_DEVICES", "-1")
    monkeypatch.setenv("MLE_REC_ENDPOINT", "https://fixture.invalid")
    monkeypatch.setenv("MLE_REC_MODEL", "offline")
    monkeypatch.setenv("MLE_REC_API_KEY", "offline-canary")
    monkeypatch.setattr(OpenAICompatible, "complete", MockProvider.complete)
    source = tmp_path / "source"
    source.mkdir()
    (source / "bias.py").write_text("RATE = 0.25\n")
    factory = """
import runpy
import torch

def build_model(source, config):
    model = torch.nn.Embedding(2, 1, _weight=torch.zeros(2, 1))
    model.rate = runpy.run_path(str(source / "bias.py"))["RATE"]
    return model

def ratings(path):
    rows = [line.split(",") for line in path.read_text().splitlines()]
    return torch.tensor([int(i) for u,i,y in rows]), torch.tensor([[float(y)] for u,i,y in rows])
"""
    train = tmp_path / "fit.py"
    train.write_text(factory + """
def verification_batch(config, seed):
    return dict(args=[torch.tensor([0, 1])], target=torch.ones(2, 1),
                input_shapes=[[2]], output_shape=[2, 1])

def compute_loss(output, batch, config):
    return torch.nn.functional.mse_loss(output, batch["target"])

def smoke_test(model, config):
    assert model.training

def train(model, path, config, seed):
    items, target = ratings(path)
    optimizer = torch.optim.SGD(model.parameters(), lr=model.rate)
    torch.nn.functional.mse_loss(model(items), target).backward()
    optimizer.step()
""")
    evaluate = tmp_path / "score.py"
    evaluate.write_text(factory + """
def evaluate(model, path, protocol, seed):
    items, target = ratings(path)
    return {"mae": (model(items) - target).abs().mean().item()}
""")
    splits = [tmp_path / name for name in ("train.csv", "search.csv", "confirm.csv")]
    for user, path in enumerate(splits):
        # A distinct target catches accidental reuse of the search file during confirmation.
        path.write_text(f"{user},0,1\n{user},1,{3 if user == 2 else 2}\n")
    base = TaskSpec.load(Path(__file__).resolve().parents[1] / "configs/tasks/mock.yaml")
    task = replace(base, task_type="rating", task_name="Synthetic ratings",
                   backbone_name="ItemBias", dataset_name="three_users", source_dir=str(source),
                   adapter="torch", provider="openai_compatible", context_mode="ENHANCED_CONTEXT",
                   train_entrypoint=str(train), evaluation_entrypoint=str(evaluate),
                   dataset_path=str(splits[0]), validation_path=str(splits[1]), confirmation_path=str(splits[2]),
                   allowed_modifications={"bias.py": ["RATE"]}, protected_files=[],
                   module_bindings={"bias.py:RATE": "rate"}, verification_loss="mse",
                   primary_metric="mae", secondary_metrics=[], metric_direction="minimize",
                   protocol={"split": "validation", "version": "ratings-v1"}, random_seeds=[42],
                   max_iterations=1, experiment_timeout=90,
                   gpu_budget={"experiment_seconds": 240, "campaign_seconds": 480})
    h = Harness.initialize(tmp_path, task)
    assert h.run("baseline")["status"] == "READY"
    state = h.run("run")
    baseline, candidate = history(h.root)
    assert state["champion"] == 1 and candidate["promotion_status"] == "PROMOTED"
    assert candidate["change"] == dict(file="bias.py", variable="RATE", value=0.5)
    assert baseline["primary_metric"] == 1.125 and candidate["primary_metric"] == 0.75
    assert candidate["confirmation"] == [dict(seed=42, metrics={"mae": 1.25})]
    assert all(gate["status"] == "PASS" for gate in candidate["verification"].values())
