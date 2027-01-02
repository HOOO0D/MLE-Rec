"""Reference probabilities, bounded execution and negative cases for p7-sampler-v1."""
from collections import Counter
from dataclasses import replace
import random

import pytest
import torch

from acceptance.p17_sampler import fixture
from acceptance.p9_campaign import reply
from mle_rec.experiment.recommendation.training.train import negative
from mle_rec import sampling as S, v15
from mle_rec import actions, campaign
from mle_rec.agent import ResearchAgent
from mle_rec.novelty import novelty
from mle_rec.p7_integrity import weights, sampling_task
from mle_rec.schemas import fingerprint
from mle_rec.workspace import Workspace

ROWS = [[1,2],[1,3],[1,4],[2,4],[3,4]]
DRAWS = 50_000
TOLERANCE = .01


def draw(exponent, seed=42):
    sampler = S.Sampler(ROWS,4,dict(S.DEFAULT,exponent=exponent),seed,negative,1)
    rng = random.Random(seed)
    samples = [sampler(4,{1,2},rng) for _ in range(DRAWS)]
    return samples,sampler.witness(DRAWS),rng.getstate()


@pytest.mark.parametrize("exponent",S.DOMAIN)
def test_reference_distribution_and_stream(exponent):
    counts = Counter(i for row in ROWS for i in row)
    ids,cdf = S.distribution(4,{1,2},counts,exponent)
    assert list(ids)==[3,4]
    # Eligible train frequencies 2 and 3. Add one before exponentiation.
    p = 3**exponent/(3**exponent+4**exponent)
    assert cdf[0]/cdf[-1]==pytest.approx(p,abs=1e-15,rel=0)
    samples,proof,state = draw(exponent)
    assert set(samples)=={3,4} and abs(samples.count(3)/DRAWS-p)<TOLERANCE
    assert (samples,proof,state)==draw(exponent)
    assert state==draw(0)[2]
    assert (proof["samples"]==proof["uniform"])==(exponent==0)
    assert proof["changed"]>0 if exponent else proof["changed"]==0


def test_one_eligible_full_equal_and_limits():
    assert list(S.distribution(3,{1,3},{2:2_000_000},-1.)[0])==[2]
    with pytest.raises(ValueError):
        S.distribution(2,{1,2},{},1)
    with pytest.raises(ValueError):
        S.Sampler([[1,2]],2,S.DEFAULT,42,negative,1)
    with pytest.raises(ValueError,match="equivalent"):
        S.Sampler([[1,2],[3,4]],4,dict(S.DEFAULT,exponent=1.),42,negative,1)
    single = S.Sampler([[1,2,3],[1,4],[2,4],[1,2]],4,dict(S.DEFAULT,exponent=-1.),42,negative,1)
    assert single(4,{1,2,3},random.Random(7))==4
    for invalid in ((1000,3000,10),(1,8193,10),(2,10,2_000_001)):
        with pytest.raises(ValueError,match="limit"):
            S.limits(*invalid)
    with pytest.raises(ValueError):
        single.witness(0)
    ids,cdf=S.distribution(3,{1},{2:2_000_000,3:1},1.)
    assert list(ids)==[2,3] and list(cdf)==[2_000_001.,2_000_003.]


@pytest.mark.parametrize("value",[True,False,0,-0.,1.01,1e200,float("nan"),float("inf"),"1",
                                 "__import__('os')",None,{},[1]])
def test_invalid_or_empty_change(value):
    with pytest.raises(ValueError):
        S.change_for(dict(file=S.FILE,variable=S.VARIABLE,value=value),S.DEFAULT)


def test_menu_contract_novelty_and_fixed_permissions(tmp_path):
    task=replace(fixture(tmp_path),mutation_mode=S.VERSION)
    sampling_task(task)
    plan=reply("fixed")
    v15.sampling_plan(plan,0)
    proposal=plan["plan_enhanced"]
    agent=ResearchAgent(None)
    view=dict(champion_summary=dict(experiment_id="parent",primary_metric=.1),
              legal_changes=S.options(S.DEFAULT),training_contract=dict(parent=S.DEFAULT))
    change=agent.check_proposal(task,view,proposal)["change"]
    assert change==S.change_for(dict(change,value=1),S.DEFAULT)
    assert not any(c["value"]==0 for c in view["legal_changes"])
    row=dict(change=change,protocol_hash="P",parent_commit="commit")
    old=dict(row,experiment_id="past",change=dict(change,value=1))
    assert novelty(row,[old])["status"]=="EXACT"
    assert novelty(dict(row,parent_commit="other"),[old])["status"]!="EXACT"
    for bad in (dict(change,extra="import"),dict(change,file="train.py"),dict(change,variable="DIM"),
                dict(change,file="score.json",variable="score"),dict(change,code="x"*9000)):
        with pytest.raises(ValueError):
            agent.check_proposal(task,view,dict(proposal,change=bad))
    with pytest.raises(ValueError):
        agent.check_proposal(task,dict(view,legal_changes=[]),proposal)
    with pytest.raises(ValueError):
        agent.check_proposal(replace(task,mutation_mode="NUMERIC_ONLY"),view,proposal)
    with pytest.raises(ValueError):
        sampling_task(replace(task,min_delta=task.min_delta+.00001))
    with pytest.raises(ValueError):
        sampling_task(replace(task,training_config=dict(task.training_config,epochs=2)))


def test_method_inheritance_and_checkpoint_tampering(tmp_path):
    task=replace(fixture(tmp_path),mutation_mode=S.VERSION)
    root=tmp_path/"campaign"
    parent=dict(iteration=0,experiment_id="ref",sampling_contrast=True,parent_commit=None,protocol_hash="P")
    ws=Workspace(root,task)
    parent.update(ws.snapshot(parent,None,None))
    change=S.options(parent["method"])[-1]
    row=dict(iteration=1,experiment_id="child",parent_commit=parent["git_commit"],protocol_hash="P",
             parent_method_sha256=parent["method_sha256"],structured_proposal=dict(change=change),change=change)
    row.update(ws.snapshot(row,parent,change))
    ws.check_method(row,parent)
    assert row["changed_files"]==[S.FILE]
    for key in ("parent_commit","parent_method_sha256","method_sha256"):
        with pytest.raises(ValueError,match="integrity"):
            ws.check_method(dict(row,**{key:"tampered"}),parent)
    with pytest.raises(ValueError):
        ws.check_method(dict(row,method=S.DEFAULT),parent)
    from pathlib import Path
    path=Path(row["source"])/S.FILE
    path.write_bytes(S.artifact(S.DEFAULT))
    with pytest.raises(ValueError,match="integrity"):
        ws.check_method(row,parent)
    path.write_bytes(S.artifact(row["method"]))
    checkpoint=root/"child"/"weights.pt"
    torch.save(dict(sampling=S.binding(row,42),weights={"x":torch.ones(1)}),checkpoint)
    trial=dict(seed=42,checkpoint=str(checkpoint),checkpoint_hash=fingerprint(checkpoint))
    assert weights(root,row,trial)["x"].item()==1
    for key in ("method_sha256","git_commit","parent_commit","protocol_hash","manifest"):
        with pytest.raises(ValueError,match="integrity"):
            weights(root,dict(row,**{key:"other"}),trial)
    with pytest.raises(ValueError):
        weights(root,row,dict(trial,seed=43))
    checkpoint.write_bytes(b"damaged")
    with pytest.raises(ValueError,match="checkpoint changed"):
        weights(root,row,trial)


def test_duplicate_submission_and_operation_key():
    row=dict(phase="PROPOSAL",repairs=0,parent_commit="C",parent_method_sha256="M",
             submission="already-bound",actions=[dict(id="step")])
    key=campaign.call_key(row,actions.OP)
    assert key!=campaign.call_key(dict(row,parent_method_sha256="other"),actions.OP)
    assert key!=campaign.call_key(dict(row,parent_commit="other"),actions.OP)
    with pytest.raises(ValueError,match="second submission forbidden"):
        actions.submit(None,row,None,{},None,{})


def test_future_item_remains_eligible_and_legacy_order():
    # A future positive (3) remains legal. The sampler never receives a future split.
    sampler=S.Sampler(ROWS,4,dict(S.DEFAULT,exponent=1.),42,negative,1)
    assert set(sampler(4,{1,2},random.Random(seed)) for seed in range(50))=={3,4}
    uniform=S.Sampler(ROWS,4,S.DEFAULT,42,negative,1)
    a,b=random.Random(42),random.Random(42)
    for seen in ROWS:
        assert uniform(4,set(seen),a)==negative(4,set(seen),b)
    assert a.getstate()==b.getstate()
