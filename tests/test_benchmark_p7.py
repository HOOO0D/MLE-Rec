"""P7 contracts on tiny synthetic inputs. Benchmark numbers come only from the real calibration."""
from dataclasses import replace
import json
from pathlib import Path

import pytest

np = pytest.importorskip("numpy")
pytest.importorskip("torch")

from mle_rec.experiment.recommendation.datasets import prepare
from mle_rec.experiment.recommendation.protocols.calibrate import check_task
from mle_rec.experiment.recommendation.evaluation.evaluate import measure
from mle_rec.harness import Harness
from mle_rec.schemas import fingerprint


def events(last=40):
    # All targets are trained by another user. Item 99 is cold and must not enter the vocabulary.
    rows = [(1, i, 5, i) for i in range(1, 13)]
    rows += [(1, 20, 1, 13), (1, 21, 5, 13), (1, 30, 3, 14), (1, last, 1, 15)]
    rows += [(2, i, 5, i) for i in (20, 21, 30, 40)]
    rows += [(2, 1, 2, 41), (2, 2, 2, 42), (2, 3, 2, 43), (2, 99, 5, 43)]
    return [" ".join(map(str, row)) for row in reversed(rows)]


def test_complete_baskets_and_no_future_filtering():
    rows, stats = prepare.partition(events())
    assert prepare.partition(reversed(events())) == (rows, stats)
    assert rows[0] == [list(range(1, 13)), [13, 14], [15], [16]]
    assert stats["raw_items"] == 17 and stats["items"] == 16
    assert rows[1][-1] == [3]
    changed, _ = prepare.partition(events(last=90))
    assert changed[0][:3] == rows[0][:3] and not changed[0][-1]
    with pytest.raises(ValueError, match="duplicate"):
        prepare.partition(events()+[events()[0]])


def test_full_catalog_ties_and_partial_multi_hit(tmp_path):
    path = tmp_path/"search.tsv"
    path.write_text("0\t3 13\t1 2\n1\t4\t1 2\n")
    protocol = dict(split="validation", ranking="full-unseen-train-catalog",
                    tie_break="item_id", items=13, users=2, validation_users=2, k=10)
    def tied(users, items):
        assert users == [0, 1] and list(items) == list(range(1, 14))
        return np.zeros((2, 13))
    avg, detail = measure(path, protocol, tied)
    assert detail[0]["NDCG@10"] == pytest.approx(1/(1+1/np.log2(3)))
    assert detail[1]["NDCG@10"] == pytest.approx(1/np.log2(3))
    assert avg["Hit@10"] == 1 and avg["Recall@10"] == .75
    with pytest.raises(ValueError, match="scores"):
        measure(path, protocol, lambda *_: np.full((2, 13), np.inf))
    with pytest.raises(ValueError, match="protocol"):
        measure(path, dict(protocol, split="test"), tied)
    path.write_text("0\t2 13\t1 2\n")
    with pytest.raises(ValueError, match="prefix"):
        measure(path, protocol, tied)


def test_task_and_vault_contract(tmp_path, monkeypatch):
    raw = tmp_path/"u.data"
    extra = [f"3 {i} 5 {i}" for i in range(101, 121)] + [f"3 {i} 5 {200+i}" for i in (1, 2, 3)]
    raw.write_text("\n".join(events()+extra))
    public, vault = tmp_path/"public", tmp_path/"vault"
    with pytest.raises(ValueError, match="release"):
        prepare.prepare(raw, public, vault)
    cfg = tmp_path/"fixture.json"
    cfg.write_text(json.dumps(dict(json.loads(prepare.CONFIG.read_text()), ratings_sha256=fingerprint(raw))))
    monkeypatch.setattr(prepare, "CONFIG", cfg)
    monkeypatch.setattr("mle_rec.experiment.recommendation.protocols.calibrate.CONFIG", cfg)
    with pytest.raises(ValueError, match="separate"):
        prepare.prepare(raw, public, public/"nested")
    path = prepare.prepare(raw, public, vault)
    task, _ = check_task(path)
    assert str(vault) not in path.read_text() and "labels.tsv" not in str(task)
    assert (vault/"labels.tsv").is_file()
    assert (public/"confirm.tsv").read_text().splitlines()[0].endswith(" 13 14")
    assert all(not Path(p).is_relative_to(vault) for p in task.inputs())
    h = Harness.initialize(tmp_path/"fresh", task)
    assert h.root.joinpath("harness.sqlite3").exists()
    with pytest.raises(ValueError, match="new directories"):
        prepare.prepare(raw, public, vault)
    Path(task.validation_path).write_text("modified")
    with pytest.raises(ValueError, match="split changed"):
        check_task(path)
    with pytest.raises(ValueError, match="validation only"):
        replace(task, protocol=dict(task.protocol, split="test"))
