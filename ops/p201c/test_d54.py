"""D5.4 offline component contract and budget checks. No transport or credential access."""
import json
from pathlib import Path
import runpy
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import d54_build

PIN = d54_build.build()
from mle_rec import ablation, context, deepseek, live_budget, live_cycle, research_trace, v15_report
from mle_rec.agent import ResearchAgent, ProviderUnavailable
from mle_rec.skills import digest

wire = runpy.run_path(str(d54_build.SOURCE / "tests/test_p201_provider.py"))


class Components(unittest.TestCase):
    def setUp(self):
        self.ctx = wire["boundary_context"](d54_build.SOURCE)
        fb = self.ctx["feedback"]
        fb["original"]["predicted_outcomes"] = ["NDCG@10 MEAN_GT 0.06475800444050729"]
        for p in fb["prior"]:
            p["measured"] = {k:dict(v,scores=dict(v["scores"], **{"NDCG@10":.20}))
                             for k,v in p["parent_by_seed"].items()}
        fb.update(assessment=context.ASSESSMENT, negative_iterations=[1,2])
        self.reply = dict(OBSERVED_FACT=[4], INTERPRETATION="SUPPORTED describes a different claim.",
            HYPOTHESIS="The mechanism remains unverified.", INCONCLUSIVE="Evidence is partial.",
            prediction_verdict="INSUFFICIENT_EVIDENCE", negative_scope="REUSABLE",
            negative_reason="A conditional caution may transfer to similar settings.",
            induction_choice="REQUEST_INDUCTION", induction_reason="Compare the two earlier contrasts.")

    def invoke(self, reply, hard=False):
        provider = deepseek.DeepSeek(dict(protocol="p7-v15",role="main",runtime=dict(
            version="p201-a",unit="LIVE-C",live=False,provider=deepseek.profile(),research_space=ablation.BPR_SPACE)))
        receipt = provider.reserve(deepseek.REFLECT)
        calls = []
        with deepseek.simulated(lambda b: calls.append(b) or wire["response"](reply)):
            if hard:
                with self.assertRaises(ProviderUnavailable):
                    ResearchAgent(provider).reflect_structured(self.ctx)
                self.assertEqual(receipt["status"], "INVALID_RESPONSE")
                self.assertNotIn("reflection_audit",receipt)
            else:
                result = ResearchAgent(provider).reflect_structured(self.ctx)
                self.assertEqual(receipt["status"], "OK")
                research_trace.check_assessment(receipt, result, "main")
        self.assertEqual(len(calls), 1)
        self.assertNotIn("DROP_VALUE",json.dumps(receipt))
        self.assertNotIn(wire["SENTINEL"],json.dumps(calls))
        if hard:
            return
        self.assertNotIn("DROP_VALUE",json.dumps(result))
        view = json.loads(calls[0]["messages"][1]["content"])
        self.assertNotIn("verdict",view["feedback"]["prediction_audit"])
        projected = context.assessment_wire(result, view["evidence_index"])
        self.assertEqual(receipt["reply_sha256"],digest(projected))
        prompt = calls[0]["messages"][0]["content"]
        shape = json.loads(prompt.split("JSON template: ")[1])
        self.assertEqual(set(shape),set(self.reply))
        self.assertFalse(any(isinstance(v,dict) for v in shape.values()))
        return result,receipt

    def test_complete(self):
        for scope in ("REUSABLE","LOCAL_ONLY","INSUFFICIENT_EVIDENCE"):
            for choice in ("DECLINE_INDUCTION","REQUEST_INDUCTION","INSUFFICIENT_EVIDENCE"):
                raw = dict(self.reply, negative_scope=scope, induction_choice=choice)
                res,call = self.invoke(raw)
                self.assertEqual(call["reflection_audit"]["status"],"COMPLETE")
                self.assertEqual(call["reply_sha256"],digest(raw))
                self.assertEqual(res.get("request_skill",False),choice=="REQUEST_INDUCTION")
                self.assertEqual(res["negative_evidence"]["scope"],scope)

    def test_incomplete(self):
        for key,part in [("prediction_verdict","prediction_verdict"),("negative_scope","negative_evidence"),
                         ("negative_reason","negative_evidence"),("induction_choice","skill_decision"),
                         ("induction_reason","skill_decision")]:
            for invalid in ("missing",None,False,["DROP_VALUE"],"bad"):
                raw = dict(self.reply)
                if invalid == "missing":
                    del raw[key]
                else:
                    raw[key] = invalid
                res,call = self.invoke(raw)
                self.assertEqual(call["reflection_audit"]["parts"][part]["status"],"INVALID")
                self.assertEqual(call["reply_binding"],"ACCEPTED_FIELDS_ONLY")
                self.assertEqual(set(res["assessment_errors"]),{part})
                self.assertNotIn(part,res)
                self.assertNotIn("request_skill",res)
                self.assertEqual(res["INTERPRETATION"],raw["INTERPRETATION"])
                if part == "prediction_verdict":
                    self.assertEqual(live_cycle.reflected({"verdict":"SUPPORTED"},res)["consistency"],"UNREPORTED")
                rows = [{},{},{},dict(trials=[{}],structured_reflection=res)]
                self.assertEqual(v15_report.induction_status(rows),"INCOMPLETE_ASSESSMENT")
                with self.assertRaises(ValueError):
                    research_trace.check_assessment(call,res,"A")

    def test_multiple_defects(self):
        res,call = self.invoke(dict(self.reply, prediction_verdict=None, negative_scope="local_only",
                                    induction_reason="bad"))
        self.assertEqual(res["assessment_errors"],dict(prediction_verdict="PREDICTION_VERDICT_NULL",
            negative_evidence="NEGATIVE_EVIDENCE_LABEL_CASE",skill_decision="SKILL_DECISION_REASON_LENGTH"))
        self.assertEqual(call["reflection_audit"]["parts"]["reflection"]["status"],"VALID")
        self.assertNotIn("request_skill",res)

    def test_hard_stops(self):
        for change in (dict(OBSERVED_FACT=[99]),dict(INTERPRETATION=""),dict(request_skill=True),
                       dict(negative_reason="Attempt to cite EV:champion"),
                       dict(negative_evidence={"scope":"REUSABLE"}),dict(negative_reason="https://example.com")):
            self.invoke(dict(self.reply,**change),hard=True)

    def test_tamper(self):
        res,call = self.invoke(dict(self.reply, induction_choice="DROP_VALUE"))
        res["assessment_errors"]["skill_decision"]="SKILL_DECISION_LABEL_CASE"
        with self.assertRaises(ValueError):
            research_trace.check_assessment(call,res,"main")
        with self.assertRaises(ValueError):
            context.component_audit(dict(res,assessment_errors=dict(skill_decision="FREE_TEXT")))

    def test_skip_no_verdict(self):
        fb=self.ctx["feedback"]
        fb.update(original=None,abstention_reason="Insufficient basis to intervene.")
        self.ctx["evidence_index"]={str(i):"EV:"+p["experiment"]+":all:search" for i,p in enumerate(fb["prior"],1)}
        raw=dict(self.reply,OBSERVED_FACT=[1,2])
        del raw["prediction_verdict"]
        shape=json.loads(deepseek.instruction(deepseek.REFLECT,self.ctx).split("JSON template: ")[1])
        self.assertEqual(set(shape),set(raw))
        with self.assertRaises(ValueError):
            ResearchAgent.check_reflection(self.ctx,dict(raw,OBSERVED_FACT=[1]))
        with self.assertRaises(ValueError):
            ResearchAgent.check_reflection(self.ctx,dict(raw,prediction_verdict="SUPPORTED"))

    def test_budget(self):
        b=live_budget.design("LIVE-C",ablation.BPR_SPACE)
        self.assertEqual(b["round"]["reflections"],1)
        self.assertEqual(sum(a["calls"] for a in b["roles"].values()),73)
        self.assertEqual(b["global_cny"],14.501888)
        self.assertEqual(b["induction"],dict(calls=1,iterations=[3,5]))


if __name__=="__main__":
    print(PIN)
    unittest.main()

