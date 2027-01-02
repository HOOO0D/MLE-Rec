from argparse import Namespace
from dataclasses import replace
from math import log2
from pathlib import Path
import numpy as np
import pytest

from acceptance.p14_study import fixture
from mle_rec.experiment.recommendation.evaluation.evaluate import measure
from mle_rec import scoring, v15
from mle_rec.p7_integrity import extend, public
from mle_rec.study_runner import load, read
from mle_rec.statistical_analysis import contrast


def options(tmp_path):
    fixture(tmp_path)
    public_dir = tmp_path/"public"
    return Namespace(task=public_dir/"task.json",commitment=public_dir/"commitment.json",
        root=tmp_path/"batch",seeds=[17],rounds=3,groups=["Random","Agent","Memory","Generated",
        "Static","Active","Integration","Sources"],live=False,scripted=True,vault=None,variants=None,
        corpus=public_dir/"corpus.json",encoder=None,snapshot=None,skill_sha256=None,wall=900)


def test_dispatch(tmp_path):
    args = options(tmp_path)
    v15.freeze_batch(args)
    spec,task = load(args.root)
    groups = {c["group"]:v15.resolve(spec,task,c) for c in spec["cells"]}
    assert groups["Random"][0].provider=="local_policy"
    for g,(t,study,cfg,replies) in groups.items():
        assert t.random_seeds==[42,43,44] and study["comparison"]["search_seed"]==17
        assert (t.provider=="offline_reply")==bool(replies)==(g!="Random")
        assert (t.mutation_mode==scoring.VERSION)==(g in ("Generated","Integration"))
        assert bool(study["skills"])==(g=="Static")
        assert (cfg.retrieval["mode"]=="off")==(g in ("Random","Agent"))
        assert bool(cfg.actions)==(g in ("Active","Integration"))
        assert bool(cfg.literature)==(g in ("Sources","Integration"))
        assert (cfg.skill_mode=="LEARNED_V1")==(g=="Integration")
    for g,arm in v15.arms(spec["plan"]).items():
        cell = dict(id=g+"_5",seed=5,group=g)
        live = dict(spec,groups={g:arm},live=True)
        if g in ("Validated","Evolve"):
            with pytest.raises(ValueError,match="empty skill"):
                v15.resolve(live,task,cell)
            continue
        t,study,cfg,replies = v15.resolve(live,task,cell)
        assert cfg.retrieval["mode"]==arm["retrieval"] and replies is None
        assert t.provider==("local_policy" if g=="Random" else "openai_compatible")
    (args.root/"frozen-code/benchmarks/recommendation/backbones/score.json").write_text("{}",encoding="ascii")
    with pytest.raises(ValueError,match="drift"):
        load(args.root)


@pytest.mark.parametrize("group,error",[("Dense","BGE"),("Hybrid","BGE"),("Validated","pinned"),
                                        ("Evolve","live study"),("Sources","corpus"),("G0","design")])
def test_no_fallback(tmp_path,group,error):
    args = options(tmp_path)
    args.groups = [group]
    args.corpus = None
    if group in ("Dense","Hybrid"):
        args.encoder=tmp_path/"absent"
    with pytest.raises(ValueError,match=error):
        v15.freeze_batch(args)
    assert not args.root.exists()


def test_p7_hand_ranking(tmp_path):
    path = tmp_path/"labels.tsv"
    p = dict(split="validation",ranking="full-unseen-train-catalog",tie_break="item_id",
             k=10,users=1,validation_users=1,items=14)
    path.write_text("0\t3 5 14\t1 2\n")
    zeros = lambda users,catalog: np.zeros((len(users),len(catalog)))
    scores,_ = measure(path,p,zeros)
    assert scores==pytest.approx({"Hit@10":1,"Recall@10":2/3,
            "NDCG@10":1.5/(1+1/log2(3)+.5)})
    assert extend(path,p,{0:[1,2]})==1
    with pytest.raises(ValueError,match="coverage"):
        extend(path,dict(p,users=2),{0:[1,2]})
    for targets in ("","3 3","2 5","0","15"):
        path.write_text(f"0\t{targets}\t1 2\n")
        with pytest.raises(ValueError):
            extend(path,p,{0:[1,2]})
        with pytest.raises(ValueError):
            measure(path,p,zeros)


def test_split_and_policy(tmp_path):
    task = fixture(tmp_path)
    assert len(public(task))==8
    with pytest.raises(ValueError,match="vocabulary"):
        public(replace(task,protocol=dict(task.protocol,items=33)))
    with pytest.raises(ValueError,match="prefix"):
        extend(tmp_path/"synthetic-private/labels.tsv",task.protocol,{})
    Path(task.confirmation_path).write_bytes(Path(task.validation_path).read_bytes())
    with pytest.raises(ValueError,match="split"):
        public(task)
    plan = read(v15.PLAN)
    plan["arms"]["Generated"]["active"]=True
    with pytest.raises(ValueError,match="confounded"):
        v15.arms(plan)


def test_missing_is_not_zero():
    result=contrast([dict(method=g,seed=i,gain=value) for g,i,value in
        [("A",2,0.),("A",4,None),("B",2,.1),("B",4,.3)]],"A","B","gain")
    assert result["values"]==[.1,None] and result["n"]==1 and result["ci95"] is None


def test_checkpoint_binding_and_path(tmp_path):
    import torch
    from mle_rec.p7_integrity import weights
    from mle_rec.schemas import fingerprint
    path = tmp_path/"arm"/"e"/"weights.pt"
    path.parent.mkdir(parents=True)
    binding = dict(manifest={},commit="A",score_sha256="B",protocol="C",seed=42)
    torch.save(dict(binding=binding,weights={"w":torch.ones(1)}),path)
    row = dict(experiment_id="e",manifest={},git_commit="A",score_spec=scoring.DOT,
               score_sha256="B",protocol_hash="C")
    trial = dict(checkpoint=str(path),checkpoint_hash=fingerprint(path),seed=42)
    assert weights(path.parent.parent,row,trial)["w"].item()==1
    for key in ("git_commit","protocol_hash","score_sha256","manifest"):
        with pytest.raises(ValueError):
            weights(path.parent.parent,dict(row,**{key:"wrong"}),trial)
    with pytest.raises(ValueError):
        weights(tmp_path/"other",row,trial)
    path.write_bytes(b"damaged")
    with pytest.raises(ValueError,match="checkpoint"):
        weights(path.parent.parent,row,trial)


def test_reject_changed_roster(tmp_path):
    from mle_rec.schemas import dump,write
    from mle_rec.skills import digest
    args=options(tmp_path)
    spec=v15.freeze_batch(args)
    receipt=dict(version=v15.VERSION,batch=digest(spec),winners={})
    write(args.root/"sealed.json",dump(receipt))
    with pytest.raises(ValueError,match="unknown campaign"):
        v15.sealed(args.root,digest(receipt))
    spec["cells"].pop()
    write(args.root/"batch.json",dump(spec))
    with pytest.raises(ValueError,match="batch changed"):
        load(args.root)


def test_skill_snapshot_transition(tmp_path):
    # Synthetic contract only. Never publish this fixture as a validated skill.
    from mle_rec.memory import scope_of
    from mle_rec.skills import SkillLibrary, digest
    from mle_rec.workspace import Workspace
    task = fixture(tmp_path)
    scope = scope_of(task,dict(original=Workspace(tmp_path,task).manifest(Path(task.source_dir)),
                               inputs=task.inputs()))
    method = dict(steps=["Check"], trigger="if", prediction="then", limitation="tiny",
                  observations=[{"id":"x"},{"id":"y"}],verification="paired")
    skill = dict(skill_id="example",version=1,scope=scope,category="LEARNED",method=method,
                 content_hash=digest(method),procedure="Check",preconditions=["if"],expected_outcome="then",
                 strategy="LEARNED_V1",origin="AGENT",validation_status="ACTIVE",validation_ids=["test"],
                 supporting_experiments=["x","y"],counter_evidence=[],confidence=.75)
    a = dict(experiments=["a","b","c"],baseline=.1,agent_fingerprint="same",skills_per_iteration=[[]]*3,
             net_validation_gain=0,experiment_success_rate=0,duplicate_experiment_rate=0,
             hypothesis_quality=1,execution_success_rate=1,improvement_per_gpu_hour=0)
    b = dict(a,experiments=["d","e","f"],skills_per_iteration=[[["example",1]]]*3,
             net_validation_gain=.1,experiment_success_rate=1)
    report = dict(study_id="test",skill_id="example",version=1,scope=scope,decision="VALIDATED",
                  content_hash=digest(method),held_out_seeds=True,provider="openai_compatible",
                  rule="paired-passes-v1",seeds=[1042,1043],protocol=digest(task.protocol),
                  budgets=dict(iterations=3),evidence=["x","y"],arms=dict(A=a,B=b),
                  allocation=dict(A=[],B=[SkillLibrary.advice(dict(skill,confidence=.25))]))
    advice = v15.advice(dict(skill=skill,report=report),task)
    assert advice==[SkillLibrary.advice(skill)]
    plan = read(v15.PLAN)
    spec = dict(plan=plan,groups=v15.arms(plan),live=True,validated=advice,static=[],wall=900,model_dir=v15.DEFAULT)
    for group in ("Validated","Evolve"):
        t,study,cfg,replies = v15.resolve(spec,task,dict(group=group,id=group+"_17",seed=17))
        assert study["skills"]==advice and t.provider=="openai_compatible" and replies is None
        assert (cfg.skill_mode=="LEARNED_V1")==(group=="Evolve")
    for change in (dict(seeds=[1042,1042]),dict(seeds=[42,1043]),dict(evidence=["x"]),
                   dict(allocation=dict(A=[],B=advice)),dict(arms=dict(A=a,B=dict(b,baseline=.2))),
                   dict(arms=dict(A=a,B=dict(b,experiments=["x","e","f"])))):
        with pytest.raises(ValueError,match="unqualified"):
            v15.advice(dict(skill=skill,report=dict(report,**change)),task)


def test_sealed_evidence_drift(tmp_path):
    from mle_rec.study_runner import run_cell,seal
    from mle_rec.schemas import dump,write
    args = options(tmp_path)
    args.groups,args.rounds,args.corpus = ["Agent"],1,None
    v15.freeze_batch(args)
    run_cell(args.root,"Agent_17")
    receipt = seal(args.root)
    v15.sealed(args.root,receipt)
    folder = args.root/"arms/Agent_17/Agent_17"
    path = folder/"campaign_summary.json"
    summary = read(path)
    summary["champion"]["primary_metric"] = 5
    write(path,dump(summary))
    with pytest.raises(ValueError,match="report drift"):
        v15.sealed(args.root,receipt)
