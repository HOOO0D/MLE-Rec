from copy import deepcopy
from types import SimpleNamespace

import numpy as np
import pytest

from mle_rec.experiment.recommendation.evaluation import evaluate
from mle_rec import actions, observations
from mle_rec.diagnostics import DatasetProfiler, P7Search, P7_VERSION
from mle_rec.schemas import dump, fingerprint


def tiny(tmp_path):
    train, search = tmp_path/"train.tsv", tmp_path/"search.tsv"
    train.write_text("0 5 6\n1 7 8 9 10\n2 11 12\n3 13 14 15 16\n4 1 2\n5 3 4\n")
    search.write_text("3\t1 12\t13 14 15 16\n0\t1 7\t5 6\n2\t1 6\t11 12\n1\t1 5\t7 8 9 10\n")
    protocol = dict(split="validation", ranking="full-unseen-train-catalog", k=10,
                    users=6, items=16, tie_break="item_id", validation_users=4)
    _, groups = DatasetProfiler().profile(train, protocol, p7=True)
    assert groups["head"]==[1,2,3,4] and groups["activity_cut"]==2
    return search, protocol, groups


def projected(tmp_path, variant):
    path, protocol, groups = tiny(tmp_path)
    observer = P7Search(groups)

    def score(users, catalog):
        batch = np.zeros((len(users), len(catalog)))
        for values, uid in zip(batch, users, strict=True):
            tail = [7,5,6,12][uid]
            values[[0,tail-1]] = -1
            if uid%2 == variant:
                values[0 if variant==0 else tail-1] = 1
        return batch

    means, users = observer.measure(evaluate, path, protocol, score)
    assert (means,users) == evaluate.measure(path,protocol,score)
    diag = dict(observer.finish(), training_diagnostics=dict(epochs=[
        dict(training_loss=1.,optimizer_steps=3,epoch=i) for i in range(1,7)]),
        gradient_statistics=dict(samples=1,global_gradient_l2_norm=.8), binding="test")
    value = observations.summary(dict(random_seeds=[42],trials=[dict(seed=42,metrics=means)],
                                      diagnostics={"42":diag}))["42"]
    assert len(value["last_epochs"])==4 and value["total_updates"]==18
    assert value["last_epochs"][0]["epoch"]==3
    return value


def test_equal_overall_opposite_subgroups(tmp_path):
    a, b = [projected(tmp_path, variant) for variant in (0,1)]
    assert a["search"] == b["search"] == {"NDCG@10":.5/(1+1/np.log2(3)), "Recall@10":.25, "Hit@10":.5}
    for sample, group, hits in [(a,"less_active","head"),(b,"active","tail")]:
        g = sample["groups"]
        assert g["less_active"]["coverage"]==.5 and g["active"]["coverage"]==1.
        for name in ("active","less_active"):
            assert g[name]["metrics"]["Recall@10"]==(.5 if name==group else 0)
        for name in ("head","tail"):
            assert g[name]["users"]==g[name]["targets"]==4 and g[name]["share"]==.5
            assert g[name]["recall"]==(.5 if name==hits else 0)


def test_stable_ties_seen_mask_empty_and_low_support(tmp_path):
    path, p, groups = tiny(tmp_path)
    path.write_text("0\t11 12\t5 6\n2\t9 10\t11 12\n")
    p.update(validation_users=2)
    observer = P7Search(groups)
    score = lambda users, items: np.zeros((len(users), len(items)))
    means, _ = observer.measure(evaluate, path, p, score)
    g = observer.result["groups"]
    assert means["Recall@10"] == g["tail"]["recall"] == 1.
    assert means["NDCG@10"] == pytest.approx((1/np.log2(10)+1/np.log2(11))/(1+1/np.log2(3)))
    assert g["active"]["metrics"] is None and g["active"]["missing"]=="empty"
    assert g["head"]["recall"] is None and g["head"]["share"]==0
    path.write_text("0\t1 11 12\t5 6\n1\t6\t7 8 9 10\n")
    observer.measure(evaluate,path,p,score)
    g = observer.result["groups"]
    assert g["head"]["recall"] is None and g["head"]["missing"]=="fewer than two users"
    assert g["tail"]["share"]==.75 and g["tail"]["recall"]==1.
    assert g["active"]["metrics"] is None


@pytest.mark.parametrize("case",["nan","inf","prefix","cold","seen","uid"])
def test_invalid_search(tmp_path,case):
    path, p, groups = tiny(tmp_path)
    p["validation_users"]=1
    path.write_text(dict(prefix="0\t1 7\t6 5",cold="0\t17\t5 6",seen="0\t5\t5 6",
                         uid="6\t1\t5 6").get(case,"0\t1\t5 6"))
    with pytest.raises(ValueError):
        P7Search(groups).measure(evaluate,path,p,lambda u,c: np.full((1,16),float(case) if case in
                                                                   ("nan","inf") else 0.))


def rows():
    parent = dict(experiment_id="c-0000",iteration=0,protocol_hash="P",campaign_id="c",phase="COMPLETED",
        random_seeds=[42,43], training_config=dict(model="mf"), metric_name="NDCG@10",parameters=1,
        trials=[dict(seed=seed, metrics={"NDCG@10":.25}) for seed in (42,43)],
        git_commit="A", verification=dict(G4=dict(status="PASS",failed_checks=[])),promotion_status="BASELINE")
    row = dict(deepcopy(parent), experiment_id="c-0001",iteration=1,parent_commit="A",parent_experiment_id="c-0000",
        promotion_status="REJECTED", failure_type="PERFORMANCE_FAILURE",reason="private reason",
        confirmation=[{"secret":123}],verification=dict(G4=dict(status="FAIL",failed_checks=["paired_seeds"])),
        trials=[dict(seed=42, metrics={"NDCG@10":.125})])
    return row,parent


def test_comparison_partial_failure_no_confirm_or_unmatched_zero():
    row, parent = rows()
    value = observations.compare(row,parent)
    assert value["per_seed_delta"]=={"42":{"NDCG@10":-.125}} and value["unpaired"]==[43]
    assert not value["both_passed_G4"] and value["failed_checks"]=={"G4":["paired_seeds"]}
    assert not any(x in dump(value) for x in ("private reason","secret","confirmation\":"))
    assert observations.summary(row)=={"42":{"status":"NOT_COLLECTED"},"43":{"status":"NO_COMPLETED_TRAINING"}}
    for change in (dict(protocol_hash="Q"),dict(parent_commit="B"),dict(trials=[]),
                   dict(random_seeds=[43,42]),dict(campaign_id="other")):
        bad = observations.compare(dict(row,**change),parent)
        assert bad["status"]=="NOT_COMPARABLE" and bad["reasons"] and "per_seed_delta" not in bad


def test_visibility_and_tool_arguments():
    row,parent = rows()
    view = dict(observation_protocol=P7_VERSION, tools={"diagnose":"", "compare":""}, retrieved_memory={},
                champion_summary=dict(primary_metric=.1))
    cmd = dict(name="diagnose",purpose="Read parent",parameters={"id":"EV:champion"},evidence_ids=["EV:champion"])
    assert actions.validate(cmd,view)==cmd
    for key in ("file","query","seed"):
        with pytest.raises(ValueError):
            actions.validate(dict(cmd,parameters=dict(cmd["parameters"], **{key:"arbitrary"})),view)
    manager = SimpleNamespace(task=SimpleNamespace(campaign_id="c"),
        state=dict(active=2,champion=0,baseline="c-0000",protocol_hash="P"),
        db=SimpleNamespace(get=lambda i:row))
    current = dict(iteration=2,phase="PROPOSAL",parent_iteration=0,protocol_hash="P")
    for eid,scope in [("d-0001","SAME_SCOPE"), ("c-0002","SAME_SCOPE"),("c-0001","CONTEXT_REFERENCE"),
                      ("c-0003","SAME_SCOPE")]:
        view["retrieved_memory"]["experiments"]=[dict(evidence_id="EV:memory:1",id=eid,applicability=scope)]
        with pytest.raises(ValueError):
            observations.observe(manager,current,view,"diagnose","EV:memory:1")
    for change in (dict(hidden=True),dict(sealed=True),dict(protocol_hash="Q"),dict(phase="TRAINING")):
        manager.db.get = lambda i: dict(parent,**change)
        with pytest.raises(ValueError):
            observations.observe(manager,current,view,"diagnose","EV:champion")


@pytest.mark.parametrize("change",["weights","profile","seed","search","artifact","inputs"])
def test_integrity(tmp_path,change):
    row,_ = rows()
    folder = tmp_path/row["experiment_id"]
    state = dict(protocol_hash="P", campaign_hash="C", profile_files={})
    for name in ("dataset_groups.json","dataset_profile.json"):
        (tmp_path/name).write_text("{}")
        state["profile_files"][name]=fingerprint(tmp_path/name)
    diag = {}
    row["diagnostics"]={"42":diag}
    for stage,prefix in (("train","train"),("evaluate","eval")):
        job = folder/(stage+"-abc")
        job.mkdir(parents=True)
        path = job/"diagnostics.json"
        path.write_text(dump({stage:1}))
        diag[stage]=1
        diag[prefix+"_artifact"]=str(path.relative_to(tmp_path))
        diag[prefix+"_artifact_sha256"]=fingerprint(path)
    weights = folder/"train-abc"/"weights.pt"
    weights.write_bytes(b"weights")
    row["checkpoint_hash"]=row["trials"][0]["checkpoint_hash"]=fingerprint(weights)
    observations.bind(state,row,42)
    observations.verify(tmp_path,state,row)
    if change=="weights":
        weights.write_bytes(b"changed")
    if change=="profile":
        (tmp_path/"dataset_groups.json").write_text("[]")
    if change=="seed":
        row["diagnostics"]["43"]=row["diagnostics"].pop("42")
    if change=="search":
        row["trials"][0]["metrics"]["NDCG@10"]=.5
    if change=="artifact":
        path.write_text("{}")
    if change=="inputs":
        row["protocol_hash"]=state["protocol_hash"]="another"
    with pytest.raises(ValueError,match="integrity"):
        observations.verify(tmp_path,state,row)


@pytest.mark.parametrize("result_cap,context_cap",[(512,32768),(8192,1024)])
def test_bounded_delivery_and_no_replay_charge(monkeypatch,result_cap,context_cap):
    state = dict(campaign=dict(actions=dict(diagnostics=P7_VERSION),retrieval=dict(mode="off")))
    costs, dispatched = [], []
    m = SimpleNamespace(state=state,task=SimpleNamespace(context_bytes=context_cap,experiment_timeout=30,
            gpu_budget={"experiment_seconds":100}),db=SimpleNamespace(save=lambda *a,**kw:None),
            budget=SimpleNamespace(remaining=lambda:dict(seconds=100),settle=lambda r,s:costs.append(s)))
    view = dict(action_evidence={},retrieved_memory={},remaining_budget=dict(result_bytes=result_cap,
                decisions=2,tools=1),champion_summary=dict(primary_metric=.2))
    action = dict(name="diagnose",parameters=dict(id="EV:champion"))
    row = dict(protocol_hash="P",experiment_id="c-0002",parent_commit="A",gpu_seconds=0.)
    step = dict(id="1",input="I")

    def expensive(*args):
        dispatched.append(1)
        return dict(value="x"*2000)

    monkeypatch.setattr(actions,"local_tool",expensive)
    for _ in range(2):
        actions.observe(m,row,{},view,step,action)
        assert step["status"]=="CLIPPED" and "xxxxx" not in dump(row["action_view"])
        assert all("value" not in item for item in row["action_view"]["action_evidence"].values())
    assert len(dispatched)==len(costs)==1 and costs[0]==step["seconds"]
    step["diagnose"]["result"]["value"]="changed"
    with pytest.raises(ValueError,match="integrity"):
        actions.observe(m,row,{},view,step,action)


def test_only_explicit_p7_mode(tmp_path):
    from dataclasses import replace
    from acceptance.p14_study import fixture
    task = fixture(tmp_path)
    assert not task.collect_diagnostics
    with pytest.raises(ValueError):
        observations.validate_task(task,P7_VERSION)
    enabled = replace(task,collect_diagnostics=True)
    observations.validate_task(enabled,P7_VERSION)
    for mode in [None,"p7-observe-v2"]:
        with pytest.raises(ValueError):
            observations.validate_task(enabled,mode)
    with pytest.raises(ValueError):
        observations.validate_task(replace(enabled,validation_path=task.confirmation_path),P7_VERSION)
