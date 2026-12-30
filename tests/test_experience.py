"""Prior-only failure judgments, frozen windows and skill evidence boundaries."""
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace

import pytest

from mle_rec import context, learned, live_budget, research_trace
from mle_rec.experiment.config import read_config, validate
from mle_rec.knowledge import experience, lifecycle
from mle_rec.knowledge.history import past


def feedback():
    return dict(may_learn=True, feedback=dict(binding=experience.PROTOCOL, original={},
                negative_iterations=[1, 2], assessment=context.ASSESSMENT))


def answer():
    return dict(prediction_verdict="SUPPORTED", negative_rounds=[2], negative_scope="REUSABLE",
                negative_reason="Capacity changes may depend on data density.",
                induction_choice="DECLINE_INDUCTION", induction_reason="Conflicting evidence across settings.")


@pytest.mark.unit
def test_bound_rounds_preserve_wire_and_do_not_imply_validation():
    raw = answer()
    accepted = context.assessment_fields(feedback(), dict(raw))
    ref = dict(OBSERVED_FACT=["EV:a"], INTERPRETATION="a", HYPOTHESIS="b", INCONCLUSIVE="c")
    wire = context.assessment_wire(dict(ref, **accepted), {"1": "EV:a"})
    assert all(wire[k] == v for k, v in raw.items())
    assert experience.select([2], [1, 2], "L2 may depend on data density for NDCG@10.") == [2]
    traces = [dict(iteration=i, observed=dict(decision="REJECTED"), experiment_id=f"test-{i}",
                   parent_experiment_id="test-0", parent_commit="a"*40,
                   prediction_audit=dict(complete=True, mean_delta=-i/100, verdict="CONTRADICTED"))
              for i in (1, 2)]
    bound = experience.bind(accepted["negative_evidence"], traces, "batch-a")
    assert bound["knowledge"] == "TRANSFER_HYPOTHESIS" and bound["interpretation"] == "UNVERIFIED"
    assert bound["iterations"] == [2] and bound["eligible_iterations"] == [1, 2]
    assert bound["facts"][0]["delta"] == -.02
    traces[1]["prediction_audit"]["complete"] = False
    with pytest.raises(ValueError):
        experience.bind(accepted["negative_evidence"], traces, "batch-a")


@pytest.mark.security
@pytest.mark.parametrize("bad", [None, [], [True], [2.0], [1, 1], [2, 1], [0], [3], [99], ["1"], "2"])
def test_bad_or_current_round_redacted(bad):
    raw = answer()
    raw["negative_rounds"] = bad
    result = context.assessment_fields(feedback(), raw)
    assert result["assessment_errors"] == {"negative_evidence": "NEGATIVE_EVIDENCE_INVALID_ROUNDS"}
    assert result["prediction_verdict"] == "SUPPORTED" and "negative_evidence" not in result
    assert result["skill_decision"]["choice"] == "DECLINE_INDUCTION"


@pytest.mark.regression
@pytest.mark.parametrize("reason", [
    "Rejected for performance: paired mean NDCG@10 delta was -0.0000497.",
    "The INIT_STD=0.05 change failed to improve the mean.",
    "This round contradicts the forecast.", "当前结果不能替代历史证据。"])
def test_current_reason_is_not_archived_as_history(reason):
    raw = answer()
    raw.update(negative_reason=reason)
    result = context.assessment_fields(feedback(), raw)
    assert result["assessment_errors"]["negative_evidence"] == "NEGATIVE_EVIDENCE_UNBOUND_REASON"
    assert reason not in str(result)


@pytest.mark.unit
def test_legacy_scope_diagnostic_requires_unique_attribution():
    record = dict(round=3, delta=-.0000497189, negative_evidence=dict(
        iterations=[1, 2], reason="Paired change was -0.0000497."))
    rows = [dict(round=i, decision="REJECTED", delta=-.001*i) for i in (1, 2)] + [record]
    assert experience.audit_history(rows)[0]["status"] == "CURRENT_DELTA_IN_PRIOR_REASON"
    rows[1]["delta"] = record["delta"]
    assert experience.audit_history(rows)[0]["status"] == "UNVERIFIED"


@pytest.mark.security
@pytest.mark.parametrize("consumed", [None, 3, 5, 6])
def test_only_one_generation_including_null(consumed):
    rt = dict(lifecycle=lifecycle.VERSION, research_space="bpr-design-v2")
    rows = [dict(rt, iteration=i) for i in range(7)]
    for i in (5, 6):
        rows[i]["generation_used"] = bool(consumed and consumed < i)
    if consumed:
        rows[consumed]["learned_output"] = {"method": None}
    assert learned.cutoff(rows) == (consumed or 6)
    lifecycle.verify_slots(rows, rt)
    assert learned.due(rows[6]) is (consumed in (None, 6))
    rows[6]["generation_used"] = not rows[6]["generation_used"]
    with pytest.raises(ValueError):
        lifecycle.verify_slots(rows, rt)


@pytest.mark.security
def test_explicit_prior_references_in_final_induction():
    item = dict(method=dict(observations=[dict(iteration=n) for n in [2, 5]]))
    assert research_trace._reply_digest(learned.OP, item, 6)
    with pytest.raises(ValueError):
        research_trace._reply_digest(learned.OP, item, 5)


@pytest.mark.integration
def test_schedule_is_opt_in_and_shares_existing_limits():
    folder = Path(__file__).resolve().parents[1]/"configs/experiments"
    old = read_config(folder/"memory_with_skill.yaml")
    new = read_config(folder/"skill_review.yaml")
    assert old["skills"]["induction_windows"] == [3, 5]
    assert new["skills"]["induction_windows"] == [3, 5, 6]
    assert old["budget"] == new["budget"] and new["skills"]["max_generations"] == 1
    for key, value in (("induction_windows", [2, 4, 6]), ("max_generations", 2),
                       ("independent_validation", False)):
        altered = deepcopy(new)
        altered["skills"][key] = value
        with pytest.raises(ValueError):
            validate(altered)
    with pytest.raises(ValueError):
        live_budget.design("LIVE-A", policy=lifecycle.VERSION)


@pytest.mark.security
def test_history_excludes_foreign_batch_even_with_same_campaign_and_scope(tmp_path, monkeypatch):
    import sqlite3
    from mle_rec.knowledge import history
    monkeypatch.setattr(history, "scope_of", lambda task, state: "same")
    db = sqlite3.connect(":memory:")
    db.execute("ATTACH DATABASE ':memory:' AS mem")
    db.execute("CREATE TABLE mem.episodes(id,campaign,scope,iteration,created_at)")
    db.execute("INSERT INTO mem.episodes VALUES('same-0001','same','same',1,'2025-10-01T00:00:00+00:00')")
    fact = dict(memory_group="other", protocol_hash="same", phase="COMPLETED", campaign_id="same",
                iteration=1, experiment_id="same-0001")
    m = SimpleNamespace(state=dict(active=2, protocol_hash="same", study=dict(batch="mine"),
                                   retrieval_cutoff="2025-10-02T00:00:00+00:00"),
                        memory=SimpleNamespace(base=tmp_path, db=db, episode=lambda eid: {"OBSERVED_FACT":fact}),
                        task=SimpleNamespace(campaign_id="same"))
    current = dict(iteration=2, campaign_id="same", protocol_hash="same")
    assert list(past(m, current)) == []
    fact["memory_group"] = "mine"
    assert list(past(m, current)) == ["same-0001"]
    db.close()


@pytest.mark.integration
def test_fifth_round_can_be_used_only_at_the_later_window():
    from mle_rec import ablation, egress

    def evidence(i, setting):
        eid = f"LIVE-C_17-{i:04d}"
        fact = dict(id=eid, iteration=i, metric="NDCG@10", seeds=[42, 43, 44],
                    value=.1, delta=.002, direction="better", decision="PROMOTED", failure=None, wins=3)
        return eid, dict(fact=fact, target=["bpr_mf.py", "INIT_STD"], external=None, setting=setting)

    ctx = dict(window=6, parents={}, experiments=dict([evidence(2, .05), evidence(5, .03)]))
    view = egress.outbound(learned.OP, ctx, "LIVE-C", "main", False, ablation.BPR_SPACE)
    assert learned.groups(view) == [[2, 5]]
    ctx["window"] = 5
    with pytest.raises(ValueError):
        egress.outbound(learned.OP, ctx, "LIVE-C", "main", False, ablation.BPR_SPACE)


@pytest.mark.unit
def test_adoption_review_separates_exposure_and_counterevidence():
    outcome = dict(decision="VALIDATED", phase="PUBLISHED")
    checkpoint = dict(iteration=1, visible=[["skill", 1]], allocated=True, claimed=[], measured=True)
    assert lifecycle.review(outcome, [], [])["validated_without_followup"]
    assert lifecycle.review(outcome, [checkpoint], [])["status"] == "NO_MEASURED_USE"
    checkpoint.update(claimed=[["skill", 1]])
    rows = [dict(iteration=i, parent_iteration=0, promotion_status="REJECTED", random_seeds=[42,43,44],
                 trials=[dict(seed=s, metrics={"NDCG@10": .2 - .01*i}) for s in (42,43,44)])
            for i in (0, 1)]
    report = lifecycle.review(outcome, [checkpoint], rows)
    assert report["status"] == "REVIEW_COUNTEREVIDENCE"
    assert report["measured_claims"][0]["wins"] == 0 and outcome["decision"] == "VALIDATED"
    with pytest.raises(ValueError):
        lifecycle.review(dict(outcome, decision="REJECTED"), [checkpoint], rows)
