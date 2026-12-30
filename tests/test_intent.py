"""Intent, independent measurements, attribution and scope. No transport."""
from copy import deepcopy
from pathlib import Path

import pytest

from mle_rec import ablation, context, deepseek, egress, observations, sampling
from mle_rec.decision import contracts, intent
from mle_rec.experiment.config import read_config
from mle_rec.knowledge import experience


def proposal_args():
    choices = ablation.registry()
    view = dict(action_format=egress.ACTION_FORMAT, tools={"submit": "one"}, intent_protocol=intent.VERSION,
                legal_changes=choices, change_index=egress.change_index(choices, ablation.BPR_SPACE),
                champion_summary=dict(primary_metric=.1), action_index={"1":"EV:champion"}, action_evidence={},
                training_contract=dict(research_space=ablation.BPR_SPACE, parent=dict(exponent=0.0),
                                       attempted_designs=[]))
    return view, dict(name="submit", purpose="One intervention", refs=[1],
                      parameters=dict(change_id=1, hypothesis=dict(proposed_intervention=dict(
                          variable="NEGATIVE_SAMPLING_EXPONENT", value=-1.0))))


def test_intent_typed_and_receipt_reversible():
    view, wire = proposal_args()
    result = deepseek._resolve_action(view, wire)
    assert deepseek.indexed_reply(result, view["action_index"], view["change_index"], ablation.BPR_SPACE) == wire
    assert result["parameters"]["change"]["value"] == -1.0
    wire["parameters"].pop("change_id")
    edit = dict(variable="REGULARIZATION", value=dict(kind="l2", weight=.01))
    wire["parameters"].update(design=edit, hypothesis=dict(proposed_intervention=deepcopy(edit)))
    assert deepseek._resolve_action(view, wire)["parameters"]["change"]["variable"] == "REGULARIZATION"
    wire["parameters"]["hypothesis"]["proposed_intervention"]["value"]["weight"] = .001
    with pytest.raises(ValueError, match="intervention value mismatch"):
        deepseek._resolve_action(view, wire)


@pytest.mark.security
@pytest.mark.parametrize("claim", [None, True, "Set an intervention.", {}, dict(variable="DIM", value=16),
    dict(variable="NEGATIVE_SAMPLING_EXPONENT", value=-1),
    dict(variable="NEGATIVE_SAMPLING_EXPONENT", value=-1.0, extra=True)])
def test_selector_cannot_fill_or_override_intent(claim):
    view, wire = proposal_args()
    wire["parameters"]["hypothesis"]["proposed_intervention"] = claim
    with pytest.raises(ValueError, match="intervention"):
        deepseek._resolve_action(view, wire)


def assessment(reason, indices):
    ctx = dict(may_learn=True, champion_summary=dict(primary_metric=.1), feedback=dict(
        binding=experience.SCOPED, current={}, prior=[], assessment=context.ASSESSMENT, original={},
        negative_iterations=[1, 2, 3, 4]))
    reply = dict(OBSERVED_FACT=["EV:champion"], INTERPRETATION="Public interpretation.",
                 HYPOTHESIS="Public hypothesis.", INCONCLUSIVE="Unresolved.",
                 negative_reason=reason, negative_scope="LOCAL_ONLY", negative_rounds=indices,
                 prediction_verdict="CONTRADICTED", induction_choice="REQUEST_INDUCTION",
                 induction_reason="A conditional lesson may exist.")
    return contracts.check_reflection(ctx, reply)


@pytest.mark.security
@pytest.mark.parametrize("reason,indices", [("SETTING_SPECIFIC",[5]), ("SETTING_SPECIFIC",[6]),
                 ("LIMITED_EVIDENCE",[True]), ("MECHANISM_UNTESTED",[1,1]),
                 ("An unbound experiment supports this.", [1]), ("SETTING_SPECIFIC extra",[1])])
def test_bad_attribution_blocks_skill_but_retains_prediction(reason, indices):
    result = assessment(reason,indices)
    assert result["prediction_verdict"] == "CONTRADICTED" and result["INTERPRETATION"]
    assert "negative_evidence" not in result and "request_skill" not in result
    assert "negative_evidence" in result["assessment_errors"]


def test_subset_is_the_only_source_of_bound_targets():
    traces = [dict(iteration=i, experiment_id=str(i), parent_experiment_id="0", parent_commit="a"*40,
                   observed=dict(decision="REJECTED"), hypothesis=dict(target=t, value=i),
                   prediction_audit=dict(complete=True, mean_delta=-.01, verdict="CONTRADICTED"),
                   intent_audit=dict(execution="VERIFIED", effect="NEGATIVE", measurement="b"*64))
              for i,t in [(1,"DIM"),(2,"INIT_STD")]]
    good = assessment("MECHANISM_UNTESTED", [1])
    assert good["request_skill"]
    bound = experience.bind(good["negative_evidence"], traces, "batch", scoped=True)
    assert [f["target"] for f in bound["facts"]] == ["DIM"] and bound["interpretation"] == "UNVERIFIED"
    traces[0]["intent_audit"]["execution"] = "NOT_MEASURED"
    with pytest.raises(ValueError):
        experience.bind(good["negative_evidence"], traces, "batch", scoped=True)


def measured():
    state = dict(protocol_hash="p", campaign_hash="c", profile_files={})
    parent = dict(experiment_id="r0", git_commit="a"*40, numeric_settings={"bpr_mf.py":{"DIM":32}})
    edit = dict(variable="DIM",value=16)
    change = dict(file="bpr_mf.py", **edit)
    row = dict(experiment_id="r1", protocol_hash="p", parent_commit=parent["git_commit"],
               parent_experiment_id="r0", manifest={"bpr_mf.py":"value"}, git_commit="b"*40,
               changed_files=["bpr_mf.py"], numeric_settings={"bpr_mf.py":{"DIM":16}}, change=change,
               method=sampling.DEFAULT.copy(), method_sha256=sampling.method_hash(sampling.DEFAULT),
               structured_proposal=dict(change=change, hypothesis=dict(target_component="DIM",
                                            proposed_intervention=edit)), sampling_witnesses={"42":{}},
               random_seeds=[42], trials=[dict(seed=42, metrics={"NDCG@10":.12},checkpoint_hash="weights")],
               promotion_status="REJECTED", diagnostics={"42":dict(weights="weights")})
    row["candidate_binding"] = intent.candidate(row,parent)
    diag = row["diagnostics"]["42"]
    diag.update(binding=observations.stamp(state,row,42,diag))
    return state,row,parent


@pytest.mark.security
@pytest.mark.parametrize("field", ["weights", "metrics", "seed", "candidate", "parent", "settings", "method"])
def test_measurements_cannot_be_reassigned(field):
    state,row,parent = measured()
    if field == "weights":
        row["trials"][0]["checkpoint_hash"] = "other"
    if field == "metrics":
        row["trials"][0]["metrics"]["NDCG@10"] = .19
    if field == "seed":
        row["trials"][0]["seed"] = 43
    if field == "candidate":
        row["git_commit"] = "d"*40
    if field == "parent":
        parent["git_commit"] = "c"*40
    if field == "settings":
        row["numeric_settings"]["bpr_mf.py"]["DIM"] = 64
    if field == "method":
        row["method"]["exponent"] = .5
    with pytest.raises(ValueError):
        intent.measurements(state,row,parent)


def test_positive_but_rejected_and_no_measurement():
    state,row,parent = measured()
    result = intent.assessment(state,row,parent,dict(complete=True, mean_delta=.0003, verdict="CONTRADICTED"))
    assert result["effect"] == "POSITIVE" and result["prediction"] == "CONTRADICTED"
    assert result["decision"] == "REJECTED" and result["mechanism"] == "UNVERIFIED"
    row.update(trials=[],failure_type="RESEARCH_DESIGN_ERROR")
    result = intent.assessment(state,row,parent,{})
    assert result["prediction"] == "NOT_TESTED" and result["execution"] == "DESIGN_ERROR"


def test_old_profile_and_budget_still_available():
    directory = Path(__file__).resolve().parents[1]/"configs/experiments"
    old,new = [read_config(directory/name) for name in ("skill_review.yaml","intent_review.yaml")]
    assert old["version"] == "live-c-config-v2" and new["version"] == "live-c-config-v3"
    for key in ("budget","skills","verification","safety","research_space"):
        assert new[key] == old[key]
