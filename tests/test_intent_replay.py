"""Development-only P27.3 public evidence replay. Never packaged with an experiment."""
import hashlib
import json
from pathlib import Path

import pytest

from mle_rec import ablation, deepseek, egress
from mle_rec.decision import intent, contracts
from mle_rec.knowledge import experience
from mle_rec import context


@pytest.fixture
def episodes():
    path = Path(__file__).resolve().parents[1] / "docs/p27/results-273.json"
    raw = path.read_bytes()
    assert hashlib.sha256(raw).hexdigest() == "1405983d865040642fc82942d0617b8fc0373375c1d10d1f8c604487b545852d"
    report = json.loads(raw)
    assert report["seal"] == "d946e70e8eb9a5c05119d96a9744cd819097f51e4a063411cdd0fb541190faa6"
    return report["rounds"]


@pytest.mark.regression
def test_fourth_round_wrong_action(episodes):
    fourth = episodes[4]
    change = fourth["change"]
    assert fourth["reply_verified"] and fourth["change_id"] == 1
    assert "L2 regularization with weight 0.01" in fourth["proposed_intervention"]
    assert change == ablation.registry()[0] and change["value"] == -1.0
    view = dict(action_format=egress.ACTION_FORMAT, tools={"submit": "one"}, intent_protocol=intent.VERSION,
                legal_changes=[change], change_index=egress.change_index([change], ablation.BPR_SPACE),
                champion_summary=dict(primary_metric=episodes[0]["mean"]["NDCG@10"]),
                action_index={"1":"EV:champion"}, action_evidence={},
                training_contract=dict(research_space=ablation.BPR_SPACE, parent=dict(exponent=0.0)))
    # A separate, manually labelled counterfactual. No automatic conversion of historical prose.
    expected = dict(variable="REGULARIZATION", value=dict(kind="l2", weight=.01))
    for claim, code in [(fourth["proposed_intervention"], "invalid intervention declaration"),
                        (expected, "intervention target mismatch")]:
        wire = dict(name="submit", purpose=fourth["purpose"], refs=[1], parameters=dict(
            change_id=fourth["change_id"], hypothesis=dict(proposed_intervention=claim)))
        with pytest.raises(ValueError, match=code):
            deepseek._resolve_action(view, wire)


@pytest.mark.regression
def test_sixth_round_cannot_relabel_small_gain_as_negative(episodes):
    sixth = episodes[6]
    prior = sixth["negative_evidence"]
    assert episodes[5]["change"]["variable"] == "INIT_STD"
    assert episodes[5]["decision"] == "REJECTED" and 0 < episodes[5]["delta"] < .001
    assert "initialization" in prior["reason"]
    eligible = [r["round"] for r in episodes[1:6] if r["decision"] == "REJECTED" and r["delta"] < 0]
    assert eligible == prior["iterations"] == [1,2,3,4]
    ctx = dict(may_learn=True, champion_summary=dict(primary_metric=episodes[0]["mean"]["NDCG@10"]),
               feedback=dict(binding=experience.SCOPED, current={}, prior=[], assessment=context.ASSESSMENT,
                             original={}, negative_iterations=eligible))
    for indices, reason in [(eligible, prior["reason"]), ([5],"SETTING_SPECIFIC")]:
        reply = dict(OBSERVED_FACT=["EV:champion"], INTERPRETATION=sixth["interpretation"],
                     HYPOTHESIS=sixth["mechanism"], INCONCLUSIVE=sixth["unresolved"],
                     prediction_verdict=sixth["reported"], negative_scope=prior["scope"],
                     negative_reason=reason, negative_rounds=indices,
                     induction_choice=sixth["induction"]["choice"], induction_reason=sixth["induction"]["reason"])
        result = contracts.check_reflection(ctx, reply)
        assert result["prediction_verdict"] == "CONTRADICTED" and result["skill_decision"] == sixth["induction"]
        assert "negative_evidence" not in result and "negative_evidence" in result["assessment_errors"]
        assert "request_skill" not in result


@pytest.mark.integration
@pytest.mark.parametrize("corrupt,expected", [
    ("declaration", "RESEARCH_DESIGN_DECLARATION"),
    ("variable", "RESEARCH_DESIGN_TARGET"),
    ("value", "RESEARCH_DESIGN_VALUE"),
])
def test_mock_provider_rejects_mismatch_once(tmp_path, corrupt, expected):
    from test_p201_provider import d5_sample, proposal, response
    from mle_rec import actions
    from mle_rec.agent import ResearchAgent, ProviderUnavailable
    from mle_rec.schemas import dump

    _, ctx, view = d5_sample(tmp_path)
    ctx["intent_protocol"] = intent.VERSION
    model = deepseek.DeepSeek(dict(protocol="p7-v15", role="main", runtime=dict(
        version="p201-a", unit="LIVE-C", live=False, provider=deepseek.profile(),
        research_space=ablation.BPR_SPACE, intent_protocol=intent.VERSION)))
    edit = view["change_index"]["1"]
    params = proposal(edit)
    del params["change"], params["hypothesis"]["target_component"], params["hypothesis"]["evidence_ids"]
    params["change_id"] = 1
    if corrupt == "variable":
        claim = dict(variable="REGULARIZATION", value=dict(kind="l2", weight=.01))
    elif corrupt == "value":
        claim = dict(variable=edit["variable"], value=.5)
    else:
        claim = "unstructured-claim"
    params["hypothesis"]["proposed_intervention"] = claim
    wire = dict(name="submit",purpose="Single intended intervention",parameters=params,refs=[1])
    sent = []
    receipt = model.reserve(actions.OP)
    with deepseek.simulated(lambda body: sent.append(True) or response(wire)):
        for _ in range(2):
            with pytest.raises(ProviderUnavailable):
                ResearchAgent(model).act(ctx)
    assert sent == [True]
    assert receipt["status"] == "INVALID_RESPONSE" and receipt["failure_code"] == expected
    assert "reply_sha256" not in receipt and "unstructured-claim" not in dump(receipt)
