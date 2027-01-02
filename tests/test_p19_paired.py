"""Small fault-injection tests. No training, network, paid provider or qualified skill.

The synthetic child receipts below stand in for the costly P7 workers only. The
parent archives, P12 validator, SQLite transitions, metrics and passes are real.
"""
from contextlib import closing
from dataclasses import asdict, replace
import sqlite3
from pathlib import Path
import sys
from types import SimpleNamespace

import pytest

from acceptance.p17_sampler import fixture
from mle_rec import campaign, learned, paired_cycle as paired, sampling, study
from mle_rec.experiment import assignment as cell_assignment
from mle_rec.memory import Memory, scope_of
from mle_rec.schemas import dump, write
from mle_rec.skills import digest
from mle_rec.storage import Store
from mle_rec.study_runner import read
from mle_rec.workspace import Workspace


STAGES = ("reserved", "a_done", "b_running", "decided", "activated")


def _archive(folder, t, state, *, abstain):
    store = Store(folder, create=True)
    with closing(store.db) as db, db:
        store.initialize(asdict(t), state)
        mem = Memory(folder.parent, db)
        scope = scope_of(t, state)
        for i in range(4):
            eid = f"{t.campaign_id}-{i:04d}"
            change = dict(file=sampling.FILE, variable=sampling.VARIABLE, value=[0.,1.,-1.,.5][i])
            direction = digest([scope, {}, change["file"], change["variable"]])
            signature = digest([direction, change, t.random_seeds])
            row = dict(iteration=i, campaign_id=t.campaign_id, experiment_id=eid, phase="COMPLETED",
                       git_commit=str(i), parent_iteration=0 if i else None, parent_commit="0", parent_experiment_id=t.campaign_id+"-0000",
                       promotion_status="REJECTED" if i else "BASELINE", change=change, manifest={},
                       metric_name=t.primary_metric, memory_group=state["study"]["batch"], scope=scope,
                       random_seeds=t.random_seeds, protocol_hash=state["protocol_hash"], skills_used=[],
                       duplicate=dict(signature=signature, status="NEW"),
                       trials=[dict(seed=42, metrics={t.primary_metric: .5 - i/10})])
            db.execute("INSERT INTO mem.episodes VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                       (eid, t.campaign_id, i, scope, t.backbone_name, t.dataset_name, t.task_type,
                        signature, direction, dump(row), "{}", "{}", "{}", "2026-01-01"))
            if i == 3:
                ctx = learned.evidence(mem, t, state, i)
                item = dict.fromkeys(learned.TEXT, "Sampling feedback on development trials")
                item.update(action="new", parents=[], tags=["sampling"], counter_evidence=[], external_ids=[],
                            observations=[x["fact"] for x in reversed(list(ctx["experiments"].values()))],
                            steps=["Inspect training negatives before changing " + sampling.VARIABLE,
                                   "Recheck against the unchanged control."], verification="Check " + t.primary_metric)
                reply = dict(method=None if abstain else item)
                row.update(learned_context_sha256=digest(ctx), learned_output=reply,
                           structured_reflection=dict(request_skill=True), operation_results=dict(op=reply),
                           llm_calls=[dict(operation=learned.OP, key="op", status="LOCAL")])
                learned.persist(mem, t, state, dict(task=t.task_type, dataset=t.dataset_name,
                                backbone=t.backbone_name), row)
                row["skill_event"] = dict(versions=[[s["skill_id"],s["version"]] for s in mem.skills.list()])
            db.execute("INSERT INTO experiments VALUES(?,?)", (i, dump(row)))


@pytest.fixture
def setup(tmp_path, monkeypatch):
    def build(*, abstain=False, decision="REJECTED"):
        root = tmp_path.resolve()
        base = root/"arms"/"Active_17"
        folder = base/"Active_17"
        folder.mkdir(parents=True)
        task = replace(fixture(root), campaign_id=folder.name, max_iterations=4, distill_interval=3,
                       provider="offline_reply", collect_diagnostics=True, mutation_mode=sampling.VERSION)
        spec = dict(version="p7-v15", skill_cycle=paired.VERSION, live=False, cells=[paired.CELL],
                    study_boundary=3, study_rounds=3, study_training_seeds=[1042,1043],
                    diagnostics="p7-observe-v1", inputs=task.inputs())
        arm = dict(protocol="p7-v15", memory=True, static=True)
        initial = dict(skills=[], comparison=arm, batch=digest(spec))
        state = dict(phase="READY", study=initial, inputs=spec["inputs"], status="READY", iterations=3,
                     active=None, used_studies=[], skill_snapshot=[], replies=[], environment={},
                     original=Workspace(folder,task).manifest(Path(task.source_dir)),
                     protocol_hash=digest([spec["inputs"], asdict(task), {}]))
        _archive(folder, task, state, abstain=abstain)
        monkeypatch.setattr(paired.runner, "load", lambda _: (spec, task))
        monkeypatch.setattr(cell_assignment, "resolve", lambda *_: (task, initial, SimpleNamespace(skill_mode=learned.MODE), []))
        starts, runs, subjects = [], [], {}

        def validation(t, parent, batch, cid, advice):
            cfg = campaign.CampaignSpec("fixture", 300, stage="BENCHMARK", skill_mode="STATIC",
                        api_retries=0, invalid_retries=0, actions=dict(steps=6, tools=4, skills=True))
            return (replace(t, campaign_id=cid, random_seeds=[1042,1043], max_iterations=3,
                            llm_call_budget=12), dict(parent, skills=advice), cfg,
                    [dict(actions=[{}, {}, {}])] * 3)
        monkeypatch.setitem(sys.modules, "mle_rec.cycle_policy", SimpleNamespace(validation=validation))

        class FixtureHarness:
            def __init__(self, path):
                self.path = path

            @classmethod
            def initialize(cls, path, t, *, study, config, replies):
                child = path/t.campaign_id
                args = (child, t, study, config, replies, spec, paired.CELL, task, initial)
                paired.authorize(*args)
                subjects[path.name] = args
                starts.append(path.name)
                child.mkdir(parents=True)
                return cls(child)

            def run(self, command, count=1):
                path = self.path/"fixture.json"
                if command == "baseline":
                    assert not path.exists()
                    index = 0
                else:
                    assert command == "run"
                    index = read(path)["iterations"] + count
                runs.append((self.path.parent.name, command, count))
                result = dict(iterations=index, active=None, status="COMPLETED" if index == 3 else "READY")
                write(path, dump(result))
                return result

        def inspect(path, run, plan, *, final):
            t, assignment, _, _ = run
            status = read(path/t.campaign_id/"fixture.json")
            if not final:
                return status
            assert status["iterations"] == 3
            win = path.name == "B" and decision == "VALIDATED"
            pair = [[s["skill_id"],s["version"]] for s in assignment["skills"]]
            rows = [dict(promotion_status="BASELINE", primary_metric=.2)]
            for i in range(1,4):
                rows.append(dict(experiment_id=f"{t.campaign_id}-{i}", hypothesis="test", plan="plan",
                           phase="COMPLETED", promotion_status="PROMOTED" if win and i == 1 else "REJECTED",
                           primary_metric=.3, execution_status="SUCCESS", verification={"G1":dict(status="PASS")},
                           duplicate=dict(status="NEW"), gpu_seconds=2., provider_calls=4, skills_used=pair))
            return dict(study.metrics(rows,t), complete=decision != "INCONCLUSIVE", total_calls=12,
                        total_charged_seconds=8., wall=10., baseline=.2, agent_fingerprint="fixture",
                        baseline_sha256="fixture")
        monkeypatch.setattr(paired, "Harness", FixtureHarness)
        monkeypatch.setattr(paired, "_inspect", inspect)
        return SimpleNamespace(base=base, args=(base,folder,task,arm,spec,state), starts=starts,
                               runs=runs, subjects=subjects)
    return build


def _interrupt(monkeypatch, f, point):
    def stop(stage):
        if stage == point:
            raise RuntimeError("injected crash")
    with monkeypatch.context() as mp:
        mp.setattr(paired, "checkpoint", stop)
        with pytest.raises(RuntimeError, match="injected crash"):
            paired.boundary(*f.args)
    assert not (f.base/"study_result.json").exists()
    with pytest.raises(ValueError, match="unpublished"):
        paired.verify(*f.args)


@pytest.mark.parametrize("stage", [None, *STAGES])
@pytest.mark.parametrize("decision", ["VALIDATED", "REJECTED"])
def test_interruptions_and_idempotence(setup, monkeypatch, stage, decision):
    f = setup(decision=decision)
    if stage:
        _interrupt(monkeypatch, f, stage)
    report = paired.boundary(*f.args)
    assert report == paired.verify(*f.args) == paired.boundary(*f.args)
    assert report["decision"] == decision and report["phase"] == "PUBLISHED"
    assert report["usage"] == dict(iterations=6, calls=24, seconds=16., wall=20., tokens=0, usd=0, requests=0)
    assert report["remaining"]["wall"] == 580 and report["remaining"]["calls"] == 0
    assert f.starts == ["A", "B"] and f.runs == [("A","baseline",1), ("A","run",3), ("B","baseline",1),
                                               ("B","run",1), ("B","run",2)]
    exposure = [[report["skill_id"], 1]]
    assert report["arms"]["A"]["skills_per_iteration"] == [[]] * 3
    assert report["arms"]["B"]["skills_per_iteration"] == [exposure] * 3
    with closing(sqlite3.connect(f.base/"knowledge.sqlite3")) as db:
        assert db.execute("SELECT report FROM studies").fetchall() == [(dump(report),)]
        assert db.execute("SELECT count(*) FROM skill_events WHERE status='ACTIVE'").fetchone() == (int(decision=="VALIDATED"),)


def test_no_candidate_and_inconclusive(setup):
    f = setup(abstain=True)
    assert paired.boundary(*f.args)["decision"] == paired.verify(*f.args)["decision"] == "NO_CANDIDATE"
    assert not f.starts and not (f.base/"study_reservation.json").exists()


def test_inconclusive_no_retrial(setup):
    f = setup(decision="INCONCLUSIVE")
    assert paired.boundary(*f.args)["decision"] == paired.boundary(*f.args)["decision"] == "INCONCLUSIVE"
    assert f.starts == ["A", "B"]
    with closing(sqlite3.connect(f.base/"knowledge.sqlite3")) as db:
        assert db.execute("SELECT status FROM skills").fetchall() == [("CANDIDATE",)]


@pytest.mark.parametrize("error", ["orphan", "plan", "overlap", "sealed", "missing", "wrong-stage", "foreign"])
def test_refuse_before_dispatch(setup, monkeypatch, error):
    f = setup()
    if error == "orphan":
        write(f.base/"study_reservation.json", "{}")
    elif error == "overlap":
        f.args[4]["study_training_seeds"] = [42, 1043]
    elif error == "sealed":
        write(f.base.parent.parent/"sealed.json", "{}")
    elif error == "wrong-stage":
        f.args[4]["skill_cycle"] = "off"
    elif error == "foreign":
        f.args[3]["memory"] = False
    else:
        _interrupt(monkeypatch, f, "reserved" if error == "plan" else "b_running")
        if error == "plan":
            write(next((f.base/"studies").glob("*/plan.json")), "{}")
        else:
            next((f.base/"studies").glob("*/B/*/fixture.json")).unlink()
    previous = list(f.runs)
    with pytest.raises(ValueError, match="PAUSED"):
        paired.boundary(*f.args)
    assert f.runs == previous and not (f.base/"study_result.json").exists()


def test_authorization_and_report_integrity(setup, monkeypatch):
    f = setup()
    _interrupt(monkeypatch, f, "b_running")
    child, t, assigned, cfg, script, *tail = f.subjects["B"]
    for changed in ((child.parent/"other",t,assigned,cfg,script),
                    (child,replace(t, provider="local_policy"),assigned,cfg,script),
                    (child,t,dict(assigned,skills=[]),cfg,script), (child,t,assigned,replace(cfg,max_wall_seconds=1),script),
                    (child,t,assigned,cfg,[])):
        with pytest.raises(ValueError, match="PAUSED"):
            paired.authorize(*changed,*tail)
    report = paired.boundary(*f.args)
    write(f.base/"study_result.json", dump(dict(outcome=dict(report, decision="VALIDATED"), wall=20)))
    with pytest.raises(ValueError, match="study_result"):
        paired.verify(*f.args)
    with pytest.raises(ValueError, match="PAUSED"):
        paired.authorize(*f.subjects["B"])


def test_unknown_call_and_budget_drift(tmp_path):
    t = SimpleNamespace(gpu_budget=dict(experiment_seconds=10, campaign_seconds=10), llm_call_budget=1)
    state = dict(calls=1, seconds=0., campaign=dict(actions=dict(steps=3)))
    call = dict(id=1, key="action", model="offline_reply", status="PENDING", input_tokens=0,output_tokens=0,estimated_usd=0)
    row = dict(operation_results={}, llm_calls=[call], iteration=1, provider_calls=1, attempts=[], job=None,gpu_seconds=0.)
    with pytest.raises(ValueError, match="unknown"):
        paired._meter(tmp_path, t, state, [row], False)
    call["status"] = "LOCAL"
    row["operation_results"]["action"] = {}
    paired._meter(tmp_path, t, state, [row], False)
    state["seconds"] = 1
    with pytest.raises(ValueError, match="budget"):
        paired._meter(tmp_path, t, state, [row], False)


def test_real_campaign_spec_and_created_prefix(tmp_path):
    """Validate re-open checks without launching the P7 training worker."""
    root = tmp_path.resolve()
    t = replace(fixture(root), campaign_id="vfixtureA", max_iterations=3, random_seeds=list(paired.SEEDS),
                provider="offline_reply", collect_diagnostics=True, mutation_mode=sampling.VERSION)
    folder = root/t.campaign_id
    folder.mkdir()
    assignment = dict(skills=[], batch="fixture", comparison=dict(protocol="p7-v15", static=True, memory=True))
    cfg = campaign.CampaignSpec("fixture", 300, stage="BENCHMARK", skill_mode="STATIC", api_retries=0,
              invalid_retries=0, actions=dict(version="actions-v1", diagnostics="p7-observe-v1", skills=True),
              retrieval=dict(version="memory-v1", mode="legacy"))
    script = [dict(actions=[], reflect_enhanced={})] * 3
    state = dict(study=assignment, inputs=t.inputs(), original=Workspace(folder,t).manifest(Path(t.source_dir)),
                 environment={}, protocol_hash=digest([t.inputs(), asdict(t), {}]), calls=0, seconds=0.,
                 status="CREATED", iterations=0, replies=script, active=None, champion=None)
    store = Store(folder, create=True)
    with closing(store.db):
        campaign.initialize(folder, store, t, state, cfg)
        store.initialize(asdict(t), state)
    write(folder/"task.resolved.json", dump(asdict(t)))
    write(folder/"environment.json", dump({}))
    args = root, (t,assignment,cfg,script), dict(scope=scope_of(t,state), batch="fixture")
    assert paired._inspect(*args, final=False)["status"] == "CREATED"
    write(folder/"campaign_spec.json", "{}")
    with pytest.raises(ValueError, match="campaign_spec"):
        paired._inspect(*args, final=False)


def test_idle_resume_and_revoke(setup, monkeypatch):
    f = setup(decision="VALIDATED")
    _interrupt(monkeypatch, f, "activated")
    f.args[-1]["interventions"] = [dict(action="resume", iteration=None)]
    report = paired.boundary(*f.args)
    with closing(sqlite3.connect(":memory:")) as db, db:
        Memory(f.base, db).skills.deprecate(report["skill_id"], 1)
    with pytest.raises(ValueError, match="revoked"):
        paired.verify(*f.args)


def test_excess_total_and_reused_evidence(setup):
    f = setup()
    result = paired.boundary(*f.args)
    arms = result["arms"]
    with pytest.raises(ValueError, match="paired budget"):
        paired._decision(dict(result, total_budgets=dict(result["total_budgets"], calls=23)), arms)
    with pytest.raises(ValueError, match="overlapping experiments"):
        paired._decision(result, dict(arms,B=arms["A"]))
