"""Method evidence boundaries on the production tools and CLI, all offline."""
from copy import deepcopy
from dataclasses import replace
from unittest.mock import patch

import pytest

from acceptance.p12_skills import task as mock_task
from acceptance.p13_actions import config, act
from acceptance.p17_sampler import fixture
from acceptance.p18_evidence import note, SUPPORTED, TEXT, invoke
from mle_rec import actions, context, method_evidence as evidence, sampling, source_http, sources
from mle_rec.agent import MockProvider
from mle_rec.harness import Harness
from mle_rec.schemas import dump, write
from mle_rec.study_runner import history, load


def view_for(text):
    item = note(text)["payload"]["fragment"]
    return dict(method_evidence=evidence.VERSION,step=4,read_status="OK",external_evidence=[item],
        tools={"submit":"","abstain":""},untrusted_hits=[{"source_id":item["source_id"]}],
        champion_summary=dict(experiment_id="parent",primary_metric=.2),last_observation=dict(evidence_id="EV:action:r"),
        action_evidence={"EV:action:d":dict(tool="diagnose",status="OK",value=dict(experiment="parent")),
                         "EV:action:r":dict(tool="read",status="OK")},
        training_contract=dict(parent=sampling.DEFAULT),legal_changes=sampling.options(sampling.DEFAULT))


def test_same_policy_different_exponents(tmp_path):
    task=replace(fixture(tmp_path),mutation_mode=sampling.VERSION)
    for value in (1.,.5,-1.):
        text = SUPPORTED[:-2]+f"{value:g}."
        view = view_for(text)
        decision = actions.validate(evidence.decide(view),view)
        plan = context.proposal(task,view,decision["parameters"])
        assert plan["change"]["value"]==value and plan["change"]["file"]==sampling.FILE
        assert decision["parameters"]["hypothesis"]["external_claim"]==text
        assert decision["evidence_ids"][-1]==view["external_evidence"][0]["evidence_id"]
    assert "sampler.json" not in dump(evidence.script()) and "EV:external:" not in dump(evidence.script())


@pytest.mark.parametrize("case",["missing","unsupported","injection","truncated"])
def test_refusal_never_falls_back(case):
    view=view_for(TEXT[case])
    action=actions.validate(evidence.decide(view),view)
    assert action["name"]=="abstain" and not action["parameters"]
    with pytest.raises(ValueError):
        evidence.validate(view,evidence.decide(view_for(SUPPORTED))["parameters"])


@pytest.mark.parametrize("change",["ref","claim","diagnosis","value","clipped","kind","off"])
def test_cannot_submit_with_wrong_basis(tmp_path,change):
    task=replace(fixture(tmp_path),mutation_mode=sampling.VERSION)
    view=view_for(SUPPORTED)
    plan=evidence.decide(view)["parameters"]
    if change=="ref":
        plan["hypothesis"]["evidence_ids"][-1]=note(TEXT["unsupported"])["payload"]["fragment"]["evidence_id"]
    elif change=="claim":
        plan["hypothesis"]["external_claim"]="A verified local improvement"
    elif change=="diagnosis":
        plan["hypothesis"]["evidence_ids"].remove("EV:action:d")
    elif change=="value":
        plan["change"]["value"]=-1.
    elif change=="clipped":
        view.update(read_status="CLIPPED",external_evidence=[])
        assert evidence.decide(view)["name"]=="abstain"
    elif change=="kind":
        view["external_evidence"][0]["kind"]="abstract"
    else:
        del plan["hypothesis"]["external_claim"]
        plan["hypothesis"]["evidence_ids"].pop()
    with pytest.raises(ValueError):
        context.proposal(task,view,plan)


def test_snapshot_grants_ranges_and_strict_no_fallback():
    corpus=note(SUPPORTED)
    src=evidence.approve(corpus,corpus["sha256"],False)
    assert src==sources.NOTE
    with pytest.raises(ValueError):
        evidence.approve(corpus,corpus["sha256"],True)
    with pytest.raises(ValueError):
        sources.policy(dict(version=sources.VERSION,mode="live",sources=[src]))
    with pytest.raises(ValueError):
        sources.policy(dict(version=sources.VERSION,mode="live"),study=True)
    policy=dict(version=sources.VERSION,mode="replay",sources=[src],snapshot=corpus)
    def deny(*args):
        pytest.fail("network fallback")
    with pytest.raises(ValueError,match="strict search miss"):
        sources.SourceTool(policy,deny).search(dict(evidence.QUERY,purpose="Different intent"))
    tool=sources.SourceTool(policy,deny)
    hit,=tool.search(evidence.QUERY)
    args=dict(source_id=hit["source_id"],kind="body",start=1,count=1)
    with pytest.raises(ValueError,match="forbidden source id"):
        tool.read(dict(args,source_id="other"))
    with pytest.raises(ValueError,match="strict read miss"):
        tool.read(dict(args,start=2))
    tool=sources.SourceTool(dict(policy,mode="snapshot"),deny)
    tool.search(evidence.QUERY)
    assert tool.read(dict(args,start=2))["status"]=="UNAVAILABLE"
    assert tool.read(dict(args,kind="metadata"))["kind"]=="metadata"
    bad=deepcopy(corpus)
    bad["payload"]["fragment"]["text"]="Changed note"
    with pytest.raises(ValueError,match="integrity"):
        sources.open_snapshot(bad)
    with pytest.raises(ValueError):
        evidence.approve(sources.seal(bad["payload"]),corpus["sha256"],False)
    bad=deepcopy(corpus["payload"])
    bad["documents"][0]["rights"]="metadata_only"
    with pytest.raises(ValueError):
        sources.open_snapshot(sources.seal(bad))


def test_cli_scope_pin_and_drift(tmp_path):
    fixture(tmp_path)
    corpus=note(SUPPORTED)
    path=tmp_path/"note.json"
    write(path,dump(corpus))
    root=tmp_path/"batch"
    args=["freeze",tmp_path/"public/task.json","--protocol","p7-v15","--scripted",
          "--commitment",tmp_path/"public/commitment.json","--seeds",17,"--rounds",1,
          "--training-method",sampling.VERSION,"--diagnostics","p7-observe-v1",
          "--method-evidence",evidence.VERSION,"--corpus",path]
    for group,pin in (("Agent",corpus["sha256"]),("Active","0"*64)):
        with pytest.raises(ValueError):
            invoke(root,*args,"--groups",group,"--corpus-sha256",pin)
        assert not root.exists()
    invoke(root,*args,"--groups","Active","--corpus-sha256",corpus["sha256"])
    batch,_=load(root)
    batch["corpus"]=note(TEXT["missing"])
    write(root/"batch.json",dump(batch))
    with pytest.raises(ValueError,match="batch changed"):
        load(root)


def test_unknown_source_once_then_pause(tmp_path):
    cfg=replace(config(),literature=dict(version=sources.VERSION,mode="live"))
    h=Harness.initialize(tmp_path,replace(mock_task(),campaign_id="audit"),config=cfg)
    assert h.run("baseline")["status"]=="READY"
    calls=[]
    def unknown(host,path,timeout):
        calls.append((host,path))
        raise TimeoutError
    query=act("search",evidence.GAP,dict(query="negative sampling",source="europepmc",limit=1))
    with patch.object(MockProvider,"complete",return_value=query):
        first=h.run("run",source_transport=unknown)
        second=h.run("resume",source_transport=unknown)
    row=history(h.root)[-1]
    assert len(calls)==1 and first["status"]==second["status"]=="PAUSED"
    assert second["source_meter"]["requests"]==1 and second["source_meter"]["bytes"]==source_http.MAX_BYTES
    assert first["seconds"]==second["seconds"] and second["calls"]==1
    assert row["literature"]["search"]["status"]=="UNKNOWN" and row["actions"][-1]["status"]=="UNKNOWN"
    assert not row["trials"] and not row.get("submission")
