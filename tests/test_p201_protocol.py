"""Protocol controls only: no network, credentials, Test, training or real provider."""
from copy import deepcopy
from dataclasses import asdict, replace
from datetime import datetime
import runpy
import sys
from types import SimpleNamespace

import pytest

from acceptance.p17_sampler import fixture
from mle_rec import campaign, deepseek, live_budget, live_protocol, sampling, scoring, study_runner as runner, v15
from mle_rec.experiment import freeze, runner as cell_runner, simulation
from mle_rec.schemas import TaskSpec, dump, write
from mle_rec.skills import digest
from mle_rec.storage import Store


@pytest.fixture
def options(tmp_path, monkeypatch):
    def forbidden(*args, **kwargs):
        pytest.fail("unexpected provider, legacy settings, script or live transport")
    for module, name in ((freeze, "settings"), (cell_runner, "settings"), (runner, "settings"), (campaign, "settings"), (simulation, "replies_for"),
                         (deepseek, "authorized"), (deepseek, "_post")):
        monkeypatch.setattr(module, name, forbidden)
    fixture(tmp_path)
    return SimpleNamespace(protocol="p201-a", root=tmp_path/"batch", task=tmp_path/"public/task.json",
                           commitment=tmp_path/"public/commitment.json", live=False, simulate=True, unit="LIVE-A")


@pytest.mark.parametrize("unit,calls,rounds", [("LIVE-A",15,5), ("LIVE-B",30,5), ("LIVE-C",37,6)])
def test_frozen_assignment(options, unit, calls, rounds):
    options.unit = unit
    if unit == "LIVE-B":
        from mle_rec import paper_evidence
        corpus, options.corpus_sha256 = paper_evidence.fixture()
        options.corpus = options.task.with_name("corpus.json")
        write(options.corpus, dump(corpus))
        with pytest.raises(ValueError):
            v15.freeze_batch(SimpleNamespace(**dict(vars(options), corpus_sha256="f"*64)))
    frozen = v15.freeze_batch(options)
    spec, task = runner.load(options.root)
    assert spec == frozen and spec["version"] == "p7-v15" and '"skill_cycle"' not in dump(spec)
    cell, = spec["cells"]
    assert cell == dict(id=unit+"_17", group=unit, seed=17, variant=None)
    t, study, cfg, replies = v15.resolve(spec, task, cell)
    arm = study["comparison"]
    assert arm["runtime"] == spec["runtime"] == dict(version="p201-a", gate_protocol="full-paired-v2", unit=unit, live=False,
                                                    provider=deepseek.profile(), budget=live_budget.design(unit))
    assert arm["role"] == "main" and arm["memory"] and arm["sampling"]["remote_seed"] is None
    assert study["skills"] == spec["static"] == spec["initial_memory"] == [] and "skill_cycle" not in arm
    assert t.provider == "deepseek" and replies is None and t.context_bytes == 65536 and t.distill_interval == 3
    assert t.llm_call_budget == calls and t.max_iterations == rounds and t.max_repairs == int(unit == "LIVE-A")
    assert cfg.stage == "BENCHMARK" and cfg.max_api_estimated_cost is None and cfg.max_api_tokens_if_supported > 60000
    assert cfg.api_retries == cfg.invalid_retries == 0 and cfg.retrieval["mode"] == "legacy"
    assert (cfg.literature is not None) == (unit == "LIVE-B")
    if unit == "LIVE-A":
        assert t.mutation_mode == scoring.VERSION and cfg.actions is None and not t.collect_diagnostics
    else:
        assert t.mutation_mode == sampling.VERSION and t.collect_diagnostics and cfg.actions["tools"] == 4
        assert cfg.actions["steps"] == 6 and cfg.actions["skills"] == (unit == "LIVE-C")
    assert arm["evolve"] == arm["static"] == (cfg.skill_mode == "LEARNED_V1") == (unit == "LIVE-C")
    folder = runner.directory(options.root, cell)/cell["id"]
    with pytest.raises(ValueError, match="foreign P20.1 batch root"):
        v15.verify(options.root.with_name("copied"), spec)
    assert v15.authorize(folder, t, study, cfg, replies) is None
    with pytest.raises(ValueError, match="changed P7"):
        v15.authorize(folder, t, study, replace(cfg, api_retries=1), replies)
    with pytest.raises(ValueError, match="changed P7"):
        v15.authorize(folder, t, study, cfg, [{}])
    with pytest.raises(ValueError, match="invalid LIVE-C assignment"):
        v15.authorize(folder.parent/"studies/forged", t, study, cfg, replies)
    # Exercise the real SQLite campaign contract without starting a worker.
    folder.mkdir(parents=True)
    original = v15.Workspace(folder, t).manifest(runner.ROOT/"benchmarks/recommendation/backbones")
    state = dict(study=study, inputs=t.inputs(), original=original, environment=spec["code"]["environment"])
    state["protocol_hash"] = digest([state["inputs"], asdict(t), state["environment"]])
    db = Store(folder, create=True)
    try:
        campaign.initialize(folder, db, t, state, cfg)
        db.initialize(asdict(t), state)
    finally:
        db.db.close()
    write(folder/"task.resolved.json", dump(asdict(t)))
    write(folder/"environment.json", dump(state["environment"]))
    live_protocol.check_resume(folder, t, study, cfg)
    write(folder/"campaign_spec.json", dump(dict(state["campaign"], max_api_calls=999)))
    with pytest.raises(ValueError, match="campaign drift"):
        live_protocol.check_resume(folder, t, study, cfg)


def test_no_legacy_overrides_or_transport_crossover(options):
    for extra in (dict(price_calendar="regular"), dict(price_date=live_budget.CHECKED), dict(unit=None), dict(scripted=True), dict(live=True), dict(simulate=False),
                  dict(live=True, simulate=False), dict(unit="LIVE-B"), dict(corpus_sha256="f"*64),
                  dict(groups=["Active"]), dict(seeds=[17]), dict(rounds=5), dict(wall=3600),
                  dict(variants=["G1"]), dict(skill_cycle="bootstrap-v1"), dict(decision_policy="fixed-v1"),
                  dict(request_window="compact-v1"), dict(env_file=options.root/"forbidden"),
                  dict(protocol="p7-v15")):
        with pytest.raises(ValueError):
            v15.freeze_batch(SimpleNamespace(**dict(vars(options), **extra)))
    assert not options.root.exists()
    task = TaskSpec.load(options.task)
    with pytest.raises(ValueError):
        replace(task, provider="deepseek")
    write(options.task, dump(dict(asdict(task), provider="deepseek")))
    with pytest.raises(ValueError, match="frozen p201-a"):
        TaskSpec.load(options.task)


def test_rehashed_drift_and_foreign_assignments(options):
    spec = v15.freeze_batch(options)
    task = TaskSpec(**spec["task"])
    cell, = spec["cells"]
    for change in (dict(wall=9999), dict(live=True), dict(skill_cycle="bootstrap-v1"), dict(decision={}),
                   dict(initial_memory=[{}]), dict(static=[{}]), dict(study_training_seeds=[42,43]),
                   dict(groups={"LIVE-A":dict(spec["groups"]["LIVE-A"], evolve=True)}),
                   dict(cells=[cell,cell]), dict(task=dict(spec["task"], max_iterations=8))):
        with pytest.raises(ValueError):
            v15.resolve(dict(spec, **change), task, cell)
    with pytest.raises(ValueError):
        v15.resolve(spec, task, dict(cell, seed=42))
    for version in (None, "paired-search-v1"):
        edited = deepcopy(spec)
        if version:
            edited["runtime"]["gate_protocol"] = version
        else:
            del edited["runtime"]["gate_protocol"]
        with pytest.raises(ValueError, match="assignment drift"):
            v15.resolve(edited, task, cell)
    for field in ("budget", "provider"):
        edited = deepcopy(spec)
        edited["runtime"][field]["override"] = True
        write(options.root/"batch.json", dump(edited))
        write(options.root/"freeze.json", dump(dict(sha256=digest(edited))))
        with pytest.raises(ValueError, match="assignment drift"):
            runner.load(options.root)


def test_cli_and_simulation_need_injected_transport(options, monkeypatch):
    import mle_rec.llm as llm
    monkeypatch.setattr(llm, "load_settings_file", lambda _: pytest.fail("legacy credential loader"))
    cli = runner.ROOT/"study_runner.py"
    def command(*args):
        monkeypatch.setattr(sys, "argv", list(map(str, [cli, "--root", options.root, *args])))
        runpy.run_path(str(cli), run_name="__main__")
    freeze = ("freeze", options.task, "--protocol", "p201-a", "--unit", "LIVE-A", "--commitment", options.commitment)
    with pytest.raises(ValueError):
        command(*freeze, "--live", "--env-file", "forbidden")
    command(*freeze, "--simulate")
    for extra in ((), ("--simulate", "--live"), ("--live", "--env-file", "forbidden")):
        with pytest.raises(SystemExit):
            command("run", "LIVE-A_17", *extra)
    with pytest.raises(ValueError, match="inject"):
        command("run", "LIVE-A_17", "--simulate")
    with pytest.raises(ValueError, match="matching"):
        runner.run_cell(options.root, "LIVE-A_17", authorize_live=True)
    with pytest.raises(ValueError, match="cannot authorize"):
        runner.run_cell(options.root, "LIVE-A_17", approve_batch="x")
    assert not (options.root/"arms").exists()
    monkeypatch.setattr(cell_runner, "_execute", lambda *args: args[3][0].provider)
    with deepseek.simulated(lambda _: pytest.fail("unexpected request")):
        assert runner.run_cell(options.root, "LIVE-A_17", simulate=True) == "deepseek"


def test_live_approval_bound_to_pin_and_beijing_price_date(monkeypatch):
    profile = deepseek.profile()
    spec = dict(live=True, provider=profile, runtime=dict(live=True, provider=profile, price_date=live_budget.CHECKED))
    sha = digest(spec)
    current = datetime.fromisoformat(live_budget.CHECKED)
    monkeypatch.setattr(live_protocol, "datetime", SimpleNamespace(now=lambda tz: current))
    for auth, pin, date in ((False,sha,live_budget.CHECKED), (True,None,live_budget.CHECKED),
                            (True,"x",live_budget.CHECKED), (True,sha,None), (True,sha,"2000-01-01")):
        with pytest.raises(ValueError):
            live_protocol.controls(spec, auth, False, pin, date)
    live_protocol.controls(spec, True, False, sha, live_budget.CHECKED)
    current = datetime(2026,12,22)
    with pytest.raises(ValueError, match="Beijing"):
        live_protocol.controls(spec, True, False, sha, "2026-12-22")
    fresh = dict(spec, runtime=dict(spec["runtime"], price_date="2026-12-22"))
    live_protocol.controls(fresh, True, False, digest(fresh), "2026-12-22")
    monkeypatch.setattr(live_protocol, "datetime", SimpleNamespace(now=lambda tz: datetime(2000,1,1)))
    with pytest.raises(ValueError, match="Beijing"):
        live_protocol.controls(spec, True, False, sha, "2000-01-01")


def test_generated_receipts_bind_content_and_operation():
    proposal = dict(status="NO_OP", reason="No evidence")
    row = dict(iteration=1, repairs=0, trials=[], structured_proposal=proposal,
               operation_results={"PROPOSAL/0/plan_enhanced":dict(structured_proposal=proposal)})
    live_protocol._generated(row)
    with pytest.raises(ValueError, match="unbound LIVE-A"):
        live_protocol._generated(dict(row, structured_proposal={}))
    row["operation_results"]["MEMORY_UPDATE/0/learn_skill_enhanced"] = {}
    with pytest.raises(ValueError, match="unbound LIVE-A"):
        live_protocol._generated(row)
