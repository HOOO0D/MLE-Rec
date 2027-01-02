"""Small deterministic fixtures for the Amazon adapter. No local CSV or API needed."""
import csv
import json
import sys

import pytest

from mle_rec.experiment.recommendation.datasets.amazon import histories, prepare
from mle_rec.schemas import TaskSpec
from mle_rec.workspace import Workspace


@pytest.fixture
def csv_path(tmp_path):
    path = tmp_path / "fixture.csv"
    with path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(["user_id", "parent_asin", "rating", "timestamp"])
        for t in [5, 2, 3, 1, 4]:
            for u in range(140):
                seq = [u, (u+1) % 140, u, (u+2) % 140 if u else "cold", "held-out"]
                writer.writerow([u, seq[t-1], 5, t])
    return path


def test_split_same_across_backbones(csv_path, tmp_path):
    assert histories(csv_path, 1) == [["0", "1", "cold"]]
    tasks = [TaskSpec.load(prepare(csv_path, tmp_path / model, model))
             for model in ("sasrec", "bpr-mf")]
    a, b = tasks
    assert a.protocol == b.protocol
    assert (a.protocol["cold_targets"], a.protocol["items"]) == (1, 140)
    assert a.protocol["validation_users"] == 139
    assert (tmp_path / "sasrec/train.tsv").read_bytes() == (tmp_path / "bpr-mf/train.tsv").read_bytes()
    prefixes = (tmp_path / "sasrec/train.tsv").read_text().splitlines()
    for line in (tmp_path / "sasrec/validation.tsv").read_text().splitlines():
        uid, *items = map(int, line.split())
        assert items[101:] == list(map(int, prefixes[uid].split()))[1:]
        assert len(set(items)) == len(items) == 103
        assert min(items) >= 1 and max(items) <= 140
    for task, file in zip(tasks, ["sasrec.py", "bpr_mf.py"]):
        ws = Workspace(tmp_path, task)
        assert ws.files == [file, "amazon.py"]
        assert list(task.allowed_modifications) == [file]
    with pytest.raises(FileExistsError):
        prepare(csv_path, tmp_path / "sasrec", "sasrec")


def test_small_catalog_stops(csv_path, tmp_path):
    with pytest.raises(ValueError, match="catalog"):
        prepare(csv_path, tmp_path / "tiny", "sasrec", users=5)


@pytest.mark.parametrize("model", ["sasrec", "bpr-mf"])
def test_training_and_scoring(csv_path, tmp_path, monkeypatch, model):
    torch = pytest.importorskip("torch")
    from mle_rec.experiment.recommendation.training import train
    from mle_rec.experiment.recommendation.evaluation import sampled as evaluate
    from mle_rec import probe
    from pathlib import Path

    task = TaskSpec.load(prepare(csv_path, tmp_path / model, model, epochs=1))
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(sys, "path", sys.path.copy())
    cfg = task.training_config
    source = Path(task.source_dir)
    torch.manual_seed(42)
    module = train.build_model(source, cfg)
    result = probe.run(train, module, dict(adapter="torch", config=cfg, seed=42,
                       reference_loss="bce_logits", peak_limit=None), 0)
    for gate in result["diagnostics"].values():
        assert all(status != "FAIL" for status, _ in gate.values()), gate
    assert result["diagnostics"]["G2"]["parameter_update"][0] == "PASS"
    before = module.item_embedding.weight.detach().clone()
    train.train(module, Path(task.dataset_path), cfg, 42)
    assert not torch.equal(module.item_embedding.weight, before)
    assert json.loads(Path("epochs.jsonl").read_text())["loss"] > 0
    restored = evaluate.build_model(source, cfg)
    restored.load_state_dict(module.state_dict(), strict=True)
    restored.eval()
    with torch.inference_mode():
        scores = evaluate.evaluate(restored, Path(task.validation_path), task.protocol, 42)
        assert 0 <= scores["NDCG@10"] <= scores["Hit@10"] <= 1
        if model == "sasrec":
            ids = torch.tensor([[0, 0, 1, 2], [0, 0, 1, 3]])
            hidden = restored.encode(ids)
            assert hidden[:, :2].eq(0).all()
            assert torch.allclose(hidden[0, 2], hidden[1, 2])
            candidates = torch.tensor([[3, 1], [1, 2]])
            full = hidden[:, -1] @ restored.item_embedding.weight.T
            subset = restored.score_candidates(None, ids, candidates)
            torch.testing.assert_close(subset, full.gather(1, candidates), rtol=1e-5, atol=1e-5)
        else:
            u, i, j = torch.tensor([0]), torch.tensor([1]), torch.tensor([2])
            margin = restored(u, i, j)
            assert margin.shape == (1,)
            assert torch.allclose(train.compute_loss(margin, {}, cfg),
                                  -torch.nn.functional.logsigmoid(margin).mean())


def test_ties_do_not_favor_first_candidate():
    torch = pytest.importorskip("torch")
    from mle_rec.experiment.recommendation.evaluation.sampled import ranks
    assert ranks(torch.zeros(1, 3), torch.tensor([[5, 2, 9]])).item() == 2
    with pytest.raises(ValueError, match="invalid candidate scores"):
        ranks(torch.tensor([[float("nan")]]), torch.tensor([[1]]))
