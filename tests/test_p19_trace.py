"""Synthetic rows only: exercise Store/ATTACH and the public projection, not qualification."""
from contextlib import closing
from dataclasses import asdict, replace
import sqlite3

import pytest

from acceptance.p17_sampler import fixture
from mle_rec import cycle_policy, learned, paired_cycle, research_trace, sampling, v15_report
from mle_rec.memory import Memory
from mle_rec.retrieval import Document
from mle_rec.schemas import dump, write
from mle_rec.skills import digest
from mle_rec.storage import Store
from mle_rec.study_runner import directory, read


CELL = paired_cycle.CELL
PRIVATE = "PRIVATE_FREE_TEXT_NOT_FOR_EXPORT"


@pytest.fixture
def archive(tmp_path):
    task = replace(fixture(tmp_path), campaign_id=CELL["id"], mutation_mode=sampling.VERSION,
                   max_iterations=4, distill_interval=3)
    base = directory(tmp_path, CELL)
    folder = base/task.campaign_id
    folder.mkdir(parents=True)
    state = dict(original={}, inputs=task.inputs(), protocol_hash=digest("protocol"),
                 study=dict(batch=digest("batch"), comparison=dict(skill_cycle="bootstrap-v1")),
                 campaign=dict(skill_mode=learned.MODE))
    store = Store(folder, create=True)
    with closing(store.db):
        store.memory = Memory(base, store.db)
        store.initialize(asdict(task), state)
        store.save(state, _row(task, 0), "baseline")
        yield store, task, state


def _row(task, i):
    cid = task.campaign_id
    trial = dict(seed=42, metrics={"NDCG@10": .5 - .1*i})
    row = dict(experiment_id=f"{cid}-{i:04d}", iteration=i, campaign_id=cid, phase="COMPLETED",
               parent_iteration=0 if i else None, parent_experiment_id=f"{cid}-0000" if i else None,
               parent_commit="0"*40 if i else None, git_commit=str(i)*40, manifest={},
               protocol_hash=digest("protocol"), metric_name=task.primary_metric, random_seeds=task.random_seeds,
               hypothesis=PRIVATE, reflection=PRIVATE, plan=PRIVATE, modification_summary=PRIVATE,
               execution_status="SUCCESS", promotion_status="REJECTED" if i else "BASELINE",
               verification={f"G{g}":dict(status="PASS") for g in range(5)}, parameters=1,
               sampling_witnesses={"42":dict(mean_train_frequency=1.2 if i else 1.)},
               trials=[trial], confirmation=[trial], primary_metric=trial["metrics"]["NDCG@10"],
               attempts=[], gpu_seconds=1, repairs=0)
    if 1 <= i <= 3:
        plan = cycle_policy.script(task)[i-1]["actions"][-1]["parameters"]
        plan["hypothesis"]["external_claim"] = PRIVATE
        ids = [Document("experiments", f"{cid}-{i-1:04d}", {}, "").evidence_id] if i > 1 else []
        row.update(proposal_status="PROPOSED", change=plan["change"], structured_proposal=plan,
                   structured_reflection=dict(INTERPRETATION=PRIVATE, request_skill=i==3),
                   actions=[dict(name="submit", status="SUBMITTED", visible=ids, cited=ids)])
    if i == 4:
        row.update(proposal_status="INSUFFICIENT_EVIDENCE", execution_status="SKIPPED", promotion_status="SKIPPED",
                   trials=[], sampling_witnesses={}, git_commit=None, primary_metric=None,
                   actions=[dict(name="skills", status="EMPTY", skills=dict(result=[], sha256=digest([]))),
                            dict(name="abstain", status="ABSTAINED", purpose=PRIVATE)])
    return row


def _rounds(store, task, state, *, abstain=False):
    for i in range(1, 5):
        row = _row(task, i)
        if i == 3:
            ctx = learned.evidence(store.memory, task, state, i)
            assert PRIVATE not in dump(ctx) and "research_trace" not in dump(ctx)
            row.update(learned_context_sha256=digest(ctx),
                       learned_output=dict(method=None) if abstain else cycle_policy.induce(ctx))
        store.save(state, row, "complete")
    return store.history()


def test_versions_and_archival_order(archive):
    store, task, state = archive
    rows = _rounds(store, task, state)
    traces = research_trace.report(store.root.parent, CELL, rows)
    assert "research_trace" not in rows[0] and len(traces) == 4
    assert [x["hypothesis_version"] for x in traces] == [1, 2, 3, 3]
    assert [x["hypothesis"]["exponent"] for x in traces[:3]] == [1., -1., .5]
    assert traces[1]["cited_experiments"] == [rows[1]["experiment_id"]]
    for i, tr in enumerate(traces, 1):
        episode = store.memory.episode(tr["experiment_id"])
        assert episode["HYPOTHESIS"]["research_trace"] == rows[i]["research_trace"] == tr
        assert "research_trace" not in episode["OBSERVED_FACT"]
        assert "research_trace" not in store.db.execute("SELECT projection FROM mem.episodes WHERE iteration=?",
                                                        (i,)).fetchone()[0]
        assert tr["parent_experiment_id"] == rows[0]["experiment_id"]
        assert tr["previous_sha256"] == (digest(traces[i-2]) if i > 1 else None)
    assert traces[2]["skills"]["candidates"] == rows[3]["skill_event"]["versions"] != []
    assert traces[2]["next_step"] == "INDEPENDENT_VALIDATION" and traces[2]["skills"]["visible"] is None
    assert traces[3]["hypothesis"] is None and traces[3]["skills"]["visible"] == []
    assert traces[3]["observed"]["search_ndcg_delta"] is None and traces[3]["next_step"] == "ABSTAIN"
    assert PRIVATE not in dump(traces)


@pytest.mark.parametrize("score,decision,expected", [(.4, "REJECTED", "COUNTEREXAMPLE"),
    (.5, "REJECTED", "COUNTEREXAMPLE"), (.6, "REJECTED", "SUPPORTS"), (.6, "PROMOTED", "SUPPORTS"),
    (None, "FAILED", "INCONCLUSIVE")])
def test_prediction_not_gate_or_aggregate(archive, score, decision, expected):
    store, task, state = archive
    row = _row(task, 1)
    row.update(promotion_status=decision, primary_metric=.8,
               trials=[] if score is None else [dict(seed=42, metrics={"NDCG@10":score})])
    store.save(state, row, "complete")
    trace = store.get(1)["research_trace"]
    assert trace["expected_observation"] == research_trace.PREDICTION
    assert trace["interpretation"]["search_ndcg"] == expected
    assert trace["interpretation"]["mean_train_frequency"] == "SUPPORTS"
    assert "CAUSAL_MECHANISM" in trace["open_questions"]
    if score is None:
        assert trace["next_step"] == "REVIEW_FAILURE"


def test_unknown_prediction_and_visible_not_claimed(archive):
    store, task, state = archive
    row = _row(task, 1)
    row["structured_proposal"]["hypothesis"]["predicted_outcomes"] = [PRIVATE]
    store.save(state, row, "complete")
    assert store.get(1)["research_trace"]["interpretation"]["search_ndcg"] == "INCONCLUSIVE"
    followup = _row(task, 4)
    skill, abstain = followup["actions"]
    key = "EV:memory:fixture"
    sid = "learned-"+"a"*24
    advice = [dict(skill_id=sid, version=1, procedure=PRIVATE, evidence_id=key)]
    skill.update(status="OK", delivered=[key], skills=dict(result=advice, sha256=digest(advice)))
    abstain.update(visible=[key])
    result = research_trace._skills(followup)
    assert result["visible"] == [[sid, 1]] and not result["claimed"] and PRIVATE not in dump(result)
    abstain["visible"].clear()
    with pytest.raises(ValueError, match="not visible"):
        research_trace._skills(followup)


@pytest.mark.parametrize("comparison,mode", [({}, learned.MODE), ({"skill_cycle":"other"}, learned.MODE),
                                             ({"skill_cycle":"bootstrap-v1"}, "STATIC")])
def test_off_or_child(archive, monkeypatch, comparison, mode):
    store, task, state = archive
    state["study"]["comparison"] = comparison
    state["campaign"]["skill_mode"] = mode
    monkeypatch.setattr(research_trace, "persist", lambda *_: pytest.fail("unexpected trace"))
    store.save(state, _row(task, 1), "complete")
    assert "research_trace" not in dump(store.history())
    assert "research_trace" not in dump(store.memory.episode(store.get(1)["experiment_id"]))


def test_rollback_retry_and_drift(archive, monkeypatch):
    store, task, state = archive
    row = _row(task, 1)
    with monkeypatch.context() as patch:
        def crash(*args):
            raise sqlite3.OperationalError("interrupted")
        patch.setattr(store, "event", crash)
        with pytest.raises(sqlite3.OperationalError):
            store.save(state, row, "complete")
    assert len(store.history()) == store.db.execute("SELECT count(*) FROM mem.episodes").fetchone()[0] == 1
    store.save(state, row, "retry")
    store.save(state, row, "replay")
    assert len(research_trace.report(store.root.parent, CELL, store.history())) == 1
    episode = store.memory.episode(row["experiment_id"])
    assert "research_trace" not in episode["OBSERVED_FACT"]
    h = episode["HYPOTHESIS"]
    h["research_trace"]["hypothesis_version"] = 99
    with store.db:
        store.db.execute("UPDATE mem.episodes SET hypothesis=? WHERE iteration=1", (dump(h),))
    with pytest.raises(ValueError, match="archive drift"):
        research_trace.report(store.root.parent, CELL, store.history())
    row["research_trace"] = h["research_trace"]
    with store.db:
        store.db.execute("UPDATE experiments SET record=? WHERE iteration=1", (dump(row),))
    with pytest.raises(ValueError, match="trace drift"):
        store.save(state, _row(task, 2), "complete")


@pytest.mark.parametrize("decision", ["NO_CANDIDATE", "REJECTED", "INCONCLUSIVE"])
def test_development_report(archive, tmp_path, monkeypatch, decision):
    store, task, state = archive
    no_candidate = decision == "NO_CANDIDATE"
    rows = _rounds(store, task, state, abstain=no_candidate)
    result = dict(decision=decision, arms={}, reason=PRIVATE)
    if not no_candidate:
        candidate = rows[3]["skill_event"]["versions"]
        result.update(phase="PUBLISHED", study_id="fixture", skill_id=candidate[0][0], version=1,
                      evidence=[r["experiment_id"] for r in rows[1:3]], seeds=[1042, 1043], allocation=PRIVATE,
                      budgets=dict(calls=12), total_budgets=dict(calls=24), usage=dict(calls=2, seconds=2),
                      remaining=dict(calls=22))
        for name, provided in (("A", []), ("B", candidate)):
            result["arms"][name] = dict(complete=decision == "REJECTED", total_calls=1, total_charged_seconds=1,
                skills_per_iteration=[provided], exposure=[dict(claimed=[], candidate=PRIVATE)])
            folder = store.root.parent/"studies"/"fixture"/name/"child"
            folder.mkdir(parents=True)
            child = Store(folder, create=True)
            with closing(child.db):
                call = dict(operation="fixture", input_tokens=0, output_tokens=0, estimated_usd=0)
                child.save({}, dict(iteration=1, experiment_id=name, phase="COMPLETED", attempts=[],
                                   llm_calls=[call], repairs=0, gpu_seconds=1), "fixture")
    write(store.root.parent/"study_result.json", dump(dict(outcome=result, wall=0)))
    write(store.root/"campaign_summary.json", dump(dict(champion=rows[0], status="COMPLETED", termination=PRIVATE)))
    write(store.root/"budget_ledger.json", dump(dict(entries=[], device_seconds=5, wall_seconds=6)))
    winner = dict(skill_cycle=digest(result), history=digest(rows))
    seal = dict(winners={CELL["id"]:winner})
    write(tmp_path/"sealed.json", dump(seal))
    spec = dict(cells=[CELL], skill_cycle="bootstrap-v1", study_boundary=3, live=False, corpus=None,
                plan=dict(pairs=[], primary="Search"))
    # Isolate projection from the costly P7 seal; use real history, collect, costs and report.
    monkeypatch.setattr(v15_report, "sealed", lambda *_: (spec, task, seal))
    dest = tmp_path/"report"
    v15_report.report(tmp_path, dest)
    summary = read(dest/"development.json")["campaigns"][0]
    assert len(summary["research_trace"]) == 4 and summary["paired_decision"] == decision
    assert summary["next_round_visibility"] == []
    validation = summary["paired_validation"]
    if no_candidate:
        assert summary["research_trace"][2]["next_step"] == "NO_CANDIDATE" and not validation["arms"]
    else:
        assert validation["usage"]["calls"] == summary["skill_validation"]["llm_calls"] == 2
        assert validation["total_budgets"]["calls"] == validation["remaining"]["calls"] + 2
        assert validation["arms"]["B"]["provided"] == [candidate] and validation["arms"]["B"]["claimed"] == [[]]
        summary["skill_validation"]["llm_calls"] += 1
        with pytest.raises(ValueError, match="cost drift"):
            v15_report._bootstrap(store.root.parent, CELL, rows, summary, winner)
    assert PRIVATE not in dump(summary) and "confirm" not in summary["trajectory"][0]
    with store.db:
        store.db.execute("UPDATE mem.episodes SET facts='{}' WHERE iteration=2")
    with pytest.raises(ValueError, match="archive drift"):
        v15_report.report(tmp_path, tmp_path/"invalid")
    assert not (tmp_path/"invalid").exists()
