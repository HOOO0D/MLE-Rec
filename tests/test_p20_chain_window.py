"""P20 outbound envelope preflight. No network, secrets, or remote model."""
import json
from copy import deepcopy
from types import SimpleNamespace as Obj
from unittest.mock import MagicMock as Mock
import time

import pytest

from mle_rec import actions, agent, campaign, harness, llm


def probe(monkeypatch):
    rates = dict(input=1, output=2)
    settings = lambda: dict(model="fixture-model", usd_per_million=rates)
    for mod in (llm, campaign, agent, harness):
        monkeypatch.setattr(mod, "settings", settings)
    monkeypatch.setattr(agent.os, "environ", {"MLE_REC_ENDPOINT":"https://example.invalid/offline",
                                             "MLE_REC_API_KEY":"local-only-test-credential"})
    task = Obj(provider="openai_compatible", context_bytes=32768, collect_diagnostics=True,
               context_mode="ENHANCED_CONTEXT", gpu_budget={"experiment_seconds":600}, mutation_mode="p7-sampler-v1")
    spec = dict(skill_mode="STATIC", actions=dict(version=actions.VERSION, window=campaign.WINDOW),
                max_api_tokens_if_supported=60000, max_api_calls=12, max_api_estimated_cost=1,
                max_wall_seconds=1200, memory_policy=dict(prompt_bytes=32768), retrieval=dict(mode="legacy"))
    arm = dict(protocol="p7-v15", method_evidence="sampler-evidence-v1", window=campaign.WINDOW,
               memory=True, static=False)
    state = dict(campaign=spec, calls=0, started_at=time.time(), study=dict(comparison=arm))
    actions.configure(spec, state, task)
    r = dict(phase="PROPOSAL", repairs=0, gpu_seconds=0., provider_calls=0, actions=[dict(id="d")])
    logs = []
    db = Obj(history=lambda:[r], save=lambda s,row,event,**kw:logs.append((event,deepcopy(row))))
    manager = Obj(task=task, state=state, db=db, agent=agent.ResearchAgent(agent.OpenAICompatible()),
                  budget=Obj(remaining=lambda:dict(calls=12-state["calls"], seconds=600)),
                  workspace=Obj(policy=Obj(level="L0"), sampling=True))
    manager.agent.provider.sampling = dict(temperature=.5, remote_seed=17)
    manager.charge_call = lambda row,op:harness.ExperimentManager.charge_call(manager,row,op)
    return manager, r, logs


def transport(monkeypatch, payload):
    opened = Mock()
    response = Mock()
    response.read.return_value = json.dumps(payload).encode()
    opened.return_value.__enter__.return_value = response
    monkeypatch.setattr(agent.urllib.request, "build_opener", lambda *a:Obj(open=opened))
    return opened


def test_window_budget_and_original_limits(monkeypatch):
    m, r, _ = probe(monkeypatch)
    spec = m.state["campaign"]
    assert actions.budget(m, r)["decisions"] == 2  # 3 slots, one held for reflection
    assert campaign.exhausted(m.state, [r], reserve=True) is None
    spec["max_api_estimated_cost"] = .001
    assert actions.budget(m, r)["decisions"] < 1
    assert campaign.exhausted(m.state, [r], reserve=True).startswith("COST")
    spec["max_api_estimated_cost"] = 1
    spec["max_api_tokens_if_supported"] = campaign.INPUT_LIMIT + 2047
    assert campaign.exhausted(m.state, [r], reserve=True).startswith("TOKEN")
    spec["max_api_tokens_if_supported"] = 60000
    del spec["actions"]["window"]
    assert campaign.input_reservation(spec) == 40960 and actions.budget(m,r)["decisions"] == 0


def test_compact_reserves_before_send_and_checks_bytes(monkeypatch):
    m, row, logs = probe(monkeypatch)
    opened = transport(monkeypatch, dict(model="fixture-model", usage=dict(prompt_tokens=300,completion_tokens=20),
                       choices=[dict(message=dict(content='{"name":"abstain"}'))]))
    view = dict(text="本地公开意图", tools={"abstain":"{}"}, evidence=[1,2,3])
    run = lambda:campaign.invoke(m,row,actions.OP,lambda:m.agent.act(view))
    assert run() == run() == {"name":"abstain"} and opened.call_count == 1
    event, saved = logs[0]
    receipt, = saved["llm_calls"]
    assert event == "provider_call" and receipt["status"] == "PENDING"
    assert receipt["reserved_input"] == campaign.INPUT_LIMIT and receipt["reserved_output"] == 2048
    data = opened.call_args.args[0].data
    assert json.loads(json.loads(data)["messages"][1]["content"]) == view
    assert len(data) == row["llm_calls"][0]["body_bytes"] <= campaign.BODY_LIMIT
    row["actions"].append(dict(id="next"))
    view.update(text="长" * 5000)
    with pytest.raises(RuntimeError, match="blocked before transport"):
        run()
    assert opened.call_count == 1 and row["llm_calls"][-1]["status"] == "BLOCKED"


@pytest.mark.parametrize("usage,model", [({}, "fixture-model"),
    (dict(prompt_tokens=100,completion_tokens=10),"other"),
    (dict(prompt_tokens=campaign.INPUT_LIMIT+1,completion_tokens=10),"fixture-model")])
def test_untrusted_usage_pauses_before_reissue(monkeypatch, usage, model):
    m, row, logs = probe(monkeypatch)
    opened = transport(monkeypatch, dict(model=model,usage=usage,choices=[dict(message=dict(content="{}"))]))
    for _ in range(2):
        with pytest.raises(campaign.Pause):
            campaign.invoke(m,row,actions.OP,lambda:m.agent.act({}))
    assert m.state["status"] == "PAUSED" and logs[-1][0] == "action_unknown"
    assert opened.call_count == 1 and m.state["calls"] == 1


def test_two_round_meter_and_no_scripted_opt_in(monkeypatch, tmp_path):
    from acceptance.p18_evidence import invoke
    with pytest.raises(SystemExit):
        invoke(tmp_path / "unused", "freeze", "absent", "--protocol", "p7-v15", "--groups", "Active",
               "--seeds", 17, "--rounds", 2, "--scripted", "--request-window", campaign.WINDOW)
    assert not (tmp_path / "unused").exists()
    m, r, _ = probe(monkeypatch)
    m.state["campaign"]["literature"] = dict(mode="snapshot", sources=["europepmc"])
    bills = []
    m.db.history = lambda:[dict(llm_calls=bills)]
    for _ in range(2):
        r["actions"] = []
        view = dict(retrieved_memory={})
        for step in ("diagnose", "search", "read", "submit", "reflect"):
            remaining = actions.budget(m, r)
            if step != "reflect":
                assert remaining["decisions"] >= 1 and step in actions.menu(m.state,view,remaining)
            assert campaign.exhausted(m.state, m.db.history(), reserve=True) is None
            if step == "search":
                view["untrusted_hits"] = ["item"]
            if step == "read":
                view["read_status"] = "OK"
            r["actions"].append(dict(name=step))
            m.state["calls"] += 1
            bills.append(dict(input_tokens=1300, output_tokens=200, estimated_usd=.0017))
    assert campaign.accounting(m.db.history())["tokens"] == 15000
    bills[-1]["input_tokens"] = None
    assert actions.budget(m,r)["decisions"] <= 0
    assert campaign.exhausted(m.state, m.db.history(), reserve=True).startswith("TOKEN")
