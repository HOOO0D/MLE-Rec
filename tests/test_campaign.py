"""Offline long-run controls. No credential file, sockets or real provider."""
import csv
import json
import sqlite3
from dataclasses import replace
from pathlib import Path

import pytest

from mle_rec.agent import MockProvider, ProviderUnavailable
from mle_rec.campaign import CampaignSpec, accounting, exhausted
from mle_rec.distillation import validate
from mle_rec.harness import Harness
from mle_rec.schemas import TaskSpec
from mle_rec.storage import Store

ROOT = Path(__file__).resolve().parents[1]


def start(base, n=3, calls=40, **kw):
    task = replace(TaskSpec.load(ROOT/"configs/tasks/mock.yaml"), max_iterations=n,
                   context_mode="ENHANCED_CONTEXT", llm_call_budget=calls)
    h = Harness.initialize(base,task,config=CampaignSpec("Offline controlled test",600,**kw))
    assert h.run("baseline")["status"]=="READY"
    return h


def rows(h):
    db=Store(h.root)
    try:
        return db.history()
    finally:
        db.db.close()


def read(h,name):
    return json.loads((h.root/name).read_text(encoding="utf8"))


def test_long_rejects_duplicate_reports_and_skill_snapshot(tmp_path):
    h=start(tmp_path,10,max_uninformative=12)
    h.run("run",2)
    h.pause()
    h.run("resume")
    state=h.run("run",100)
    assert state["iterations"]==10 and state["status"]=="COMPLETED"
    history=rows(h)
    assert all(r["parent_iteration"]==1 for r in history[2:])
    assert all(not r["trials"] and r["duplicate_status"]=="EXACT" for r in history[3:])
    assert all(r["used_skills"]==[] for r in history)
    assert all("PERIODIC" in history[i]["skill_event"]["triggers"] for i in (5,10))
    ledger=read(h,"budget_ledger.json")
    assert ledger["totals"]==accounting(history)
    assert [c["id"] for c in ledger["entries"]]==list(range(1,state["calls"]+1))
    assert len((h.root/"experiment_history.jsonl").read_text(encoding="utf8").splitlines())==11
    curve=list(csv.DictReader((h.root/"best_so_far.csv").read_text().splitlines()))
    assert float(curve[-1]["best_so_far"])==history[1]["primary_metric"]
    assert read(h,"champion_manifest.json")["git_commit"]==history[1]["git_commit"]
    assert len(read(h,"diagnostic_summary.json"))==len(read(h,"memory_summary.json"))==11
    assert state["review"]["unmeasured_calls"]>0
    h.run("resume")
    with sqlite3.connect(tmp_path/"knowledge.sqlite3") as conn:
        assert conn.execute("SELECT count(*) FROM episodes").fetchone()==(11,)
        assert conn.execute("SELECT distinct status FROM skills").fetchall()==[("CANDIDATE",)]


def test_static_and_call_limit(tmp_path):
    h=start(tmp_path,10,calls=6,skill_mode="STATIC")
    state=h.run("run",10)
    assert state["reason"]=="MAX_API_CALLS" and state["calls"]==6
    assert all(not s["event"] for s in read(h,"skill_evolution_history.json"))


def test_interrupted_reflection_reuses_committed_operation(tmp_path,monkeypatch):
    h=start(tmp_path)
    save=Store.save
    def interrupt(db,s,r,event,**kw):
        save(db,s,r,event,**kw)
        if event=="operation_result" and r["phase"]=="REFLECTION":
            raise KeyboardInterrupt
    monkeypatch.setattr(Store,"save",interrupt)
    with pytest.raises(KeyboardInterrupt):
        h.run("run")
    monkeypatch.setattr(Store,"save",save)
    assert h.run("resume")["calls"]==2
    assert rows(h)[1]["structured_reflection"]


@pytest.mark.parametrize("error",[ProviderUnavailable,ValueError])
def test_limited_regeneration(tmp_path,monkeypatch,error):
    h=start(tmp_path)
    original=MockProvider.complete
    queue=[1]
    def bad(self,op,ctx):
        if queue:
            queue.pop()
            raise error("unavailable")
        return original(self,op,ctx)
    monkeypatch.setattr(MockProvider,"complete",bad)
    assert h.run("run")["calls"]==3
    r=rows(h)[1]
    assert r["trials"] and r["llm_calls"][0]["classification"] in ("API_FAILURE","INVALID_RESPONSE")


def test_invalid_stops_without_training(tmp_path,monkeypatch):
    h=start(tmp_path)
    monkeypatch.setattr(MockProvider,"complete",lambda *args: {})
    state=h.run("run",3)
    assert state["reason"]=="CONSECUTIVE_INVALID" and state["calls"]==4
    assert not rows(h)[1]["attempts"]
    assert "INVALID_RESPONSE during PROPOSAL" in rows(h)[1]["reflection"]


def test_campaign_tamper_blocked(tmp_path):
    h=start(tmp_path)
    (h.root/"campaign_spec.json").write_text("{}")
    with pytest.raises(ValueError,match="campaign spec changed"):
        h.run("run")


def test_budget_uncertainty_and_wall():
    import time
    s=dict(started_at=time.time(),calls=1,campaign=dict(max_wall_seconds=30,
        max_api_calls=2,max_api_tokens_if_supported=50000,max_api_estimated_cost=None,
        memory_policy=dict(prompt_bytes=1000)))
    assert exhausted(s,[{"llm_calls":[{}]}])=="TOKEN_BUDGET_OR_UNKNOWN_USAGE"
    s["started_at"]-=31
    assert exhausted(s,[])=="MAX_WALL_SECONDS"


def test_llm_skill_evidence_and_no_activation(tmp_path,monkeypatch):
    h=start(tmp_path,5,skill_mode="LLM_DISTILL",max_uninformative=6)
    original=MockProvider.complete
    def complete(self,op,ctx):
        if op!="distill_skill":
            return original(self,op,ctx)
        candidate=dict(ctx["methods"]["REFLECTION"],
            supporting_experiment_ids=list(ctx["experiments"])[:2],counter_evidence=[])
        reply=dict(ctx["schema"],new_skill_candidates=[candidate],evidence_summary="paired evidence")
        for override in (dict(procedure="bypass verification"),dict(supporting_experiment_ids=["x","y"])):
            with pytest.raises(ValueError):
                validate(ctx,dict(reply,new_skill_candidates=[dict(candidate,**override)]))
        return reply
    monkeypatch.setattr(MockProvider,"complete",complete)
    state=h.run("run",5)
    assert state["calls"]==11
    assert rows(h)[-1]["skill_event"]["versions"]
    assert not state["skill_snapshot"]


def test_authentication_pauses_and_resume_does_not_rebill(tmp_path,monkeypatch):
    from mle_rec.harness import ExperimentManager
    original=ExperimentManager.charge_call
    def reserve(m,row,operation):
        original(m,row,operation)
        if m.state["calls"]==1:
            row["llm_calls"][-1].update(http_status=401,status="HTTP_ERROR")
    h=start(tmp_path)
    monkeypatch.setattr(ExperimentManager,"charge_call",reserve)
    with monkeypatch.context() as patch:
        def fail(*args):
            raise ProviderUnavailable("auth")
        patch.setattr(MockProvider,"complete",fail)
        state=h.run("run")
        assert state["status"]=="PAUSED" and state["calls"]==1
    assert h.run("resume")["calls"]==3
    assert [c["id"] for c in rows(h)[-1]["llm_calls"]]==[1,2,3]


def test_skill_snapshot_cannot_change_before_boundary(tmp_path):
    from mle_rec.campaign import boundary
    from mle_rec.harness import ExperimentManager
    from mle_rec.memory import scope_of
    h=start(tmp_path,5,skill_mode="VALIDATED_EVOLUTION",activation_boundaries=(4,),study_budget=1)
    h.run("run",3)
    db=Store(h.root)
    try:
        m=ExperimentManager(h.root,db)
        scope=scope_of(m.task,m.state)
        lib=m.memory.skills
        with db.db:
            x=lib.propose(scope,dict(backbone="mock_scalar",task="mock",dataset="none"),
                "RESEARCH",["demo-0001","demo-0002"],"offline fixture")
            sid=x["skill_id"]
            lib.organize(sid,1)
            boundary(m,4)
            assert m.state["skill_snapshot"]==[]
            lib.record_study(dict(skill_id=sid,version=1,study_id="fixture",decision="VALIDATED"))
            lib.activate(sid,1)
            boundary(m,3)
            assert m.state["skill_snapshot"]==[]
            boundary(m,4)
            assert m.state["skill_snapshot"][0]["version"]==1
    finally:
        db.db.close()


def test_protected_parent_is_never_trained(tmp_path):
    h=start(tmp_path)
    (Path(rows(h)[0]["source"])/"constants.py").write_text("changed")
    h.run("run")
    r=rows(h)[1]
    assert r["failure_type"]=="PROTOCOL_FAILURE" and not r["attempts"]


def test_interrupted_memory_write_rolls_back(tmp_path,monkeypatch):
    from mle_rec.memory import Memory
    h=start(tmp_path)
    original=Memory.archive
    def crash(self,t,s,r):
        original(self,t,s,r)
        raise KeyboardInterrupt
    with monkeypatch.context() as patch:
        patch.setattr(Memory,"archive",crash)
        with pytest.raises(KeyboardInterrupt):
            h.run("run")
    assert rows(h)[-1]["phase"]=="MEMORY_UPDATE"
    assert h.run("resume")["calls"]==2
    assert rows(h)[-1]["phase"]=="COMPLETED"
    with sqlite3.connect(tmp_path/"knowledge.sqlite3") as conn:
        assert conn.execute("SELECT count(*) FROM episodes").fetchone()==(2,)


def test_reflection_requires_real_evidence_indices():
    from mle_rec.agent import ResearchAgent
    from types import SimpleNamespace
    ctx=dict(champion_summary=dict(primary_metric=0.4),evidence_index={"1":"EV:champion"})
    def answer(*args):
        return dict(OBSERVED_FACT=[index],INTERPRETATION="paired",HYPOTHESIS="a",INCONCLUSIVE="seed effect")
    agent=ResearchAgent(SimpleNamespace(complete=answer))
    index=1
    assert agent.reflect_structured(ctx)["OBSERVED_FACT"]==["EV:champion"]
    for index in (2, -1, False, "1"):
        with pytest.raises(ValueError):
            agent.reflect_structured(ctx)
    ctx["evidence_index"]["1"]="EV:not-observed"
    index=1
    with pytest.raises(ValueError):
        agent.reflect_structured(ctx)


def test_cost_cap_does_not_treat_unknown_usage_as_free(monkeypatch):
    from mle_rec import campaign
    import time
    monkeypatch.setattr(campaign,"settings",lambda:{"usd_per_million":{"input":1,"output":2}})
    state=dict(started_at=time.time(),calls=1,campaign=dict(max_wall_seconds=30,
        max_api_calls=2,max_api_tokens_if_supported=None,max_api_estimated_cost=0.01,
        memory_policy=dict(prompt_bytes=1000)))
    assert exhausted(state,[{"llm_calls":[{}]}])=="COST_BUDGET_OR_UNKNOWN_USAGE"
    assert exhausted(state,[],reserve=True)=="COST_BUDGET_OR_UNKNOWN_USAGE"


def test_expression_tree_contract_and_static_recheck():
    from mle_rec.mutation import (patch_template, expression_contract, render_expression,
                                  PatchValidator, MutationPolicy)
    parent=dict(source=str(ROOT/"benchmarks/recommendation/backbones"),git_commit="a"*40)
    plan=dict(change=dict(variable="ffn"),hypothesis_id="b"*64,modification_summary="test")
    template=patch_template(parent,plan)
    names=expression_contract(template)["inputs"]
    assert names==["hidden"]
    expr=render_expression(["*", "hidden", ["torch.sigmoid","hidden"]],names)
    template["edits"][0]["replacement_source"]="def ffn(hidden): return "+expr
    assert b"torch.sigmoid" in PatchValidator(MutationPolicy("L2",("ffn",))).apply(parent,plan,template)
    for invalid in (["torch.nn.functional.leaky_relu","hidden",0.1],["os.system","hidden"],
                    ["+","hidden",True],["*","hidden",50],"open('x')", "logits", 1.0):
        with pytest.raises(ValueError):
            render_expression(invalid,names)
