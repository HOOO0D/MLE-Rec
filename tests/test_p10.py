"""CPU-only retrieval boundaries. Stub vectors here exercise the index, never the benchmark."""
from dataclasses import replace
import json
from pathlib import Path
import shutil
import sqlite3
import time

import pytest

from acceptance.p10_retrieval import insert
from mle_rec import retrieval as R
from mle_rec.agent import MockProvider
from mle_rec.campaign import CampaignSpec
from mle_rec.context import ResearchContext, available_ids
from mle_rec.harness import ExperimentManager, Harness
from mle_rec.memory import Memory, scope_of, size
from mle_rec.schemas import TaskSpec, dump, fingerprint
from mle_rec.skills import now
from mle_rec.storage import Store
from mle_rec.study_runner import ROOT, freeze, run_cell, history, directory, seal
from mle_rec.verification import GateError, reports


class Unit:
    dimension = 2
    fingerprint = "test"
    def encode(self, texts):
        return [[1., 0.] for _ in texts]


def config(mode, **kwargs):
    return dict(version=R.VERSION, mode=mode, **kwargs)


@pytest.fixture
def task():
    return replace(TaskSpec.load(ROOT/"configs/tasks/mock.yaml"), context_mode="ENHANCED_CONTEXT",
                   max_iterations=2)


@pytest.fixture
def data(tmp_path, task):
    db = sqlite3.connect(":memory:")
    m = Memory(tmp_path, db)
    m.encoder, m.encoder_path = Unit(), R.DEFAULT
    state = dict(campaign=dict(retrieval=config("hybrid", recent=0, k=10)),
                 iterations=5, active=5, original={}, inputs={}, started_at=time.time()+10)
    scope = scope_of(task, state)
    with db:
        for i in (2, 1):
            insert(m, task, scope, "demo", i, "hypothesis " + str(i), "edit", "reflection")
    yield m, state, scope
    db.close()


def test_authorization_and_derived_records(data, task):
    m, s, scope = data
    with m.db:
        insert(m, task, scope, "demo", 3, "secret", hidden=True)
        insert(m, task, scope, "demo", 4, "secret", sealed=True)
        insert(m, task, scope, "demo", 5, "secret")
        insert(m, task, scope, "demo", 6, "secret")
        outside = insert(m, task, "b"*64, "remote", 1, "foreign")
        group = insert(m, task, scope, "another", 1, "secret", memory_group="other")
        m.db.execute("INSERT INTO mem.failures VALUES(?,?,?,?,?)", ("demo-0001", 0, scope,
            "failure", dump(dict(failed_modification="wrong update", supporting_evidence=dict(check="G1")))))
        for i in (2, 5):
            m.db.execute("INSERT INTO mem.semantic VALUES(?,?,?,?,?,?)",
                         (str(i), scope, "finding", dump([{"id":f"demo-{i:04d}"}]),
                          "allowed" if i == 2 else "secret", now()))
        skill = m.skills.propose(scope, dict(backbone="a", dataset="b", task="c"),
                                 "RESEARCH", ["demo-0001", "demo-0002"], "method")
        sid = skill["skill_id"]
        m.skills.organize(sid, 1)
    s["skill_snapshot"] = [m.skills.advice(skill)]
    trace = {}
    result = m.retrieve(task, s, "hypothesis", trace=trace)
    assert set(trace["candidates"]) == {"demo-0001", "demo-0002", "failure:demo-0001:0", "semantic:2"}
    assert "secret" not in dump(result) and not result["skills"]
    assert result["failures"] and result["semantic"]
    with m.db:
        m.skills.record_study(dict(skill_id=sid, version=1, study_id="fixture", decision="VALIDATED"))
        active = m.skills.activate(sid, 1)
    assert not m.retrieve(task, s, "method")["skills"]
    s["skill_snapshot"] = [m.skills.advice(active)]
    assert m.retrieve(task, s, "method")["skills"][0]["skill_id"] == sid
    assert not m.retrieve(task, s, "method", exclude="demo-0001")["skills"]
    assert not m.retrieve(task, s, "method", exclude="demo-0001")["failures"]
    assert not m.retrieve(task, s, "method", exclude="demo-0002")["semantic"]
    with m.db:
        m.skills.deprecate(sid, 1)
    assert not m.retrieve(task, s, "method")["skills"]
    s["campaign"]["retrieval"]["grants"] = {outside:"b"*64, group:scope}
    refs = m.retrieve(task, s, "foreign", trace=trace)["experiments"]
    assert next(x for x in refs if x["id"] == outside)["applicability"] == "CONTEXT_REFERENCE"
    assert group not in trace["candidates"]
    s["retrieval_cutoff"] = "2000-01-01T00:00:00+00:00"
    assert not any(m.retrieve(task, s, "method").values())
    s["sealed"] = True
    assert not any(m.retrieve(task, s, "method", trace=trace).values()) and trace["sealed"]


def test_atomic_index_reconciliation_and_fusion(data, task):
    m, state, _ = data
    trace = {}
    def run(**kwargs):
        return m.retrieve(task, state, "hypothesis", trace=trace, **kwargs)["experiments"]
    assert [x["id"] for x in run()] == ["demo-0001", "demo-0002"]
    assert trace["ranking"][0]["score"] == pytest.approx(2/61)
    original = trace["index"]
    run()
    assert trace["encoded"] == 0
    with m.db:
        m.db.execute("UPDATE mem.retrieval_v1 SET embedding=x'00' WHERE id='demo-0001'")
    assert run() and trace["encoded"] == 1
    with m.db:
        m.db.execute("""UPDATE mem.episodes SET projection=json_set(projection,'$.hypothesis','revised')
                        WHERE id='demo-0001'""")
        m.db.execute("DELETE FROM mem.episodes WHERE id='demo-0002'")
    assert run()[0]["hypothesis"] == "revised"
    assert trace["index"] != original and trace["encoded"] == 1 and len(run()) == 1
    assert m.db.execute("SELECT count(*) FROM mem.retrieval_v1").fetchone()[0] == 1
    m.encoder.fingerprint = "switched"
    run()
    assert trace["encoded"] == 1
    old = m.db.execute("SELECT * FROM mem.retrieval_v1").fetchall()
    m.encoder.dimension = 3
    with pytest.raises(ValueError, match="dimension"):
        run()
    class Crash(Unit):
        def encode(self, texts):
            raise KeyboardInterrupt
    m.encoder = Crash()
    with pytest.raises(KeyboardInterrupt):
        run(rebuild=True)
    assert m.db.execute("SELECT * FROM mem.retrieval_v1").fetchall() == old
    m.encoder = Unit()
    assert run(rebuild=True) and trace["encoded"] == 1
    with m.db:
        m.db.execute("DELETE FROM mem.episodes")
    assert run() == [] and not m.db.execute("SELECT * FROM mem.retrieval_v1").fetchall()
    with pytest.raises(ValueError):
        R.vector([1., float("nan")], 2)


def test_off_and_legacy_no_implicit_encoder(data, task, monkeypatch):
    memory, state, _ = data
    monkeypatch.setattr(R, "BGE", lambda *_: pytest.fail("encoder in disabled arm"))
    memory.encoder = None
    state["campaign"]["retrieval"] = config("off")
    assert not any(memory.retrieve(task, state, "edit").values())
    state["campaign"]["retrieval"] = config("legacy", recent=1)
    result = memory.retrieve(task, state, "edit")
    assert result["recent"][0]["experiment_id"] == "demo-0002"
    assert result["experiments"][0]["id"] == "demo-0001"
    state["campaign"]["retrieval"] = config("dense")
    state["study"] = dict(comparison=dict(memory=False, references=[dict(id="hidden")]))
    assert not any(memory.retrieve(task, state, "query").values())
    assert not memory.db.execute("SELECT name FROM mem.sqlite_master WHERE name='retrieval_v1'").fetchone()


def test_missing_encoder_and_budget(data, task, tmp_path):
    m, s, _ = data
    s["campaign"]["retrieval"] = config("dense", model_dir=str(tmp_path))
    with pytest.raises(ValueError, match="unavailable"):
        m.retrieve(task, s, "query")
    s["campaign"]["retrieval"] = config("hybrid", recent=0)
    tiny = replace(task, memory_context_bytes=512)
    result = m.retrieve(tiny, s, "query")
    assert size(result) <= 512 and len(result["experiments"]) < 2
    for invalid in (config("unknown"), config("dense", k=-1), config("off", permissions=True)):
        with pytest.raises(ValueError):
            R.policy(invalid)


def test_copy_migration(data, task, tmp_path):
    memory, state, _ = data
    old = tmp_path/"knowledge.sqlite3"
    before = fingerprint(old)
    dest = tmp_path/"copy"
    dest.mkdir()
    shutil.copyfile(old, dest/old.name)
    db = sqlite3.connect(":memory:")
    try:
        m = Memory(dest, db)
        m.encoder, m.encoder_path = Unit(), R.DEFAULT
        assert len(m.retrieve(task, state, "edit")["experiments"]) == 2
        assert db.execute("SELECT count(*) FROM mem.retrieval_v1").fetchone()[0] == 2
        assert fingerprint(old) == before
    finally:
        db.close()


def test_actual_delivery_and_citation(task, tmp_path, monkeypatch):
    original = MockProvider.complete
    def cite(provider, op, view):
        reply = original(provider, op, view)
        if view["retrieved_memory"].get("experiments"):
            ref = view["retrieved_memory"]["experiments"][0]
            if op == "plan_enhanced":
                reply["hypothesis"]["evidence_ids"] = [ref["evidence_id"]]
            else:
                reply["OBSERVED_FACT"] = [ref["evidence_id"]]
        return reply
    monkeypatch.setattr(MockProvider, "complete", cite)
    h = Harness.initialize(tmp_path, task, config=CampaignSpec("delivery", 240,
                           retrieval=config("legacy", recent=0), skill_mode="STATIC"))
    h.run("baseline")
    state = h.run("run", 2)
    row = history(h.root)[2]
    assert state["calls"] == 4
    for trace in row["retrievals"]:
        assert trace["provided"] == trace["cited"] == ["demo-0001"]
        assert trace["status"] == "OK" and trace["seconds"] > 0
    assert h.run("resume")["seconds"] == state["seconds"]
    db = Store(h.root)
    try:
        manager = ExperimentManager(h.root, db)
        with pytest.raises(ValueError, match="inactive"):
            manager.query_memory("cannot choose an archived phase")
    finally:
        db.db.close()


def test_study_off_no_side_channel(task, tmp_path):
    root = tmp_path/"study"
    cell = freeze(root, task, ["G3"], [17], retrieval=config("dense", model_dir="missing"))["cells"][0]
    state = run_cell(root, cell["id"])
    folder = directory(root, cell)/cell["id"]
    row = history(folder)[2]
    assert state["status"] == "COMPLETED" and row["retrievals"][0]["mode"] == "off"
    for name in ("research_context_0.json", "reflection_context_0.json"):
        view = json.loads((folder/row["experiment_id"]/name).read_text(encoding="utf-8"))
        assert not view["retrieved_memory"] and not view["recent_experiments"]
        assert not view["experiment_comparison"] and not view.get("immediate_feedback")
        assert not view.get("stagnation_review") and not view.get("outcome", {}).get("novelty")
        assert view["active_skills"] and all(x["skill_id"].startswith("static-") for x in view["active_skills"])
    seal(root)
    db = Store(folder)
    try:
        m = Memory(folder.parent, db.db)
        t, s = db.load()
        assert not any(m.retrieve(t, s, "query").values())
    finally:
        db.db.close()


def test_tool_off_and_interrupted_reservation(task, tmp_path):
    h = Harness.initialize(tmp_path, task, config=CampaignSpec("operator", 240,
                           retrieval=config("off"), skill_mode="STATIC"))
    h.run("baseline")
    with h.lock:
        db = Store(h.root)
        try:
            manager = ExperimentManager(h.root, db)
            row = manager.create(False)
            manager.advance(row)
            with pytest.raises(ValueError):
                manager.query_memory(dict(mode="dense"))
            assert not any(manager.query_memory("archived evidence").values())
            row = db.get(1)
            trace = row["retrievals"][0]
            assert trace["tool"] and trace["provided"] == [] and trace["seconds"] > 0
            row["retrievals"].append(dict(status="PENDING", limit=2))
            db.save(manager.state, row, "retrieval_reserved")
            seconds = manager.state["seconds"]
            with pytest.raises(GateError, match="unknown retrieval"):
                manager.query_memory("retry")
            assert manager.state["seconds"] == pytest.approx(seconds+2)
            assert db.get(1)["retrievals"][-1]["estimated"]
        finally:
            db.db.close()


def test_context_pruning_drops_evidence_ids(data, task, tmp_path):
    m, state, _ = data
    memory = m.retrieve(task, state, "hypothesis")
    for item in memory["experiments"]:
        item["interpretation"] = "大"*4000
    parent = dict(experiment_id="demo-0000", primary_metric=.5, verification=reports("demo-0000"),
                  random_seeds=[42])
    view = ResearchContext(replace(task, context_bytes=4096), tmp_path).build(parent, memory,
            {"model.py":dict(editable={"STEP_SIZE":.25})}, {"calls":2})
    row = dict(retrievals=[{}], phase="PROPOSAL", memory_retrieval={})
    R.delivery(row, view)
    assert not row["retrievals"][0]["provided"]
    assert not any(x.startswith("EV:memory:") for x in available_ids(view))


def test_bge_real_cpu_if_installed():
    from mle_rec.embedding import BGE, DEFAULT
    if not Path(DEFAULT).expanduser().exists():
        pytest.skip("no local BGE snapshot")
    model = BGE()
    assert model.tokens("测试中文") == [101, 3844, 6407, 704, 3152, 102]
    first, second = model.encode(["梯度消失", "梯度消失"])
    assert first == second and len(first) == 512 and sum(x*x for x in first) == pytest.approx(1)
