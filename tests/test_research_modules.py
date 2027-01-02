"""Research interfaces, visibility and independent activation across package boundaries."""
from copy import deepcopy
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from mle_rec import actions, agent, distillation, learned, memory, retrieval, skills
from mle_rec.agent.researcher import ResearchAgent
from mle_rec.knowledge import archive, history, tools
from mle_rec.memory import archive as writes, history as reads
from mle_rec.memory.index import CosineIndex
from mle_rec.memory.store import Memory
from mle_rec.skills import induction, lifecycle
from mle_rec.skills.distillation import prepare
from mle_rec.skills.library import SkillLibrary
from mle_rec.tools.local import local_tool
from mle_rec.tools.projection import project


@pytest.mark.regression
def test_old_paths_share_implementations():
    assert agent.ResearchAgent is ResearchAgent
    assert memory.Memory is Memory
    assert skills.SkillLibrary is SkillLibrary
    assert retrieval.CosineIndex is CosineIndex
    assert archive.archive is writes.archive
    assert history.packet is reads.packet
    assert tools.local_tool is actions.local_tool is local_tool
    assert tools.project is project
    assert learned.prepare is induction.prepare
    assert learned.due is lifecycle.due
    assert distillation.prepare is prepare


@pytest.mark.integration
def test_researcher_delegates_one_decision_without_executing_it():
    from mle_rec.decision.stages import OP

    provider = Mock(spec=["complete"])
    view = {"history_directory": []}
    decision = {"name": "abstain", "parameters": {}}
    provider.complete.return_value = decision
    assert ResearchAgent(provider).act(view) == decision
    provider.complete.assert_called_once_with(OP, view)


@pytest.mark.security
@pytest.mark.parametrize("name", ["memory", "skills", "history", "recall"])
def test_memory_off_rejects_before_query(monkeypatch, name):
    state = {"campaign": {"actions": {"skills": True}, "retrieval": {"mode": "off"}}}
    view = {"remaining_budget": {"decisions": 3, "tools": 2}}
    query = Mock()
    monkeypatch.setattr(actions, "local_tool", query)
    with pytest.raises(ValueError, match="disabled tool"):
        actions.observe(SimpleNamespace(state=state), {}, {}, view, {}, dict(name=name, parameters={}))
    query.assert_not_called()


@pytest.mark.security
def test_clipped_history_does_not_mutate_or_deliver_private_receipt():
    view = {"remaining_budget": {"result_bytes": 16}, "action_evidence": {}}
    data = {"measurement": "x" * 40}
    before = deepcopy((view, data))
    projected, status = project(view, "history", "1", data, 8192)
    assert (view, data) == before
    assert status == "CLIPPED"
    assert projected["action_evidence"]["EV:action:1"] == dict(tool="history", status=status)


@pytest.mark.security
@pytest.mark.parametrize("status,ids", [("CANDIDATE", ["s"]), ("VALIDATED", [])])
def test_no_activation_without_independent_validation(monkeypatch, status, ids):
    library = SkillLibrary(None)
    monkeypatch.setattr(library, "get", lambda *_: dict(validation_status=status, validation_ids=ids))
    with pytest.raises(ValueError, match="independent validation required"):
        library.activate("method", 1)
