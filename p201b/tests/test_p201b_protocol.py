"""Offline protocol units only. Synthetic inputs, no training, external data or live transport."""
from dataclasses import replace
import json
import sys

import pytest

import study_runner as cli
from acceptance.p17_sampler import fixture
from mle_rec import (actions, deepseek, egress, harness, learned, live_budget, live_cycle,
                     live_protocol as protocol, paper_evidence, scoring, study_runner, v15)
from mle_rec.schemas import dump, write


@pytest.fixture
def command(tmp_path, monkeypatch):
    def forbidden(*args, **kwargs):
        pytest.fail("unexpected network, worker, credentials or live provider")
    for module, name in ((deepseek, "authorized"), (deepseek, "_post"), (cli, "load_settings_file"),
                         (v15, "settings"), (v15, "replies_for"), (v15.Harness, "initialize")):
        monkeypatch.setattr(module, name, forbidden)
    fixture(tmp_path)
    def invoke(*args):
        monkeypatch.setattr(sys, "argv", list(map(str, ["study_runner.py", "--root", tmp_path/"batch", *args])))
        cli.main()
    return invoke


def freeze(tmp_path, unit="LIVE-A", version="p201-b"):
    return ("freeze", tmp_path/"public/task.json", "--protocol", version, "--unit", unit,
            "--commitment", tmp_path/"public/commitment.json")


def test_cli_does_not_relax_either_anchor(tmp_path, command):
    # No stand-in here: even a valid P20.1-A fixture is not a public P7 assignment.
    for extra in ((), ("--live",), ("--simulate", "--live"), ("--simulate", "--rounds", 2),
                  ("--simulate", "--env-file", "forbidden"), ("--simulate", "--price-calendar", "regular")):
        with pytest.raises(ValueError):
            command(*freeze(tmp_path), *extra)
    with pytest.raises(ValueError, match="wrong P20.1 task"):
        command(*freeze(tmp_path), "--simulate")
    with pytest.raises(ValueError, match="--corpus"):
        command(*freeze(tmp_path, "LIVE-B"), "--simulate")
    assert not (tmp_path/"batch").exists()
    command(*freeze(tmp_path, version="p201-a"), "--simulate")
    spec, task = study_runner.load(tmp_path/"batch")
    assert task.dataset_name == "synthetic" and "rehearsal" not in spec["runtime"]
    assert not protocol.matches_dataset(spec["runtime"], "MovieLens-100K")
    with pytest.raises(ValueError, match="wrong P20.1 task"):
        v15.resolve(dict(spec, runtime=dict(spec["runtime"], rehearsal="p201-b", paper_origin=None)),
                    task, spec["cells"][0])


@pytest.mark.parametrize("unit", protocol.UNITS)
def test_assignment_and_resume_guards(tmp_path, monkeypatch, command, unit):
    # Isolate the assignment layer from the real anchor. Only the temporary P17 fixture is read.
    validate = v15.validate_task
    def synthetic_template(path, commitment, scripted, *, runtime_live):
        assert path == tmp_path/"public/task.json" and runtime_live is True and scripted is False
        task = validate(path, commitment, True, runtime_live=False)
        return replace(task, dataset_name="MovieLens-100K", provider="openai_compatible", max_iterations=10)
    monkeypatch.setattr(v15, "validate_task", synthetic_template)
    args = (*freeze(tmp_path, unit), "--simulate")
    if unit == "LIVE-B":
        corpus, pin = paper_evidence.fixture()
        path = tmp_path/"fixture.json"
        write(path, dump(corpus))
        args += ("--corpus", path, "--corpus-sha256")
        with pytest.raises(ValueError):
            command(*args, "a"*64)
        args += (pin,)
    command(*args)
    spec, task = study_runner.load(tmp_path/"batch")
    cell, = spec["cells"]
    t, study, cfg, replies = v15.resolve(spec, task, cell)
    arm = study["comparison"]
    rt = arm["runtime"]
    assert rt == dict(version="p201-a", rehearsal="p201-b", live=False, unit=unit, provider=deepseek.profile(),
                      budget=live_budget.design(unit), paper_origin="fixture" if unit == "LIVE-B" else None)
    assert spec["live"] is False and replies is None and t.random_seeds == [42, 43, 44]
    assert t.training_config["device"] == "cpu" and t.provider == "deepseek"
    with pytest.raises(SystemExit):
        command("run", cell["id"], "--resume", "--live")
    with pytest.raises(ValueError, match="inject"):
        command("run", cell["id"], "--resume", "--simulate")
    with pytest.raises(ValueError):
        harness._runtime(t, arm)
    with deepseek.simulated(lambda _: pytest.fail("unexpected request")):
        protocol.controls(spec, False, True, None, None)
        assert harness._runtime(t, arm) == rt
        with pytest.raises(ValueError):
            harness._runtime(replace(t, dataset_name="synthetic"), arm)
        for flags in ((False, None, None, None), (True, False, None, None), (False, True, "x", None)):
            with pytest.raises(ValueError):
                protocol.controls(spec, *flags)
    for edit in (dict(live=True), dict(rehearsal="other"), dict(paper_origin="live"), dict(price_calendar="regular")):
        with pytest.raises(ValueError):
            v15.resolve(dict(spec, runtime=dict(rt, **edit)), task, cell)
    with pytest.raises(ValueError):
        deepseek.DeepSeek(dict(arm, runtime=dict(rt, live=True)))
    if unit == "LIVE-B":
        assert cfg.literature["mode"] == "snapshot" and cfg.literature["snapshot"] == corpus
        campaign = dict(actions=cfg.actions, retrieval=cfg.retrieval, literature=cfg.literature, skill_mode=cfg.skill_mode)
        actions.configure(campaign, dict(study=study), t)
        crossed = dict(rt, paper_origin="live")
        with pytest.raises(ValueError):
            actions.configure(campaign, dict(study=dict(study, comparison=dict(arm, runtime=crossed))), t)
        row = dict(attempts=[], trials=[])
        paper_evidence.verify(tmp_path, row, spec)
        with pytest.raises(ValueError):
            paper_evidence.verify(tmp_path, row, dict(spec, live=True))
        with pytest.raises(ValueError):
            paper_evidence.verify(tmp_path, row, dict(spec, runtime=crossed))
    else:
        assert cfg.literature is None
    if unit == "LIVE-C":
        plan, runs = live_cycle._plan(t, study, cfg, spec, None, [])
        assert not runs and plan["decision"] == "NO_CANDIDATE" and plan["synthetic"] and plan["simulated"]
        state = dict(study=study, campaign=dict(skill_mode=cfg.skill_mode))
        row = dict(iteration=3, trials=[{}], structured_reflection=dict(request_skill=True))
        assert learned._induction(t, state, row) == rt
        with pytest.raises(ValueError):
            learned._induction(t, state, dict(row, iteration=4))


def test_paper_scope_cannot_escalate(monkeypatch):
    corpus, pin = paper_evidence.fixture()
    rt = dict(version="p201-a", unit="LIVE-B", live=False, rehearsal="p201-b", paper_origin="fixture")
    assert protocol.approve_papers(rt, corpus, pin) == paper_evidence.SOURCE
    # A denial must propagate, with no retry as an exportable snapshot or fixture.
    calls = []
    def denied(data, sha, live, **options):
        assert (data, sha) == (corpus, pin)
        calls.append((live, options))
        raise ValueError("denied")
    monkeypatch.setattr(paper_evidence, "approve", denied)
    for runtime in (rt, dict(rt, paper_origin="live"), dict(live=True)):
        with pytest.raises(ValueError, match="denied"):
            protocol.approve_papers(runtime, corpus, pin)
    assert calls == [(False, {}), (True, {"offline_only": True}), (True, {})]


def test_public_wire_is_simulated_and_reconstructable():
    rt = dict(version="p201-a", unit="LIVE-A", live=False, rehearsal="p201-b", paper_origin=None,
              provider=deepseek.profile())
    arm = dict(protocol="p7-v15", runtime=rt, role="main")
    task = dict(dataset_name="MovieLens-100K", backbone_name="BPR-MF", task_type="next_rating_basket",
                metric_direction="maximize", primary_metric="NDCG@10", secondary_metrics=["Recall@10", "Hit@10"],
                random_seeds=[42,43,44], dataset_path="not-for-wire")
    ctx = dict(task_specification=task, champion_summary=dict(experiment_id="LIVE-A_17-0000", primary_metric=.1,
               secondary_metrics={}), remaining_budget={}, score_contract=dict(parent=scoring.DOT),
               backbone_structure={scoring.MODEL: dict(editable=dict(DIM=16, INIT_STD=.03))})
    provider = deepseek.DeepSeek(arm)
    receipt = provider.reserve(deepseek.PLAN)
    seen = []
    def stop(body):
        seen.append(body)
        raise TimeoutError
    with deepseek.simulated(stop), pytest.raises(deepseek.ProviderUnavailable):
        provider.complete(deepseek.PLAN, ctx)
    assert receipt["live"] is False and receipt["status"] == "TIMEOUT" and len(seen) == 1
    view = live_cycle._wire(arm, receipt, ctx)
    assert view == json.loads(seen[0]["messages"][1]["content"])
    assert view["task_specification"]["dataset_name"] == task["dataset_name"] and "not-for-wire" not in dump(seen)
    with pytest.raises(ValueError):
        egress.outbound(deepseek.PLAN, ctx, "LIVE-A", "main", False)
    with pytest.raises(ValueError):
        egress.outbound(deepseek.PLAN, ctx, "LIVE-A", "main", True, rehearsal=True)
