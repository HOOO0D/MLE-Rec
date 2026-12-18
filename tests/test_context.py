from dataclasses import replace
from pathlib import Path
import json

import pytest

from mle_rec.agent import MockProvider
from mle_rec.comparison import ExperimentComparator
from mle_rec.context import ResearchContext, available_ids, length, proposal
from mle_rec.harness import Harness
from mle_rec.novelty import novelty
from mle_rec.schemas import TaskSpec
from mle_rec.storage import Store
from mle_rec.verification import reports


@pytest.fixture
def task():
    return replace(TaskSpec.load(Path(__file__).resolve().parents[1]/"configs/tasks/mock.yaml"),
                   context_mode="ENHANCED_CONTEXT")


def row(seed_values=(.1,.9)):
    return dict(experiment_id="demo-0000", protocol_hash="abc", random_seeds=[42,43],
                metric_name="mock_score", training_config={"lr": .01}, primary_metric=.5,
                parameters=4, verification=reports("demo-0000"),
                trials=[dict(seed=42+i,metrics=dict(mock_score=v)) for i,v in enumerate(seed_values)])


def build(task, root):
    memory = dict(experiments=[], semantic=[], external=[], failures=[], skills=[], recent=[])
    memory["recent"].append({"hypothesis":"大"*10000})
    return ResearchContext(task, root).build(row(), memory,
        {"model.py":dict(editable={"STEP_SIZE":.25},source="x"*500)}, {"calls":2})


def test_budget_missing_and_forged_references(task, tmp_path):
    ctx = build(replace(task, context_bytes=5000), tmp_path)
    assert length(ctx) <= 5000 and not ctx["recent_experiments"]
    assert ctx["dataset_profile"][0]["availability_status"] == "UNAVAILABLE"
    assert ctx["dataset_profile"][0]["evidence_id"] not in available_ids(ctx)
    valid = MockProvider().complete("plan_enhanced", ctx)
    assert proposal(task, ctx, valid)["change"]["value"] == .75
    for fake in ("EV:invented",ctx["dataset_profile"][0]["evidence_id"]):
        valid["hypothesis"]["evidence_ids"] = [fake]
        with pytest.raises(ValueError,match="unavailable"):
            proposal(task, ctx, valid)
    valid["hypothesis"]["evidence_ids"] = ["EV:champion"]
    valid["change"]["file"] = "evaluate.py"
    with pytest.raises(ValueError, match="forbidden"):
        proposal(task, ctx, valid)


def test_comparison_only_matching_seeds():
    compare = ExperimentComparator().compare
    ref, current = row(), row((.3,))
    report = compare(current, ref)
    assert report["status"] == "PRELIMINARY"
    assert report["primary_metric_delta"] == pytest.approx(.2)
    for change in (dict(protocol_hash="other"),dict(training_config={}),dict(random_seeds=[1,2]),
                   dict(trials=[])):
        assert compare(dict(current,**change),ref)["status"] == "NOT_COMPARABLE"


def test_novelty():
    edit = dict(file="model.py",variable="DIM",value=50)
    previous = dict(row(),parent_commit="a",change=edit)
    assert novelty(previous,[previous])["status"] == "EXACT"
    near = dict(previous,change=dict(edit,value=51))
    assert novelty(near,[previous])["status"] == "NEAR"
    assert novelty(dict(previous,parent_commit="b"),[previous])["status"] == "NEAR"
    assert novelty(dict(previous,protocol_hash="b"),[previous])["status"] == "NEW"


def test_enhanced_end_to_end_and_abstentions(task,tmp_path,monkeypatch):
    h = Harness.initialize(tmp_path,task)
    assert h.run("baseline")["status"] == "READY"
    s = h.run("run")
    assert s["champion"] == 1
    for status in ("NO_OP","INSUFFICIENT_EVIDENCE"):
        monkeypatch.setattr(MockProvider, "complete", lambda *a: dict(status=status, reason="uncertain"))
        s = h.run("run")
        assert s["champion"] == 1
    assert s["calls"] == 4
    db = Store(h.root)
    first = db.get(1)
    assert "OBSERVED_FACT" in first["structured_reflection"]
    assert first["comparisons"]["demo-0000"]["status"] == "CONFIRMED_SEEDS"
    for i in (2,3):
        r = db.get(i)
        assert not r["trials"] and not r["attempts"] and r["provider_calls"] == 1
        assert r["execution_status"] == "SKIPPED"
    db.db.close()
    assert json.loads((h.root/"demo-0003/record.json").read_text(encoding="utf-8"))["proposal_status"] == status


def test_legacy_task_readable(task,tmp_path):
    h = Harness.initialize(tmp_path,task)
    h.run("baseline")
    db = Store(h.root)
    assert db.load()[0].context_mode == "ENHANCED_CONTEXT"
    with db.db:
        # Shadow only this connection's campaign row. Keep the on-disk baseline intact
        # even when Windows reopens the newly created archive read-only.
        db.db.execute("CREATE TEMP TABLE campaign AS SELECT * FROM main.campaign")
        spec = json.loads(db.db.execute("SELECT spec FROM campaign").fetchone()[0])
        for key in ("context_mode","context_bytes","collect_diagnostics"):
            del spec[key]
        db.db.execute("UPDATE temp.campaign SET spec=?", (json.dumps(spec),))
    assert db.load()[0].context_mode == "BASIC_CONTEXT"
    assert db.get(0)["promotion_status"] == "BASELINE"
    db.db.close()
    assert "BASELINE" in (h.root/"report.md").read_text(encoding="utf-8")
