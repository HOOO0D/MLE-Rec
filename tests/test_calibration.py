"""Offline P6.6 invariants, including parity with the legacy protocol."""
import csv
import json
import random
from types import SimpleNamespace

import pytest

from mle_rec.experiment.recommendation.datasets.benchmark import prepare
from calibration import audit
from calibration.reliability import analyze, describe, passes, random_reference


@pytest.fixture
def events(tmp_path):
    src = tmp_path/"events.csv"
    with src.open("x", newline="") as f:
        out = csv.writer(f)
        out.writerow(["user_id", "timestamp", "parent_asin"])
        for i in range(80):
            seq = [3*i, 3*i+1, 3*i+2, 3*i+3 if i else "cold", (3*i+4)%240, (3*i+5)%240]
            for t, item in reversed(list(enumerate(seq))):
                out.writerow([i, t, item])
            out.writerow([i, 10, 3*i])
        out.writerow(["short", 0, 0])
        for i in range(5):
            out.writerow(["tie", 0, i])
    return src


def test_census_and_partition(events):
    users, freq, raw = audit.census(events)
    assert raw["distinct_pairs"] == 486 and raw["events"] == 566
    assert len(freq) == 242  # 0..240 and the distinct "cold" item
    assert raw["sparsity"] == 1-486/(82*242)
    assert raw["raw_sequence_length"]["p50"] == 7 and freq["0"] == 4
    users = [str(i) for i in range(12_000)]
    a, b = audit.sample(users, 66), audit.sample(users, 67)
    assert set(a) == set(b) and a != b and len(a) < 2000
    assert not set(a).intersection(users[:10_000])
    assert a == audit.sample(users[:10000]+list(reversed(users[10000:])), 66)


def test_legacy_parity_and_cold_targets(events, tmp_path):
    pytest.importorskip("torch")
    from calibration.curves import MostPop, materialize
    groups, histories, _, freq, _ = audit.load(events, 66, 82, True, True)
    part = audit.split(groups["legacy"], histories)
    assert part.info["ties"] == part.info["short"] == 1
    assert "cold" not in part.vocab and len(part.train) == 80
    assert MostPop(part).counts.tolist() == [0]+[1]*240
    rows = list(audit.coverage(part, freq, "legacy"))
    search = next(r for r in rows if r["stage"]=="search" and r["axis"]=="all")
    assert search["cold"] == 2 and search["valid"] == 78
    for axis in ("raw_frequency", "prefix", "train_frequency"):
        assert sum(r["targets"] for r in rows if r["stage"]=="search" and r["axis"]==axis) == 80
    prepare(events, tmp_path/"legacy", tmp_path/"vault")
    materialize(part, tmp_path)
    for ours, old in (("train", "train"), ("search", "validation"), ("confirmation", "confirmation")):
        assert (tmp_path/f"{ours}.tsv").read_bytes() == (tmp_path/"legacy"/f"{old}.tsv").read_bytes()
    assert not (tmp_path/"labels.tsv").exists()
    # A novel final target must not affect either validation candidate list.
    histories["1"][-1] = "never_seen"
    other = audit.split(groups["legacy"], histories)
    dest = tmp_path/"other"
    dest.mkdir()
    materialize(other, dest)
    for name in ("train.tsv", "search.tsv", "confirmation.tsv"):
        assert (dest/name).read_bytes() == (tmp_path/name).read_bytes()


def test_sparse_and_gate_boundaries():
    part = audit.split(["a", "b"], {"a": list("abcde"), "b": list("cdabf")})
    assert [x[-1] for x in part.targets("search")] == ["sparse", "sparse"]
    assert random_reference(299)["NDCG@10"] == pytest.approx(.044985736)
    assert random_reference(10)["Hit@10"] == 10/101
    assert describe([1])["variance"] is None
    assert passes([.001, .001], [.0002, .002], .001)
    assert not passes([.003, .0009], [.01, .01], .001)
    assert not passes([.002, .003], [0, .01], .001)
    assert not passes([0, .003], [.01, .01], 0)


def test_replay_pairs_match_by_seed():
    rows = []
    for stage in ("search", "confirmation"):
        for method, seeds in (("mostpop", [None]), ("sasrec", [42, 43]), ("weak_position", [43, 42])):
            for seed in seeds:
                value = (seed or 0)/100 + (.002 if method=="weak_position" else 0)
                rows.append(dict(method=method, seed=seed, epoch=int(bool(seed)), stage=stage,
                                 **{"NDCG@10":value}))
    result = analyze(rows)["paired"][0]
    assert result["sensitivity"][2]["all_gates"] == 1
    with pytest.raises(ValueError, match="incomplete"):
        analyze(rows[:-1])


def test_training_and_evaluation(events, tmp_path, monkeypatch):
    torch = pytest.importorskip("torch")
    from calibration import curves
    from mle_rec.experiment.recommendation.training import train
    monkeypatch.setattr(audit, "EXCLUDE", 0)
    out = tmp_path/"result"
    args = SimpleNamespace(csv=events, sample_seed=66, users=50, out=out,
                           epochs=[1, 3], seeds=[42, 43], paired=True, device="cpu")
    original = train.batch_for

    def checked(rows, examples, config, rng):
        batch = original(rows, examples, config, rng)
        x, pos, neg = batch["args"]
        for j, (uid, _) in enumerate(examples):
            assert not set(neg[j].reshape(-1).tolist()).intersection(rows[uid])
            if config["model"] == "sasrec":
                assert x[j, -2:].tolist() == rows[uid][:-1]
                assert pos[j, -2:].tolist() == rows[uid][1:]
                assert torch.equal(pos[j].eq(0), neg[j].eq(0))
        return batch

    monkeypatch.setattr(train, "batch_for", checked)
    curves.run(args)
    with pytest.raises(FileExistsError):
        curves.run(args)
    with (out/"measurements.csv").open() as f:
        rows = list(csv.DictReader(f))
    assert len(rows) == 2*(1+2+3*2*2)
    assert all(r["Hit@10"] == r["Recall@10"] and not r["peak_mib"] for r in rows)
    assert all(0 <= float(r["top10_overlap"]) <= 1 for r in rows if r["epoch"]=="3")
    assert {r["stage"] for r in rows} == {"search", "confirmation"}
    stats = json.loads((out/"reliability.json").read_text())
    assert len(stats["paired"]) == 2 and stats["paired"][0]["pairs"] == 1
    args.out, args.epochs = tmp_path/"endpoint", [3]
    curves.run(args)
    with (args.out/"measurements.csv").open() as f:
        end = list(csv.DictReader(f))
    def comparable(data):
        return [(r["method"], r["seed"], r["stage"], r["loss"], r["NDCG@10"])
                for r in data if r["epoch"] != "1"]
    assert comparable(rows) == comparable(end)


def test_model_contracts(monkeypatch):
    torch = pytest.importorskip("torch")
    from mle_rec.experiment.recommendation.training import train
    from mle_rec.experiment.recommendation.datasets.amazon import ROOT
    monkeypatch.syspath_prepend(str(ROOT))
    from amazon import build
    cfg = dict(model="sasrec", device="cpu", n_items=120, n_users=2, max_len=5, modular=True)
    model = build(cfg).eval()
    batch = train.batch_for([[1,2,3], [1,4,5]], [(0,0),(1,0)], cfg, random.Random(3))
    ids, pos, neg = batch["args"]
    hidden = model.encode(ids)
    assert torch.isfinite(hidden).all() and hidden[:, :3].eq(0).all()
    torch.testing.assert_close(hidden[0,3], hidden[1,3])
    pred = model(ids, pos, neg)
    assert pred.shape == (4,2)
    expected = torch.nn.functional.softplus(torch.stack([-pred[:,0], pred[:,1]])).mean()
    torch.testing.assert_close(train.compute_loss(pred, batch, cfg), expected)
    users = torch.arange(2)
    for m in [model, build(dict(cfg, model="bpr-mf")).eval()]:
        candidates = torch.tensor([[5,6], [6,7]])
        features = hidden[:,-1] if m is model else m.user_embedding(users)
        all_scores = features @ m.item_embedding.weight.T
        torch.testing.assert_close(m.score_candidates(users, ids, candidates),
                                   all_scores.gather(1, candidates), atol=1e-5, rtol=1e-5)
