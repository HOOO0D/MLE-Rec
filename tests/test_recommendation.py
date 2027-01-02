"""Contracts across the recommendation adapter, isolated workers and P7 snapshots."""
from copy import deepcopy
import json
from types import SimpleNamespace

import pytest

from mle_rec import diagnostics, sampling, scoring
from mle_rec.experiment import jobs
from mle_rec.experiment.recommendation import adapter
from mle_rec.experiment.recommendation.diagnostics import measurements
from mle_rec.experiment.recommendation.interventions import sampling as sampler, scoring as scores
from mle_rec.experiment.recommendation.protocols import anchors
from mle_rec.schemas import fingerprint
from mle_rec.study_runner import sources


@pytest.mark.regression
def test_moved_implementations_and_frozen_sources():
    assert diagnostics.P7Search is measurements.P7Search
    assert sampling.Sampler is sampler.Sampler and scoring.bind is scores.bind
    manifest = json.loads((adapter.PROJECT / "docs/p7/benchmark_manifest.json").read_bytes())
    original = manifest["primary"]["source_sha256"]
    current = anchors.verify_sources(original)
    frozen = sources()
    assert len(current) == len(original) == 10
    assert all(frozen[n] == h for n, h in current.items() if n.startswith("benchmarks/"))
    assert not any(n.startswith(("backbone/", "benchmark_p7/")) for n in frozen)
    assert adapter.TRAIN.parent != adapter.EVALUATE.parent
    assert not any(p.is_relative_to(adapter.BACKBONES)
                   for p in (adapter.TRAIN, adapter.EVALUATE, adapter.SAMPLED, adapter.PREPARE))
    for name in original:
        with pytest.raises(ValueError):
            anchors.verify_sources({**original, name: "0" * 64})
    with pytest.raises(ValueError):
        anchors.verify_sources({**original, "other": "0" * 64})


@pytest.mark.security
def test_prepare_identity_is_scoped_to_comparison():
    old = json.loads((adapter.PROJECT / "docs/p7/benchmark_manifest.json").read_bytes())["primary"]["protocol"]
    current = dict(old, prepare_sha256=fingerprint(adapter.PREPARE))
    assert anchors.original_protocol(current) == old
    assert current != old
    assert anchors.original_protocol(old) == old
    with pytest.raises(ValueError):
        anchors.original_protocol(old, synthetic=True)
    with pytest.raises(ValueError):
        anchors.original_protocol(dict(current, prepare_sha256="0" * 64))


@pytest.mark.security
@pytest.mark.parametrize("stage,split", [("train", "prefix"), ("evaluate", "search"), ("confirm", "confirm")])
def test_only_assigned_split_is_bound(stage, split):
    task = SimpleNamespace(dataset_path="prefix", validation_path="search", confirmation_path="confirm",
                           training_config={"train_file": "prefix"}, evaluation_entrypoint="evaluator",
                           collect_diagnostics=False, protocol={"validation_users": 3, "confirmation_users": 2})
    initial = deepcopy(task)
    workspace = SimpleNamespace(sampling=False, generated=False)
    request = dict(config=task.training_config, entry="trainer")
    job = dict(stage=stage, seed=42)
    checkpoint = None if stage == "train" else "weights.pt"
    jobs.bind(request, task, workspace, job, {}, checkpoint)
    assert task == initial
    assert {v for v in ("prefix", "search", "confirm") if v in json.dumps(request).split('"')} == {split}
    if checkpoint:
        assert "dataset_path" not in request and "train_file" not in request["config"]
        assert request["entry"] == "evaluator" and request["validation_path"] == split
        assert request["protocol"]["validation_users"] == (2 if stage == "confirm" else 3)
    else:
        assert "validation_path" not in request and request["entry"] == "trainer"
    with pytest.raises(ValueError):
        jobs.bind({}, task, workspace, job, {}, None if checkpoint else "weights.pt")


@pytest.mark.regression
def test_report_reader_rejects_mixed_sources_or_protocol():
    primary = json.loads((adapter.PROJECT / "docs/p7/benchmark_manifest.json").read_bytes())["primary"]
    protocol = dict(primary["protocol"], prepare_sha256=fingerprint(adapter.PREPARE))
    anchors.verify_report(primary, protocol)
    current = dict(protocol=protocol, source_sha256=anchors.report_sources())
    anchors.verify_report(current, protocol)
    with pytest.raises(ValueError, match="protocol drift"):
        anchors.verify_report(current, primary["protocol"])
    mixed = {**current["source_sha256"], **primary["source_sha256"]}
    with pytest.raises(ValueError, match="source drift"):
        anchors.verify_report(dict(current, source_sha256=mixed), protocol)
