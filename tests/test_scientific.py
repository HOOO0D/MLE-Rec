"""P6.5 engineering checks. No network or accelerator required."""
import csv
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
import subprocess

import pytest

from mle_rec.experiment.recommendation.datasets.benchmark import prepare
from mle_rec.ablation import GROUPS, LocalPolicy, static_skills, transfer
from mle_rec.heldout import evaluate_closed
from mle_rec.schemas import TaskSpec, dump
from mle_rec.skills import METHODS, digest
from mle_rec.statistical_analysis import contrast, describe, generate
from mle_rec.study_runner import freeze, directory, history, read, run_cell, seal

ROOT=Path(__file__).resolve().parents[1]


@pytest.fixture
def mock():
    return replace(TaskSpec.load(ROOT/"configs/tasks/mock.yaml"),max_iterations=2,context_mode="ENHANCED_CONTEXT")


def test_temporal_partitions_and_no_future_vocabulary(tmp_path):
    src=tmp_path/"events.csv"
    with src.open("w",newline="",encoding="utf8") as stream:
        out=csv.writer(stream)
        out.writerow(["user_id","timestamp","parent_asin"])
        for i in range(60):
            items=[3*i,3*i+1,3*i+2,(3*i+3)%180,(3*i+4)%180,(3*i+5)%180 if i else 999]
            for time,item in reversed(list(enumerate(items))):
                out.writerow([i, time,item])
        for j in range(5):
            out.writerow(["tied",0,j])
    public,hidden=tmp_path/"split",tmp_path/"hidden"
    task=TaskSpec.load(prepare(src,public,hidden))
    assert task.protocol["items"]==180
    assert read(hidden/"manifest.json")["boundary_ties"]==1
    assert read(hidden/"manifest.json")["final"]["cold"]==1
    assert str(hidden) not in str(task) and all("labels" not in p for p in task.inputs())
    def rows(path):
        return {r[0]:r[1:] for r in (list(map(int,line.split())) for line in path.read_text().splitlines())}
    train=rows(public/"train.tsv")
    a,b,c=map(rows,(public/"validation.tsv",public/"confirmation.tsv",hidden/"labels.tsv"))
    for uid in c:
        for split in (a,b,c):
            assert len(split[uid][:101])==101 and len(set(split[uid]))==len(split[uid])
        assert a[uid][101:]==train[uid]
        assert b[uid][101:]==train[uid]+[a[uid][0]]
        assert c[uid][101:]==train[uid]+[a[uid][0],b[uid][0]]
    root=tmp_path/"batch"
    freeze(root,task,["G0"],[5],vault=hidden)
    with pytest.raises(ValueError,match="sealed"):
        evaluate_closed(root,hidden)


def test_four_arms_injection_and_freeze(mock,tmp_path,monkeypatch):
    import os
    original=subprocess.check_output
    locked=[]
    def transient(cmd,*args,**kwargs):
        if os.name=="nt" and "update-ref" in cmd and not locked:
            locked.append(True)
            raise subprocess.CalledProcessError(128,cmd)
        return original(cmd,*args,**kwargs)
    monkeypatch.setattr(subprocess,"check_output",transient)
    root=tmp_path/"study"
    batch=freeze(root,mock,["G1","G2","G3","G4"],[67])
    assert os.name!="nt" or locked
    common=None
    for cell in batch["cells"]:
        name=cell["id"]
        state=run_cell(root,name)
        folder=directory(root,cell)/name
        policy=GROUPS[cell["group"]]
        baseline,one,two=history(folder)
        assert len({x["experiment_id"] for x in history(folder)})==3
        assert two["parent_commit"] in (one["git_commit"],baseline["git_commit"])
        assert state["calls"]==0
        assert bool(two["used_skills"])==policy["static"]
        assert bool(two["injection"]["recent"])==policy["memory"]
        assert "episode" in two["new_memory_items"]
        assert not two["skill_event"]
        assert one["injection"]["legal_changes"]==(common or one["injection"]["legal_changes"])
        common=one["injection"]["legal_changes"]
        view=read(next((folder/two["experiment_id"]).glob("research_context*.json")))
        assert "immediate_feedback" in view and not view["experiment_comparison"]
        assert not any(other["id"] in dump(view) for other in batch["cells"] if other!=cell)
        if not policy["memory"]:
            assert not view["retrieved_memory"] and not view["recent_experiments"]
            feedback=read(next((folder/two["experiment_id"]).glob("reflection_context*.json")))
            assert not feedback["retrieved_memory"] and "novelty" not in feedback["outcome"]
    seal(root)
    with pytest.raises(ValueError,match="sealed"):
        run_cell(root,batch["cells"][0]["id"],resume=True)
    assert generate(root,tmp_path/"results")["inference"]=="INCONCLUSIVE"


def test_no_unfrozen_or_partial_batch(mock,tmp_path):
    base=tmp_path/"batch"
    freeze(base,mock,["G0","G1"],[12])
    with pytest.raises(ValueError):
        seal(base)
    (base/"batch.json").write_text("{}")
    with pytest.raises(ValueError,match="changed"):
        run_cell(base,"G0_12")


def test_uniform_draw_is_reproducible_and_finite():
    actions=[dict(file="model.py",variable="STEP_SIZE",value=v) for v in (.2,.4,.8)]
    policy=LocalPolicy(dict(policy="uniform",search_seed=55))
    ctx=dict(legal_changes=actions,task_specification=dict(primary_metric="m",secondary_metrics=[]))
    def samples():
        changes=[]
        for i in range(100):
            policy.draw=i
            changes.append(policy.complete("plan_enhanced",ctx)["change"])
        return changes
    a=samples()
    assert a==samples() and all(x in a for x in actions) and all(x in actions for x in a)


def test_transfer_requires_new_target_and_scoped_advice():
    generic=dict(static_skills()[0],validation_status="ACTIVE",validation_ids=["verified"])
    specific=dict(generic,skill_id="causal",procedure="Check the SASRec causal mask")
    src=dict(provider="p",prompt="p65-finite-v1",research_policy={},source_backbone="SASRec",
             source_dataset="sports",skills=[generic,specific],memory=[dict(id="source")])
    snap=dict(payload=src,sha256=digest(src))
    target=SimpleNamespace(backbone_name="BPR-MF",protocol={},dataset_name="sports")
    assert not transfer(snap,target,"initial","p")["skills"]
    result=transfer(snap,target,"both","p")
    assert len(result["skills"])==1 and result["excluded"]==[["causal",1]]
    assert result["references"][0]["applicability"]=="CROSS_BACKBONE_REFERENCE"
    target.backbone_name="SASRec"
    with pytest.raises(ValueError):
        transfer(snap,target,"memory","p")
    target.dataset_name="different"
    assert transfer(snap,target,"memory","p")["axis"]=="CROSS_DATASET_REFERENCE"
    with pytest.raises(ValueError):
        transfer(snap,target,"skills","different provider")


def test_analysis_pairs_campaigns_not_candidates():
    rows=[dict(method=m,seed=i,value=v) for m,i,v in [("A",1,7),("A",2,4),("B",2,8),("B",1,6),("B",3,9)]]
    result=contrast(rows,"A","B","value")
    assert result["values"]==[-1,4] and result["unmatched"]==[3]
    assert result["ci95"] is None and result["standardized_difference"] is None
    assert describe([None])["mean"] is None
    assert describe(list(range(20)))["ci95"]==describe(list(range(20)))["ci95"]
