"""Small offline checks for the explicit P19 policy and the pre-existing P7 limits."""
from argparse import Namespace
from copy import deepcopy
from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from acceptance.p17_sampler import fixture
from mle_rec import cycle_policy, learned, p7_integrity, paired_cycle, sampling, study_runner, v15
from mle_rec.agent import OfflineReplies, ResearchAgent
from mle_rec.diagnostics import P7_VERSION
from mle_rec.harness import ExperimentManager, Harness
from mle_rec.memory import scope_of
from mle_rec.skills import digest
from mle_rec.workspace import Workspace


@pytest.fixture
def options(tmp_path):
    fixture(tmp_path.resolve())
    public = tmp_path/"public"
    return Namespace(task=public/"task.json", commitment=public/"commitment.json", root=tmp_path/"batch",
        groups=["Active"], seeds=[17], rounds=4, scripted=True, live=False, vault=None, variants=None,
        snapshot=None, skill_sha256=None, corpus=None, encoder=None, wall=900, diagnostics=P7_VERSION,
        training_method=sampling.VERSION, skill_cycle="bootstrap-v1")


@pytest.mark.parametrize("change", [dict(skill_cycle="other"), dict(groups=["Integration"]),
    dict(rounds=3), dict(seeds=[7]), dict(scripted=False, live=True), dict(snapshot="unexpected"),
    dict(corpus="unexpected"), dict(method_evidence="sampler-evidence-v1"), dict(strict_replay=True),
    dict(diagnostics=None), dict(training_method=None)])
def test_only_explicit_offline_sampler(options, change):
    with pytest.raises(ValueError, match="bootstrap-v1"):
        v15.freeze_batch(Namespace(**dict(vars(options), **change)))
    assert not options.root.exists()


def test_old_limits_and_off(options):
    options.skill_cycle = None
    with pytest.raises(ValueError, match="up to three rounds"):
        v15.freeze_batch(options)
    options.rounds = 3
    spec = v15.freeze_batch(options)
    _, task = study_runner.load(options.root)
    t, study, cfg, replies = v15.resolve(spec, task, spec["cells"][0])
    assert "skill_cycle" not in spec and "skill_cycle" not in study["comparison"]
    assert cfg.skill_mode == "STATIC" and not cfg.actions["skills"] and t.random_seeds == [42,43,44]
    assert not any(learned.OP in r for r in replies)
    options.diagnostics = options.training_method = None
    for group, message in (("Evolve", "live study"), ("Validated", "pinned")):
        options.groups = [group]
        with pytest.raises(ValueError, match=message):
            v15.freeze_batch(options)
        with pytest.raises(ValueError, match="empty skill treatment"):
            v15.resolve(dict(spec, groups=v15.arms(spec["plan"])), task, dict(group=group,seed=17,id=group))
    groups = v15.arms(spec["plan"])
    assert groups["Integration"]["space"] == "generated" and groups["Evolve"]["space"] == "fixed"


def test_cold_start_and_independent_contract(options):
    spec = v15.freeze_batch(options)
    frozen, raw = study_runner.load(options.root)
    t, initial, cfg, replies = v15.resolve(frozen, raw, paired_cycle.CELL)
    assert spec == frozen and spec["cells"] == [paired_cycle.CELL]
    assert spec["skill_cycle"] == initial["comparison"]["skill_cycle"] == "bootstrap-v1"
    assert not any((initial["skills"], spec["initial_memory"], spec["validated"], spec["live"], cfg.literature))
    assert cfg.skill_mode == learned.MODE and cfg.actions["skills"] and cfg.actions["diagnostics"] == P7_VERSION
    assert t.random_seeds == [42,43,44] and t.mutation_mode == sampling.VERSION
    assert [r["actions"][-1]["parameters"]["change"]["value"] for r in replies[:3]] == [1.,-1.,.5]
    assert [r["reflect_enhanced"].get("request_skill") for r in replies] == [None,None,True,None]
    assert [a["name"] for a in replies[3]["actions"]] == ["memory","skills","abstain"]
    with pytest.raises(ValueError, match="budget"):
        cycle_policy.script(replace(t, llm_call_budget=15))
    with pytest.raises(ValueError, match="bootstrap-v1"):
        v15.resolve(dict(spec, study_training_seeds=[42,1043]), raw, paired_cycle.CELL)
    advice = [dict(strategy=learned.MODE)]
    a, allocation, policy, control = cycle_policy.validation(t, initial, spec, "armA", [])
    b, treatment, other, experiment = cycle_policy.validation(t, initial, spec, "armB", advice)
    assert a == replace(b, campaign_id="armA") and a.random_seeds == [1042,1043]
    assert policy == other and policy.skill_mode == "STATIC" and policy.actions["skills"]
    assert treatment == dict(allocation, skills=advice) and not allocation["skills"]
    assert experiment == control and len(control) == 3 and a.llm_call_budget == 12
    assert all([act["name"] for act in r["actions"]] == ["skills","diagnose","submit"]
               and not r["reflect_enhanced"].get("request_skill") for r in control)
    state = dict(original=Workspace(options.root,t).manifest(v15.ROOT/"benchmarks/recommendation/backbones"), inputs=t.inputs())
    assert scope_of(t,state) == scope_of(a,state) != scope_of(raw,state)
    p7_integrity.sampling_task(t)
    with pytest.raises(ValueError, match="anchor"):
        p7_integrity.sampling_task(a)
    with pytest.raises(ValueError, match="unknown arm"):
        Harness.initialize(options.root/"bogus", a, study=allocation, config=policy, replies=control)
    with pytest.raises(ValueError, match="changed P7 campaign"):
        Harness.initialize(study_runner.directory(options.root,paired_cycle.CELL),
                           replace(t, random_seeds=a.random_seeds), study=initial, config=cfg, replies=replies)


def test_reservation_is_not_completion(tmp_path, monkeypatch):
    (tmp_path/"study_reservation.json").write_text("{}")
    assert study_runner.validate_boundary(tmp_path,None,None,None,None,None) is None
    monkeypatch.setattr(paired_cycle,"boundary",lambda *args: "reconciled")
    marker = dict(skill_cycle="bootstrap-v1")
    assert study_runner.validate_boundary(tmp_path,None,None,marker,marker,None) == "reconciled"


def test_induction_uses_only_consistent_visible_facts():
    ctx = dict(parents={}, experiments={})
    for i in (2, 1):
        eid = f"Active_17-{i:04d}"
        fact = dict(id=eid, iteration=i, metric="NDCG@10", seed=42, decision="REJECTED", direction="worse",
                    failure="PERFORMANCE_FAILURE", value=.5-i/10, delta=-i/10)
        ctx["experiments"][eid] = dict(fact=fact, target=[sampling.FILE,sampling.VARIABLE],
                                      setting=1. if i==1 else -1., external=None)
    state = dict(active=3, replies=[{}, {}, {learned.OP:dict(policy="bootstrap-v1")}],
                 study=dict(comparison=dict(skill_cycle="bootstrap-v1")))
    agent = ResearchAgent(OfflineReplies(state))
    before = digest(ctx)
    item = agent.learn_skill(ctx)["method"]
    assert [x["iteration"] for x in item["observations"]] == [1,2] and digest(ctx) == before
    assert item["action"] == "new" and item["observations"][0] == ctx["experiments"]["Active_17-0001"]["fact"]
    for field, value in (("direction","better"), ("decision","PROMOTED"), ("id","Active_17-0001"), ("seed",1042)):
        other = deepcopy(ctx)
        other["experiments"]["Active_17-0002"]["fact"][field] = value
        assert agent.learn_skill(other) == {"method":None}
    ctx["experiments"]["Active_17-0002"]["target"][1] = "DIM"
    assert agent.learn_skill(ctx) == {"method":None}
    ctx["experiments"].pop("Active_17-0002")
    assert agent.learn_skill(ctx) == {"method":None}


@pytest.mark.parametrize("comparison,retained", [({},False), ({"skill_cycle":"bootstrap-v1"},True)])
def test_local_receipts_survive_archival_only_for_cycle(comparison, retained):
    manager = SimpleNamespace(comparison=comparison, task=SimpleNamespace(provider="offline_reply"),
                              state={}, db=Mock())
    row = dict(phase="MEMORY_UPDATE", operation_results={learned.OP:dict(method=None)})
    ExperimentManager.transition(manager, row, "COMPLETED")
    assert ("operation_results" in row) is retained
    manager.db.save.assert_called_once()
