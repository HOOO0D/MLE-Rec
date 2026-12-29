"""Focused D5.3.1b checks against an independently verified tree and synthetic wire fixtures."""
from copy import deepcopy
import json
from pathlib import Path
import runpy
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import d531b_build
import d53_replay

PIN = d531b_build.build()
from mle_rec import ablation, deepseek, egress, learned, live_budget, live_cycle
from mle_rec.agent import ResearchAgent, ProviderUnavailable

wire = runpy.run_path(str(d531b_build.SOURCE / "tests/test_p201_provider.py"))


def grade(rule, scores=(.25, .125, .375)):
    def points(values):
        return {str(i): {"scores": {"NDCG@10": v}} for i, v in enumerate(values, 42)}
    record = dict(decision="REJECTED", measured=points(scores), parent_by_seed=points([.125] * 3))
    return live_cycle.prediction_audit(record, dict(predicted_outcomes=[rule] if rule else []))


class Forecast(unittest.TestCase):
    def test_pinned_history(self):
        result = d53_replay.replay()
        self.assertEqual([x["iteration"] for x in result["forecasts"] if x["replay_verdict"] == "SUPPORTED"], [4])
        self.assertTrue(all(x["consistency"] == "UNREPORTED" for x in result["forecasts"]))
        self.assertEqual([x["negative_iterations"] for x in result["windows"]], [[1,2],[1,2,3]])
        self.assertEqual([x["compatible_groups"] for x in result["windows"]], [[[1,2]], [[1,2]]])

    def test_distinct_decimals_with_identical_binary_float(self):
        lower = "0.2499999999999999999999999999999999999"
        self.assertEqual(float(lower), .25)
        self.assertEqual(grade("NDCG@10 MEAN_GT " + lower)["verdict"], "SUPPORTED")
        self.assertEqual(grade("NDCG@10 MEAN_GT 0.250000000000000000")["verdict"], "CONTRADICTED")
        self.assertEqual(grade("NDCG@10 MEAN_GT " + lower)["threshold"], lower)

    def test_inclusive_bounds(self):
        for kind, suffix in [("SEEDS_GE", " 2"), ("MEAN_DELTA_GE", "")]:
            rule = "NDCG@10 " + kind + " "
            self.assertEqual(grade(rule + "0.12500000000000000" + suffix)["verdict"], "SUPPORTED")
            self.assertEqual(grade(rule + "0.12500000000000001" + suffix)["verdict"], "CONTRADICTED")
        self.assertEqual(grade("NDCG@10 SEEDS_GE -0.125 3", (0,0,0))["qualifying_seeds"], ["42","43","44"])

    def test_invalid_and_missing_are_distinct(self):
        self.assertEqual(grade(None)["reason"], "MISSING_RULE")
        self.assertEqual(grade("NDCG@10 MEAN_GT 0.1", (.3,))["reason"], "INCOMPLETE_PAIRS")
        self.assertEqual(grade("NDCG@10 MEAN_GT 0.1 2")["reason"], "INVALID_RULE")
        for value in ["NaN", "Infinity", "-Infinity", "1.000000000000000001", "-0.1", "3", "0.5 junk", "1e-1"]:
            self.assertEqual(grade("NDCG@10 MEAN_GT " + value)["verdict"], "INSUFFICIENT_EVIDENCE")

    def test_prose_does_not_grade(self):
        audit = grade("NDCG@10 MEAN_GT 0.25")
        for text in ("SUPPORTED: the forecast failed.", "CONTRADICTED", ""):
            self.assertEqual(live_cycle.reflected(audit, dict(INTERPRETATION=text))["consistency"], "UNREPORTED")
            judged = live_cycle.reflected(audit, dict(prediction_verdict="SUPPORTED", INTERPRETATION=text))
            self.assertEqual(judged["consistency"], "MISMATCH")
            self.assertEqual(judged["verdict"], "CONTRADICTED")

    def test_unmodified_budget(self):
        legacy = live_budget.design("LIVE-C")
        expanded = live_budget.design("LIVE-C", ablation.BPR_SPACE)
        self.assertEqual(expanded["roles"], legacy["roles"])
        self.assertEqual(expanded["global_cny"], 14.501888)
        self.assertEqual(expanded["induction"], dict(calls=1,iterations=list(learned.WINDOWS)))


class Reflection(unittest.TestCase):
    def setUp(self):
        ctx = self.ctx = wire["boundary_context"](d531b_build.SOURCE)
        fb = ctx["feedback"]
        fb["original"]["predicted_outcomes"] = ["NDCG@10 MEAN_GT 0.06475800444050729"]
        for p in fb["prior"]:
            p["measured"] = {k:dict(v,scores=dict(v["scores"], **{"NDCG@10":.20}))
                             for k,v in p["parent_by_seed"].items()}
        fb.update(assessment="structured-assessment-v1", negative_iterations=[1,2])
        self.reply = dict(OBSERVED_FACT=[4], INTERPRETATION="SUPPORTED describes a different claim.",
            HYPOTHESIS="The mechanism remains unverified.", INCONCLUSIVE="Evidence is partial.",
            prediction_verdict="INSUFFICIENT_EVIDENCE",
            negative_evidence=dict(scope="REUSABLE",reason="A conditional caution may transfer to similar settings."),
            skill_decision=dict(choice="DECLINE_INDUCTION", reason="The scope remains uncertain."))

    def call(self, reply, error=None):
        provider = deepseek.DeepSeek(dict(protocol="p7-v15",role="main",runtime=dict(
            version="p201-a",unit="LIVE-C",live=False,provider=deepseek.profile(),research_space=ablation.BPR_SPACE)))
        receipt = provider.reserve(deepseek.REFLECT)
        sent = []
        with deepseek.simulated(lambda b: sent.append(b) or wire["response"](reply)):
            if error:
                with self.assertRaises(ProviderUnavailable):
                    ResearchAgent(provider).reflect_structured(self.ctx)
                self.assertEqual(receipt["status"], "INVALID_RESPONSE")
                self.assertEqual(receipt["failure_code"], error)
            else:
                result = ResearchAgent(provider).reflect_structured(self.ctx)
                self.assertEqual(receipt["status"], "OK")
        self.assertEqual(len(sent), 1)
        self.assertNotIn("arbitrary_invalid_payload", json.dumps(receipt))
        self.assertTrue(receipt["prompt_version"].endswith("/d531b"))
        self.assertNotIn(wire["SENTINEL"], json.dumps(sent))
        if not error:
            return result, json.loads(sent[0]["messages"][1]["content"])

    def test_public_feedback_and_reply(self):
        out, view = self.call(self.reply)
        public = view["feedback"]
        self.assertEqual(public["negative_iterations"], [1,2])
        self.assertNotIn("verdict", public["prediction_audit"])
        self.assertEqual(public["prediction_audit"]["reason"], "INCOMPLETE_PAIRS")
        self.assertEqual(out["prediction_verdict"], "INSUFFICIENT_EVIDENCE")
        self.assertNotIn("request_skill", out)
        self.assertEqual(out["negative_evidence"]["scope"], "REUSABLE")

    def test_all_choices_remain_legal(self):
        for scope in ("LOCAL_ONLY", "REUSABLE", "INSUFFICIENT_EVIDENCE"):
            for choice in ("DECLINE_INDUCTION","REQUEST_INDUCTION","INSUFFICIENT_EVIDENCE"):
                reply = deepcopy(self.reply)
                reply["negative_evidence"]["scope"] = scope
                reply["skill_decision"]["choice"] = choice
                out = ResearchAgent.check_reflection(self.ctx, reply)
                self.assertEqual(out.get("request_skill", False), choice == "REQUEST_INDUCTION")

    def test_no_prefix_fallback_or_automatic_retry(self):
        for value, suffix in ((True, "TYPE"), (None, "NULL"), ("supported", "CASE"),
                              ([], "TYPE"), ("SUPPORTED.", "ENUM"), (" SUPPORTED", "ENUM"),
                              ("", "ENUM"), ("arbitrary_invalid_payload", "ENUM")):
            self.call(dict(self.reply, prediction_verdict=value), "PREDICTION_VERDICT_" + suffix)
        self.call({k:v for k,v in self.reply.items() if k!="prediction_verdict"}, "PREDICTION_VERDICT_MISSING")

    def test_wire_shape(self):
        _, view = self.call(self.reply)
        for learn, negative in [(True,True),(True,False),(False,False)]:
            case = deepcopy(view)
            case["may_learn"] = learn
            if not negative:
                case["feedback"].pop("negative_iterations")
            prompt = deepseek.instruction(deepseek.REFLECT, case)
            self.assertEqual(prompt.count("{") - int(learn) - int(negative), 1)
            shape = json.loads(prompt.split("JSON template: ")[1])
            self.assertEqual(set(shape), set(self.reply) - (set() if learn else {"skill_decision"})
                             - (set() if negative else {"negative_evidence"}))
            self.assertEqual(shape["prediction_verdict"], "<verdict>")
            for k in ("skill_decision","negative_evidence"):
                if k in shape:
                    self.assertEqual(set(shape[k]),set(self.reply[k]))
            self.assertTrue(all(type(i) is int and str(i) in case["evidence_index"] for i in shape["OBSERVED_FACT"]))

    def test_skip_template(self):
        _, view = self.call(self.reply)
        fb = view["feedback"]
        fb.update(original=None, abstention_reason="No new data.")
        fb.pop("prediction_audit")
        expected = {"EV:" + p["experiment"] + ":all:search" for p in fb["prior"]}
        view["evidence_index"] = {str(i): eid for i,eid in enumerate(sorted(expected), 2)}
        shape = json.loads(deepseek.instruction(deepseek.REFLECT, view).split("JSON template: ")[1])
        self.assertEqual(set(shape), set(self.reply) - {"prediction_verdict"})
        self.assertEqual(shape["OBSERVED_FACT"], [2,3])
        view["evidence_index"].pop("3")
        with self.assertRaises(ValueError):
            deepseek.instruction(deepseek.REFLECT, view)

    def test_verdict_without_inference(self):
        for verdict in ("SUPPORTED","CONTRADICTED","INSUFFICIENT_EVIDENCE"):
            result, _ = self.call(dict(self.reply, prediction_verdict=verdict))
            self.assertEqual(result["prediction_verdict"],verdict)

    def test_scoped_judgment_codes(self):
        for field, label in (("negative_evidence", "scope"), ("skill_decision", "choice")):
            good = self.reply[field]
            cases = dict(NULL=None, TYPE=[], EXTRA=dict(good, iterations=[3]),
                         LABEL_MISSING={"reason":good["reason"]},
                         LABEL_NULL={**good,label:None}, LABEL_TYPE={**good,label:False},
                         LABEL_CASE={**good,label:good[label].lower()},
                         LABEL_ENUM={**good,label:"arbitrary_invalid_payload"},
                         REASON_MISSING={label:good[label]}, REASON_TYPE=dict(good,reason=123),
                         REASON_NULL=dict(good,reason=None), REASON_LENGTH=dict(good,reason="tiny"),
                         REASON_REFERENCE=dict(good,reason="Do not cite EV:champion here."))
            self.call({k:v for k,v in self.reply.items() if k!=field}, field.upper()+"_MISSING")
            for suffix, value in cases.items():
                with self.subTest(field=field, error=suffix):
                    self.call({**self.reply,field:value}, field.upper()+"_"+suffix)
            for n in (8,360):
                self.call({**self.reply,field:dict(good,reason="x"*n)})
            self.call({**self.reply,field:dict(good,reason="x"*361)}, field.upper()+"_REASON_LENGTH")

    def test_incomplete_or_nonnegative_is_not_negative(self):
        prior = deepcopy(self.ctx["feedback"]["prior"])
        prior[0]["measured"].pop("43")
        prior[1]["measured"] = prior[1]["parent_by_seed"]
        self.assertEqual(live_cycle.negative_iterations(prior), [])
        for status in ("FAILED","SKIPPED","PROMOTED"):
            rows = [dict(p,decision=status) for p in self.ctx["feedback"]["prior"]]
            self.assertEqual(live_cycle.negative_iterations(rows), [])

    def test_untrusted_hints_are_recomputed(self):
        self.ctx["feedback"]["negative_iterations"] = [3,6]
        self.ctx["feedback"]["prediction_audit"] = {"verdict":"SUPPORTED"}
        view = egress.outbound(deepseek.REFLECT,self.ctx,"LIVE-C","main",False,ablation.BPR_SPACE)
        self.assertEqual(view["feedback"]["negative_iterations"], [1,2])
        self.assertNotIn("verdict",view["feedback"]["prediction_audit"])

    def test_out_of_window_and_skip_reject_extra_fields(self):
        self.ctx["feedback"].pop("negative_iterations")
        with self.assertRaises(ValueError):
            ResearchAgent.check_reflection(self.ctx, self.reply)
        self.ctx["feedback"]["original"] = None
        with self.assertRaises(ValueError):
            ResearchAgent.check_reflection(self.ctx, {k:v for k,v in self.reply.items() if k!="negative_evidence"})


if __name__ == "__main__":
    print(PIN)
    unittest.main()
