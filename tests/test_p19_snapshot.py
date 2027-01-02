"""P19 offline custody. Synthetic upstream workers only; no edits to existing studies."""
from contextlib import closing
from dataclasses import replace
import sqlite3
from types import SimpleNamespace

import pytest

from mle_rec import campaign, cycle_snapshot as snap, paired_cycle as paired, study_runner as runner, v15
from mle_rec.experiment import sealing
from mle_rec.cycle_policy import verify_followup
from mle_rec.harness import Harness
from mle_rec.memory import Memory, scope_of
from mle_rec.schemas import dump, fingerprint, write
from mle_rec.skills import digest
from mle_rec.storage import Store
from test_p19_paired import setup as paired_setup


@pytest.fixture
def source(paired_setup, monkeypatch, tmp_path_factory, request):
    decision = getattr(request, "param", "VALIDATED")
    f = paired_setup(abstain=decision == "NO_CANDIDATE", decision=decision)
    base, folder, original, arm, spec, state = f.args
    root = base.parent.parent
    report = paired.boundary(*f.args)
    assert report["decision"] == decision
    # Exercise the real activation and later snapshot boundary against the isolated
    # P12/SQLite fixture. No artificial provider or submission enters any Study group.
    store = Store(folder)
    with closing(store.db) as db:
        memory = Memory(base, db)
        state["campaign"] = dict(stage="BENCHMARK", skill_mode="LEARNED_V1", skill_distill_interval=3)
        campaign.boundary(SimpleNamespace(state=state, memory=memory, task=original, db=store), 4)
        result = state["skill_snapshot"]
        assert bool(result) == (decision == "VALIDATED")
        steps = [dict(name="memory"), dict(name="skills", id="fixture", status="OK" if result else "EMPTY",
                 skills=dict(result=result, sha256=digest(result))),
                 dict(name="abstain", status="ABSTAINED", cited=["EV:action:fixture"])]
        row = dict(iteration=4, experiment_id="Active_17-0004", phase="COMPLETED", actions=steps,
                   trials=[], git_commit=None, protocol_hash=state["protocol_hash"])
        state.update(status="COMPLETED", iterations=4)
        store.save(state, row, "fixture_followup")

    def fixture_closure(directory, batch, task):
        # No worker artifacts in this fixture. Retain sealed's pin/closure comparison
        # and the actual paired verifier, including fresh SQLite + both child checks.
        assert root == directory and original == task
        saved, rows = runner.checkpoint(folder), runner.history(folder)
        verified = paired.verify(base, folder, task, arm, batch, saved)
        verify_followup(rows, saved)
        winner = dict(state=digest(saved), history=digest(rows), skill_cycle=digest(verified))
        return dict(version=v15.VERSION, batch=digest(batch), winners={original.campaign_id: winner})

    monkeypatch.setattr(sealing, "closure", fixture_closure)
    write(root / "batch.json", dump(spec))
    seal_pin = runner.seal(root)
    task = replace(original, campaign_id="p19-new", collect_diagnostics=False, max_iterations=1,
                   max_repairs=0, llm_call_budget=2)
    outside = tmp_path_factory.mktemp("p19")
    return SimpleNamespace(root=root, base=base, target=outside / "new", path=outside / "advice.json",
             report=report, task=task, state=state,
             grant=dict(seal_pin=seal_pin, skill=report.get("skill_id", "missing") + "@1"))


@pytest.fixture
def exported(source):
    pin = snap.export(source.root, source.path, source.task, **source.grant)
    assert pin == fingerprint(source.path)
    source.grant["pin"] = pin
    return source


def test_isolated_campaign_delivery(exported):
    f = exported
    data = snap.verify(f.root, f.path, f.task, **f.grant)
    assert data == runner.read(f.path) and data["version"] == snap.VERSION
    assert data["advice"]["trust"] == "UNTRUSTED_ADVICE" and data["held_out"] == paired.SEEDS
    assert data["scope"] == scope_of(f.task, f.state) and data["report_sha256"] == digest(f.report)
    assert not any(k in dump(data) for k in ("Active_17-000", "observations", "supporting_experiments",
        "counter_evidence", "interpretation", "training_config", "replies", "arms", str(f.root)))
    with pytest.raises(ValueError, match="qualified skill required"):
        v15.advice(data, f.task)
    h = snap.initialize(f.target, f.root, f.path, f.task, **f.grant)
    assert type(h) is Harness
    initial = runner.checkpoint(h.root)
    cfg = initial["campaign"]
    assert not initial["study"] and cfg["stage"] == "OFFLINE" and cfg["skill_mode"] == "STATIC"
    assert initial["skill_snapshot"] == cfg["skill_policy"]["active_snapshot"] == [data["advice"]]
    assert cfg["skill_policy"]["pin"] == f.grant["pin"] and initial["calls"] == 0
    assert initial["original"] == f.state["original"] and scope_of(f.task, initial) == data["scope"]
    with closing(sqlite3.connect(f.target / "knowledge.sqlite3")) as db:
        for table in ("episodes", "failures", "semantic", "skills", "skill_events", "studies", "external_sources"):
            assert not db.execute(f"SELECT 1 FROM {table}").fetchone()
    # Real ordinary P17 CPU baseline and proposal delivery; abstain, never claim benefit.
    assert h.run("baseline")["status"] == "READY"
    end = h.run("run")
    assert end["status"] == "COMPLETED" and end["calls"] == 1 and end["champion"] == 0
    baseline, row = runner.history(h.root)
    assert baseline["trials"] and not row["trials"] and row["proposal_status"] == "INSUFFICIENT_EVIDENCE"
    view = runner.read(h.root / row["experiment_id"] / row["research_contexts"][0]["file"])
    assert view["active_skills"] == [data["advice"]]
    assert [x["experiment_id"] for x in view["recent_experiments"]] == [baseline["experiment_id"]]
    assert not view["retrieved_memory"].get("experiments")
    assert row["skills_used"] == [[f.report["skill_id"], 1]] and not row["skill_exposure"]["claimed"]


@pytest.mark.parametrize("source", ["REJECTED", "INCONCLUSIVE", "NO_CANDIDATE"], indirect=True)
def test_no_export_without_qualification(source):
    f = source
    with pytest.raises(ValueError, match="no qualified"):
        snap.export(f.root, f.path, f.task, **f.grant)
    assert not f.path.exists()


def test_independent_pins_and_no_extra_payload(exported):
    f = exported
    with pytest.raises(ValueError, match="unsealed"):
        snap.verify(f.path.parent, f.path, f.task, **f.grant)
    with pytest.raises(FileExistsError):
        snap.export(f.root, f.path, f.task, seal_pin=f.grant["seal_pin"], skill=f.grant["skill"])
    for key in ("pin", "seal_pin"):
        bad = dict(f.grant, **{key: "0" * 64})
        with pytest.raises(ValueError, match="pin|seal"):
            snap.initialize(f.target, f.root, f.path, f.task, **bad)
    original = runner.read(f.path)
    for bad in (dict(original, advice=dict(original["advice"], procedure="different")),
                dict(original, report_sha256="f" * 64), dict(original, held_out=[42, 1043]),
                dict(original, private_episodes=[]), dict(original, cell="Validated_17")):
        clone = f.path.with_name("forged.json")
        clone.write_bytes(dump(bad).encode())
        with pytest.raises(ValueError, match="differs"):
            snap.initialize(f.target, f.root, clone, f.task, **dict(f.grant, pin=fingerprint(clone)))
    assert not f.target.exists()


def test_no_transfer_to_other_task_version_or_group(exported):
    f = exported
    for changes in (dict(campaign_id="p19-different"), dict(campaign_id="Evolve_17"),
                    dict(provider="local_policy"), dict(mutation_mode="NUMERIC_ONLY"),
                    dict(task_name="other"), dict(protocol=dict(f.task.protocol, k=5)),
                    dict(random_seeds=paired.SEEDS), dict(training_config=dict(f.task.training_config, lr=.5))):
        with pytest.raises(ValueError, match="audience|scope"):
            snap.initialize(f.target, f.root, f.path, replace(f.task, **changes), **f.grant)
    with pytest.raises(ValueError, match="unauthorized"):
        snap.verify(f.root, f.path, f.task, **dict(f.grant, skill=f.report["skill_id"] + "@2"))
    with pytest.raises(ValueError, match="independent directory"):
        snap.initialize(f.base / "other", f.root, f.path, f.task, **f.grant)
    assert not f.target.exists()


@pytest.mark.parametrize("fault", ["report", "seeds", "exposure", "group", "retired", "inactive"])
def test_recheck_origin_on_import(exported, fault):
    f = exported  # Corrupt this test's disposable synthetic fixtures only.
    if fault == "report":
        path = f.base / "studies" / f.report["study_id"] / "report.json"
        write(path, dump(dict(f.report, decision="REJECTED")))
    else:
        with closing(sqlite3.connect(f.base / "knowledge.sqlite3")) as db, db:
            if fault in ("seeds", "exposure"):
                if fault == "seeds":
                    f.report["seeds"] = [42, 1043]
                else:
                    f.report["arms"]["B"]["skills_per_iteration"][0] = []
                db.execute("UPDATE studies SET report=?", (dump(f.report),))
            elif fault == "group":
                db.execute("UPDATE episodes SET facts=json_set(facts,'$.memory_group','other') WHERE iteration=1")
            else:
                db.execute("UPDATE skills SET status=?", ("DEPRECATED" if fault == "retired" else "VALIDATED",))
    with pytest.raises(ValueError, match="PAUSED"):
        snap.initialize(f.target, f.root, f.path, f.task, **f.grant)
    assert not f.target.exists()


def test_revocation_does_not_mutate_existing_freeze(exported):
    f = exported
    h = snap.initialize(f.target, f.root, f.path, f.task, **f.grant)
    before = runner.checkpoint(h.root)
    with pytest.raises(ValueError, match="fresh"):
        snap.initialize(f.target, f.root, f.path, f.task, **f.grant)
    marker = snap.revoke(f.root, seal_pin=f.grant["seal_pin"])
    assert marker.parent == f.root.parent and marker == snap.revoke(f.root, seal_pin=f.grant["seal_pin"])
    copy = f.path.with_name("other.json")
    copy.write_bytes(f.path.read_bytes())
    with pytest.raises(ValueError, match="revoked"):
        snap.initialize(f.target.parent / "after", f.root, copy, f.task, **f.grant)
    with pytest.raises(ValueError, match="revoked"):
        snap.export(f.root, f.path.with_name("again.json"), f.task,
                    seal_pin=f.grant["seal_pin"], skill=f.grant["skill"])
    assert runner.checkpoint(h.root) == before and fingerprint(f.path) == f.grant["pin"]
    assert digest(runner.read(f.root / "sealed.json")) == f.grant["seal_pin"]


def test_ordinary_campaign_has_no_implicit_import(exported):
    f = exported
    cfg = campaign.CampaignSpec("No grant", 900, skill_mode="STATIC")
    replies = [dict(plan_enhanced=dict(status="NO_OP", reason="No new evidence"), reflect_enhanced={})]
    h = Harness.initialize(f.target, f.task, config=cfg, replies=replies)
    assert runner.checkpoint(h.root)["skill_snapshot"] == []
    assert "pin" not in runner.read(h.root / "campaign_spec.json")["skill_policy"]
