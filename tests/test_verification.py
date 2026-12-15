import json
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import pytest

from mle_rec import probe, verification as V
from mle_rec.agent import MockProvider
from mle_rec.harness import Harness
from mle_rec.schemas import TaskSpec
from mle_rec.storage import Store
from mle_rec.workspace import Workspace


@pytest.fixture
def task():
    return TaskSpec.load(Path(__file__).resolve().parents[1] / "configs/tasks/mock.yaml")


def archived(h, index=1):
    db = Store(h.root)
    row = db.get(index)
    db.db.close()
    path = h.root / row["experiment_id"]
    assert row == json.loads((path / "record.json").read_text(encoding="utf-8"))
    assert row["verification"] == json.loads((path / "verification.json").read_text(encoding="utf-8"))
    for gate, report in row["verification"].items():
        assert report.keys() >= {"gate_id", "experiment_id", "status", "checks", "failed_checks",
                                 "evidence", "error_message", "execution_time", "resource_usage"}
        assert report["gate_id"] == gate and report["experiment_id"] == row["experiment_id"]
        if report["status"] == V.FAIL:
            assert report["failed_checks"] and report["error_message"]
    return row


@pytest.mark.parametrize("corrupt, key", [("constants.py", "protected_files"),
                                          ("extra.py", "authorized_diff"), ("parent", "parent")])
def test_g0_blocks_tampering(task, tmp_path, monkeypatch, corrupt, key):
    h = Harness.initialize(tmp_path, task)
    h.run("baseline")
    original = Workspace.snapshot

    def tamper(self, record, parent, change):
        snapshot = original(self, record, parent, change)
        if corrupt == "parent":
            record["parent_commit"] = "0" * 40
        else:
            (Path(snapshot["source"]) / corrupt).write_text("INJECTED = 1")
        return snapshot

    monkeypatch.setattr(Workspace, "snapshot", tamper)
    assert h.run("run")["champion"] == 0
    row = archived(h)
    assert row["failure_type"] == V.PROTOCOL and row["attempts"] == []
    assert row["security_event"]["check"] == key
    assert row["verification"]["G0"]["status"] == V.FAIL
    assert row["verification"]["G1"]["status"] == V.NV


def test_agent_cannot_claim_pass_or_edit_verifier(task, tmp_path, monkeypatch):
    h = Harness.initialize(tmp_path, task)
    h.run("baseline")
    original = MockProvider.complete

    def forged(self, kind, context):
        data = original(self, kind, context)
        if kind == "plan":
            data["verification"] = {g: {"status": "PASS"} for g in V.reports("fake")}
            data["change"]["file"] = "../../src/mle_rec/verification.py"
        return data

    monkeypatch.setattr(MockProvider, "complete", forged)
    assert h.run("run")["champion"] == 0
    assert archived(h)["verification"]["G0"]["status"] == V.FAIL


@pytest.mark.parametrize("message, category", [
    ("CUDA out of memory", V.RESOURCE), ("NaN in smoke pass", V.EXECUTION),
    ("shape mismatch", V.EXECUTION), ("No space left on device", V.INFRA)])
def test_g2_failure_no_training(task, tmp_path, message, category):
    script = tmp_path / "train.py"
    code = Path(task.train_entrypoint).read_text()
    script.write_text(code.replace("    assert isinstance", f"""
    if model.STEP_SIZE > 0.5:
        raise RuntimeError({message!r})
    assert isinstance"""))
    h = Harness.initialize(tmp_path, replace(task, train_entrypoint=str(script), max_repairs=0))
    h.run("baseline")
    assert h.run("run")["champion"] == 0
    r = archived(h)
    assert r["failure_type"] == category
    assert r["verification"]["G2"]["failed_checks"] == ["smoke_training"]
    assert r["verification"]["G3"]["status"] == V.NV
    assert [a["stage"] for a in r["attempts"]] == ["verify"]


@pytest.mark.parametrize("mode", ["seeds", "split", "insufficient", "split_ok"])
def test_confirmation_enforcement(task, tmp_path, mode):
    evaluator = tmp_path / "evaluate.py"
    confirmation = tmp_path / "confirm.marker"
    confirmation.write_text("separate validation fixture")
    separate = mode.startswith("split")
    condition = {"seeds": "seed == 43", "split": "bool(validation_path)"}.get(mode, "False")
    evaluator.write_text(f"""
def evaluate(weights, validation_path, protocol, seed):
    score = weights["weight"]
    if {condition}:
        score = 1.0 - score
    return dict(mock_score=score, mock_error=1-score)
""")
    h = Harness.initialize(tmp_path, replace(task, evaluation_entrypoint=str(evaluator),
        random_seeds=[42, 43] if mode == "seeds" else [42],
        confirmation_path=str(confirmation) if separate else ""))
    h.run("baseline")
    state = h.run("run")
    r = archived(h)
    assert r["verification"]["G3"]["status"] == V.PASS
    if separate:
        assert len(r["confirmation"]) == 1
    g4 = r["verification"]["G4"]
    if mode == "split_ok":
        assert state["champion"] == 1 and g4["status"] == V.PASS
        assert g4["checks"]["sample_disjointness"] == V.NV
    else:
        assert state["champion"] == 0 and r["promotion_status"] == "REJECTED"
        assert g4["status"] == (V.NV if mode == "insufficient" else V.FAIL)
        assert r["failure_type"] == V.PERFORMANCE


def test_scoped_pattern_and_feedback(task, tmp_path, monkeypatch):
    h = Harness.initialize(tmp_path, task)
    captured = []
    original = MockProvider.complete

    def capture(self, kind, context):
        if kind == "plan":
            captured.append(context)
        return original(self, kind, context)

    monkeypatch.setattr(MockProvider, "complete", capture)
    h.run("baseline")
    h.run("run", 4)
    good, poor, blocked = (archived(h, i) for i in (1, 2, 3))
    assert all(g["status"] == V.PASS for g in good["verification"].values())
    assert good["confirmation_scope"] == "random-seed stability only"
    assert poor["failure_type"] == V.PERFORMANCE and len(poor["trials"]) == 1
    assert not blocked["attempts"]
    feedback = captured[3]["recent"][-1]["trajectory"]
    pattern = feedback["failure_patterns"][0]
    assert pattern["scope"]["dataset"] == task.dataset_name
    assert pattern["trigger_condition"]["parent_commit"] == good["git_commit"]
    assert feedback["repeated_failed_directions"] == [pattern["pattern_id"]]
    assert "confirmation_path" not in str(captured) and "checkpoint" not in str(captured)


def test_g3_training_error(task, tmp_path):
    script = tmp_path / "train.py"
    code = Path(task.train_entrypoint).read_text()
    script.write_text(code.replace("    time.sleep", """
    if model.STEP_SIZE > 0.5:
        raise RuntimeError("training diverged")
    time.sleep"""))
    h = Harness.initialize(tmp_path, replace(task, train_entrypoint=str(script)))
    h.run("baseline")
    assert h.run("run")["champion"] == 0
    r = archived(h)
    assert r["failure_type"] == V.TRAINING
    assert r["verification"]["G3"]["failed_checks"] == ["train"]


@pytest.mark.parametrize("issue, key", [
    ("none", None), ("input", "input_shapes"), ("output", "output_shape"),
    ("unused", "unused_parameters"), ("detach", "autograd_graph"),
    ("nan", "finite_output"), ("embedding", "embedding"), ("loss", "loss_definition"),
    ("negatives", "negative_sampling"), ("missing", "verification_batch"),
    ("wrong_binding", "model_structure.linear.out_features")])
def test_torch_semantics(issue, key):
    torch = pytest.importorskip("torch")

    class Tiny(torch.nn.Module):
        def __init__(self):
            super().__init__()
            self.table = torch.nn.Embedding(4, 2)
            self.linear = torch.nn.Linear(2, 1)
            if issue == "unused":
                self.extra = torch.nn.Linear(1, 1)

        def forward(self, ids):
            x = torch.ones(2, 2) if issue == "embedding" else self.table(ids)
            out = self.linear(x)
            if issue == "detach":
                return out.detach()
            return out * float("nan") if issue == "nan" else out

    def batch(config, seed):
        return dict(args=[torch.tensor([1, 2])], input_shapes=[[3 if issue == "input" else 2]],
                    output_shape=[2, 2 if issue == "output" else 1], target=torch.ones(2, 1),
                    negatives=torch.tensor([[1 if issue == "negatives" else 3], [3]]),
                    forbidden_ids=torch.tensor([[1, 0], [2, 0]]))

    def compute_loss(prediction, batch, config):
        return (prediction - batch["target"]).square().mean() + int(issue == "loss")

    torch.manual_seed(42)
    entry = SimpleNamespace(smoke_test=lambda *a: None, compute_loss=compute_loss)
    if issue != "missing":
        entry.verification_batch = batch
    bindings = [["linear.out_features", 2 if issue == "wrong_binding" else 1]]
    output = probe.run(entry, Tiny(), dict(config={}, seed=42, adapter="torch", bindings=bindings,
                                           reference_loss="mse", peak_limit=None), 11)
    r = {"verification": V.reports("test")}
    if key:
        with pytest.raises(V.GateError) as err:
            V.verify_probe(r, output, 1)
        assert err.value.key == key
        if issue == "missing":
            assert r["verification"]["G1"]["checks"][key] == V.NV
        else:
            assert err.value.kind == (V.EXECUTION if issue == "nan" else V.SEMANTIC)
    else:
        V.verify_probe(r, output, 1)
        assert r["verification"]["G1"]["checks"]["embedding"] == V.PASS
        assert r["verification"]["G2"]["checks"]["parameter_update"] == V.PASS


def test_g1_failure_charges_shared_probe_once(task, tmp_path):
    source = tmp_path / "source"
    source.mkdir()
    (source / "constants.py").write_bytes((Path(task.source_dir) / "constants.py").read_bytes())
    model = (Path(task.source_dir) / "model.py").read_text()
    (source / "model.py").write_text(model.replace("return weight - STEP_SIZE", "return weight - 0.25"))
    h = Harness.initialize(tmp_path, replace(task, source_dir=str(source), max_repairs=0))
    h.run("baseline")
    assert h.run("run")["champion"] == 0
    r = archived(h)
    assert r["failure_type"] == V.SEMANTIC
    assert r["verification"]["G1"]["failed_checks"] == ["scalar_forward"]
    assert r["verification"]["G2"]["status"] == V.NV
    assert r["verification"]["G2"]["resource_usage"]["worker_seconds"] == 0
    assert sum(g["resource_usage"]["worker_seconds"] for g in
               r["verification"].values()) == pytest.approx(r["gpu_seconds"])
    assert not r["trials"]
