import json
from pathlib import Path

import pytest

from mle_rec.diagnostics import (DatasetProfiler, EmbeddingProfiler, EvaluationDiagnostics,
                                 GradientCollector, TrainingDiagnostics, dynamics)


def test_dataset_profile_only_opens_training(tmp_path, monkeypatch):
    train = tmp_path / "train.tsv"
    train.write_text("0 1 2\n1 1 3 4\n2 1 2 4 5\n")
    before = train.read_bytes()
    opened = []
    original = Path.open
    def track(self, *args, **kwargs):
        opened.append(self)
        return original(self, *args, **kwargs)
    monkeypatch.setattr(Path, "open", track)
    profile, groups = DatasetProfiler().profile(train, dict(validation_users=1, cold_targets=1,
        insufficient_negatives=1, test_path="must-not-open"))
    assert opened == [train]
    v = profile["values"]
    assert v["interaction_density"] == .6 and v["sparsity"] == .4
    assert v["number_of_interactions"] == 9 and v["median_interactions_per_user"] == 3
    assert v["sequence_length_p90"] == v["sequence_length_p95"] == 4
    assert v["sequence_length_mean"] == 3 and v["sequence_length_min"] == 2
    assert v["item_popularity_distribution"] == {3: 1, 2: 2, 1: 2}
    assert groups["head"] == [1] and v["interaction_concentration"] == 1/3
    assert v["validation_coverage"] == 1/3 and v["excluded_validation_users"] == 2
    assert train.read_bytes() == before


def test_gradient_math_and_no_clipping():
    torch = pytest.importorskip("torch")
    model = torch.nn.Linear(3, 1)
    model.weight.grad = torch.tensor([[3., -4., 0.]])
    original = model.weight.grad.clone()
    collector = GradientCollector(model, interval=2)
    d = collector.sample(1)
    assert d["global_gradient_l2_norm"] == 5 and d["per_module_gradient_norm"]["other"] == 5
    assert d["nonzero_gradient_ratio"] == 2/3 and d["missing_gradient_count"] == 1
    assert d["mean_absolute_gradient"] == pytest.approx(7/3) and d["max_absolute_gradient"] == 4
    assert collector.sample(2) is None and torch.equal(original, model.weight.grad)
    with pytest.raises(ValueError):
        collector.sample(3, scale_state="scaled")
    model.weight.grad[0, :2] = torch.tensor([torch.inf, torch.nan])
    bad = collector.sample(3)
    assert bad["nan_gradient_count"] == bad["inf_gradient_count"] == 1
    json.dumps(bad, allow_nan=False)


def test_embedding_excludes_pad_and_local_rng():
    torch = pytest.importorskip("torch")
    model = torch.nn.Sequential(torch.nn.Embedding.from_pretrained(
        torch.tensor([[9., 9.], [3., 4.], [0., 0.]]), padding_idx=0))
    before = torch.random.get_rng_state()
    d = EmbeddingProfiler().profile(model, 2)["0"]
    assert d["norm_mean"] == d["norm_std"] == 2.5
    assert d["sampled_embedding_count"] == 2 and d["near_zero_vector_ratio"] == .5
    assert d["norm_quantiles"]["0.5"] == 2.5
    assert d["sampled_pairwise_cosine_similarity"] == 0
    assert torch.equal(before, torch.random.get_rng_state())


def test_dynamics_are_descriptive():
    def rows(xs):
        return [dict(training_loss=x, validation_metric_if_scheduled=None) for x in xs]
    assert dynamics(rows([1, 1, 1])) == []
    assert dynamics(rows([1]*5)) == ["LOSS_PLATEAU"]
    assert dynamics(rows([1, .99, .98, .97, .96])) == ["SLOW_CONVERGENCE"]
    trace = rows([1, 2, 1, 2, 1])
    trace[0]["validation_metric_if_scheduled"] = .8
    trace[-1]["validation_metric_if_scheduled"] = .7
    assert set(dynamics(trace)) == {"TRAINING_INSTABILITY", "SUDDEN_LOSS_INCREASE", "VALIDATION_DEGRADATION"}


@pytest.mark.parametrize("name", ["sasrec", "bpr-mf"])
def test_diagnostics_training_parity(tmp_path, monkeypatch, name):
    torch = pytest.importorskip("torch")
    import sys
    from mle_rec.experiment.recommendation.training import train
    from mle_rec.experiment.recommendation.evaluation import sampled as evaluate
    source = Path(train.__file__).parent
    monkeypatch.setattr(sys, "path", list(sys.path))
    path = tmp_path / "train.tsv"
    val = tmp_path / "validation.tsv"
    path.write_text("0 1 2 3 4\n1 5 6 7\n")
    val.write_text("0 " + " ".join(map(str, list(range(5,106)) + [1,2,3,4])) + "\n")
    cfg = dict(model=name, train_file=str(path), n_items=105, n_users=2, max_len=4,
               batch_size=2, epochs=2, lr=.001, device="cpu")
    protocol = dict(k=10, negatives=100, users=2, items=105, validation_users=1,
                    split="validation", tie_break="item_id", ranking="fixed_unique_train_catalog")
    runs = []
    for enabled in (False, True):
        out = tmp_path / str(enabled)
        out.mkdir()
        monkeypatch.chdir(out)
        torch.manual_seed(42)
        model = train.build_model(source, cfg)
        obs = TrainingDiagnostics(model, 42) if enabled else None
        train.train(model, path, cfg, 42, observer=obs)
        if obs:
            d = obs.finish()
            assert d["training_diagnostics"]["epochs"][0]["validation_metric_if_scheduled"] is None
            kinds = d["gradient_statistics"]["per_module_gradient_norm"]
            assert "embedding" in kinds
            if name == "sasrec":
                assert {"attention","normalization","ffn"} <= kinds.keys()
        model.eval()
        groups = EvaluationDiagnostics(dict(head=[5], activity_cut=3, length_cut=4)) if enabled else None
        with torch.inference_mode():
            score = evaluate.evaluate(model, val, protocol, 42, observer=groups)
        if groups:
            results = groups.finish()["evaluation_diagnostics"]
            assert results["groups"]["head"]["n"] == 1 and results["groups"]["tail"]["n"] == 0
            assert results["scores"]["negative"]["n"] == 100
            assert results["groups"]["head"]["NDCG@10"] == pytest.approx(score["NDCG@10"])
        runs.append((model.state_dict(), score, torch.random.get_rng_state()))
    assert runs[0][1] == runs[1][1] and torch.equal(runs[0][2], runs[1][2])
    assert all(torch.equal(v, runs[1][0][k]) for k,v in runs[0][0].items())
