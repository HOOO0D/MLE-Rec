"""Offline regression checks on the independently built D5.1/D5.2 tree."""
import json
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import d52_build as build
import d51_audit

PIN = build.build()
from mle_rec import ablation, deepseek, learned, live_budget, live_cycle, v15_report


def points(*scores):
    return {str(i): dict(scores={"NDCG@10": x}, head_recall=x)
            for i,x in enumerate(scores,42)}


def classify(rule, scores=(.25,.125,.375)):
    return live_cycle.prediction_audit(
        dict(measured=points(*scores), parent_by_seed=points(.125,.125,.125), decision="REJECTED"),
        dict(predicted_outcomes=[rule]))


class Audit(unittest.TestCase):
    def test_d5_replay(self):
        saved = json.loads((build.ROOT / "docs/p201d52/d51_audit.json").read_bytes())
        self.assertEqual(d51_audit.audit(), saved)
        rows = saved["rounds"]
        self.assertEqual([r["verdict"] for r in rows], ["CONTRADICTED"]*6)
        self.assertEqual(rows[1]["head"]["down"], ["44"])
        self.assertEqual(rows[3]["qualifying"], ["44"])
        self.assertEqual(rows[3]["decision"], "PROMOTED")
        self.assertEqual(rows[4]["parent"], 4)

    def test_exact_threshold_and_direction(self):
        a = classify("NDCG@10 SEEDS_GE 0.125 2")
        self.assertEqual(a["verdict"], "SUPPORTED")
        self.assertEqual(a["qualifying_seeds"], ["42", "44"])
        self.assertEqual(a["directions"]["head_recall"]["flat"], ["43"])
        self.assertEqual(a["directions"]["tail_recall"]["missing"], ["42","43","44"])
        self.assertIsNone(a["directions"]["tail_recall"]["mean"])
        self.assertEqual(a["mechanism"], "NOT_VERIFIABLE")

    def test_mean_is_not_count(self):
        self.assertEqual(classify("NDCG@10 MEAN_DELTA_GE 0.125")["verdict"], "SUPPORTED")
        self.assertEqual(classify("NDCG@10 SEEDS_GE 0.125 3")["verdict"], "CONTRADICTED")
        self.assertEqual(classify("NDCG@10 MEAN_GT 0.25")["verdict"], "CONTRADICTED")

    def test_absent_or_malformed(self):
        for rule in ("Quantitative gain.", "NDCG@10 SEEDS_GE NaN 1", "NDCG@10 SEEDS_GE 0.1 4",
                     "NDCG@10 MEAN_GT -0.1", "NDCG@10 MEAN_GT 1.5", "NDCG@10 MEAN_GT 0.2 2"):
            self.assertEqual(classify(rule)["verdict"], "INSUFFICIENT_EVIDENCE")
        for pair in ((),(.3,),(.4,.6)):
            a = classify("NDCG@10 SEEDS_GE 0.1 2", pair)
            self.assertEqual(a["verdict"], "INSUFFICIENT_EVIDENCE")
            self.assertIsNone(a["mean_delta"])

    def test_mismatch_is_preserved(self):
        a = classify("NDCG@10 SEEDS_GE 0.125 3")
        for text, result in [("SUPPORTED. Good.", "MISMATCH"), ("CONTRADICTED", "MATCH"),
                             ("No explicit status", "UNREPORTED")]:
            b = live_cycle.reflected(a, dict(INTERPRETATION=text))
            self.assertEqual(b["consistency"], result)
            self.assertEqual(b["verdict"], "CONTRADICTED")


def facts():
    ds = {}
    for i, target in enumerate(("INIT_STD","DIM","DIM","DIM"), 1):
        fact = dict(iteration=i, direction="worse" if i<4 else "better", decision="REJECTED")
        ds[f"LIVE-C_17-{i:04d}"] = dict(target=["bpr_mf.py",target], fact=fact)
    return dict(window=5, experiments=ds)


class Opportunities(unittest.TestCase):
    def test_contradictory_history(self):
        ctx = facts()
        self.assertEqual(learned.groups(ctx), [[2,3]])
        self.assertTrue(learned.compatible(ctx))
        ctx["experiments"].pop("LIVE-C_17-0004")
        ctx["experiments"]["LIVE-C_17-0002"]["fact"]["direction"]="better"
        self.assertFalse(learned.compatible(ctx))
        ctx["experiments"]["LIVE-C_17-0002"]["fact"].update(direction="worse",decision="PROMOTED")
        self.assertFalse(learned.compatible(ctx))

    def test_r5_measured_feedback(self):
        from mle_rec import egress
        import runpy
        fixture = runpy.run_path(str(build.SOURCE/"tests/test_p201_provider.py"))
        ctx = fixture["boundary_context"](build.SOURCE)
        ctx = json.loads(json.dumps(ctx).replace("LIVE-C_17-0003","LIVE-C_17-0005"))
        feedback = ctx["feedback"]
        feedback["generation_used"] = False
        feedback["original"]["predicted_outcomes"] = ["NDCG@10 SEEDS_GE 0.001 2"]
        for i in (3,4):
            feedback["prior"].append(dict(feedback["prior"][0], experiment=f"LIVE-C_17-{i:04d}"))

        def project():
            return egress.outbound(deepseek.REFLECT,ctx,"LIVE-C","main",False,ablation.BPR_SPACE)

        view = project()
        self.assertNotIn(fixture["SENTINEL"], json.dumps(view))
        self.assertEqual(len(view["feedback"]["prior"]),4)
        self.assertEqual(view["feedback"]["prediction_audit"]["verdict"],"INSUFFICIENT_EVIDENCE")
        feedback["prior"][-1]["experiment"] = "LIVE-C_17-0005"
        with self.assertRaises(ValueError):
            project()
        feedback["generation_used"] = True
        feedback["prior"] = []
        with self.assertRaises(ValueError):
            project()
        ctx.pop("may_learn")
        self.assertNotIn("may_learn",project())

    def test_counter_evidence_required(self):
        ctx = dict(facts(), parents={})
        for eid,entry in ctx["experiments"].items():
            entry["fact"].update(id=eid,metric="NDCG@10")
            entry["external"] = None
        method = dict.fromkeys(learned.TEXT,"Uncertain paired improvement")
        method.update(verification="Check paired NDCG@10",tags=["capacity"],parents=[],action="new",
                      steps=["Inspect DIM before changing capacity","Contrast paired Search outcomes"],
                      observations=[2,3],counter_evidence=[],external_ids=[])
        resolved = deepseek._resolve_induction(ctx,dict(method=method))
        with self.assertRaises(ValueError):
            learned.validate(ctx,resolved)
        resolved["method"]["counter_evidence"] = ["LIVE-C_17-0004"]
        self.assertEqual(learned.validate(ctx,resolved),resolved)

    def test_no_fabricated_refs(self):
        view = facts()
        for ids in ([1,2],[2,4],[3,2],[2,2],[2,5],[2.0,3],[True,3],[]):
            with self.assertRaises(ValueError):
                deepseek._resolve_induction(view,dict(method=dict(observations=ids)))
        answer = deepseek._resolve_induction(view,dict(method=dict(observations=[2,3])))
        self.assertEqual([x["iteration"] for x in answer["method"]["observations"]],[2,3])

    def test_pre_registered_cutoff(self):
        rows = [dict(iteration=i, research_space=ablation.BPR_SPACE) for i in range(7)]
        rows[5]["generation_used"] = False
        self.assertEqual(learned.cutoff(rows), 5)
        self.assertEqual([r["iteration"] for r in rows if learned.due(r)], [3,5])
        rows[3]["learned_output"] = dict(method=None)
        rows[5]["generation_used"] = True
        self.assertEqual(learned.cutoff(rows), 3)
        self.assertFalse(learned.due(rows[5]))
        self.assertEqual(learned.cutoff([{}]*7),3)
        self.assertFalse(learned.due(dict(iteration=5)))
        self.assertEqual(v15_report.induction_status(rows[:5],5),"BOUNDARY_NOT_REACHED")

    def test_same_budget(self):
        legacy = live_budget.design("LIVE-C")
        plan = live_budget.design("LIVE-C",ablation.BPR_SPACE)
        self.assertEqual(plan["induction"], dict(calls=1,iterations=[3,5]))
        self.assertEqual(plan["roles"],legacy["roles"])
        self.assertEqual(plan["global_cny"], legacy["global_cny"])
        self.assertEqual(sum(role["calls"] for role in plan["roles"].values()),73)
        for role in ("A","B"):
            self.assertEqual(live_budget._induction(plan,role,3),0)
        self.assertEqual([live_budget._induction(plan,"main",i) for i in (3,4,5,6)],[1,1,1,0])

    def test_invalid_abstention(self):
        row = dict(iteration=5, campaign_id="LIVE-C_17", research_space=ablation.BPR_SPACE,
                   generation_used=False, actions=[dict(name="abstain",status="INVALID_RESPONSE")])
        self.assertFalse(learned.boundary_abstention(row))
        row["actions"][0].update(status="ABSTAINED",purpose="Insufficient evidence for another contrast.")
        with self.assertRaises(ValueError):
            learned.boundary_abstention(row)


if __name__ == "__main__":
    print(PIN)
    unittest.main()
