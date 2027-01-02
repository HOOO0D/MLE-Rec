"""Offline P25.4 boundaries, compatibility and source inventory."""
from copy import deepcopy
import json
from pathlib import Path

import pytest

from mle_rec import actions, deepseek, harness, live_cycle, study_runner
from mle_rec.decision import contracts, inquiry, prompts, replies, stages
from mle_rec.knowledge import history, tools


ROOT = Path(__file__).resolve().parents[1]


def test_compatibility_exports():
    assert actions.validate is contracts.validate
    assert actions.local_tool is tools.local_tool
    assert actions.stage is stages.stage
    assert deepseek.validate_finding is stages.validate_finding
    assert deepseek.instruction is prompts.instruction
    assert deepseek.indexed_reply is replies.indexed_reply
    assert live_cycle.packet is history.packet


def test_package_identity_and_freeze():
    manifest = json.loads((ROOT / "docs/p28/core-287.json").read_bytes())
    items = {k.removeprefix("src/mle_rec/"): v for k, v in manifest["files"].items()
             if k.startswith(("src/mle_rec/", "benchmarks/recommendation/"))}
    assert {"decision/__init__.py", "knowledge/__init__.py", "memory.sql"} <= items.keys()
    assert harness.environment()["harness"] == items
    files = study_runner.sources()
    assert all(files[k if k.startswith("benchmarks/") else "src/mle_rec/" + k] == v for k, v in items.items())


@pytest.mark.parametrize("value", [True, float("nan"), 2.0, "0"])
def test_finding_rejects_invalid_delta(value):
    item = dict(round=1, parent=0, ref=1, delta=value, direction="UP", promotion="UNKNOWN")
    with pytest.raises(ValueError, match="invalid finding"):
        stages.validate_finding(item)


def test_grading_is_separate_from_next_view():
    view = dict(inquiry={}, history_directory=["unit-0001"], action_evidence={},
                remaining_budget=dict(result_bytes=8192))
    before = deepcopy(view)
    request = dict(name="acquire", parameters=dict(rounds=[1]))
    def fetch(eid):
        return "EV:one", dict(id=eid)
    def grade(*args):
        return [dict(correct=False)]
    received, checks = inquiry.advance(view, request, 8192, fetch=fetch, grade=grade)
    assert view == before and checks is None and stages.stage(view) == "acquire"
    assert stages.stage(received) == "assess"
    assessment = dict(name="assess", parameters=dict(findings=[dict(direction="UP")]),
                      evidence_ids=["EV:one"])
    designed, checks = inquiry.advance(received, assessment, 8192, fetch=fetch, grade=grade)
    assert stages.stage(designed) == "design" and stages.stage(received) == "assess"
    assert checks == [dict(correct=False)] and "correct" not in json.dumps(designed)
    assert designed["inquiry"]["assessment"] == assessment


def test_clipped_tool_result_does_not_modify_receipt():
    view = dict(action_evidence={}, remaining_budget=dict(result_bytes=1))
    data = [dict(detail="observation")]
    projected, status = tools.project(view, "history", "x", data, 4096)
    assert status == "CLIPPED" and not view["action_evidence"]
    assert data == [dict(detail="observation")]
    assert "value" not in projected["action_evidence"]["EV:action:x"]
