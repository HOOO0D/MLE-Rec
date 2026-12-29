"""Independent D5 checks for the frozen menu, evidence eligibility and skill targets."""
from copy import deepcopy
import runpy
import sys
import unittest
from pathlib import Path

PIN = "b5dfee0ba5da4723a3c1349fe95ed8c54eeda03ebcb63cd5680c62e4e95120c7"


class ResearchSpace(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        import d5_build
        if d5_build.build() != PIN:
            raise ValueError("D5 candidate drift")
        cls.fixture = runpy.run_path("tests/test_p201_provider.py")

    def test_inheritance_and_same_parent_filter(self):
        from mle_rec import ablation, live_cycle, sampling
        parent = dict(promotion_status="PROMOTED", research_space=ablation.BPR_SPACE,
                      numeric_settings={"bpr_mf.py": dict(DIM=64, INIT_STD=.03)},
                      method=dict(sampling.DEFAULT, exponent=.5), sampling_contrast=True, git_commit="current")
        historical = dict(promotion_status="REJECTED", parent_commit="old", change=ablation.registry()[4])
        recent = dict(historical, parent_commit="current", change=ablation.registry()[0])
        choices = live_cycle.available([historical, parent, recent])
        self.assertEqual([ablation.choice_id(c) for c in choices], [2, 4, 5, 6, 8, 9, 11, 12])
        parent["sampling_contrast"] = False
        self.assertEqual([ablation.choice_id(c) for c in live_cycle.available([parent])], [5, 6, 8, 9, 11, 12])

    def test_no_implicit_expansion(self):
        from mle_rec import ablation, deepseek, egress, live_cycle, sampling
        default = dict(promotion_status="BASELINE", method=sampling.DEFAULT, git_commit="base")
        self.assertEqual(live_cycle.available([default]), sampling.options(sampling.DEFAULT))
        with self.assertRaises(ValueError):
            egress.change_index(ablation.registry()[4:])
        for unit in ("LIVE-A", "LIVE-B"):
            with self.assertRaises(ValueError):
                deepseek.DeepSeek(dict(protocol="p7-v15", role="main", runtime=dict(
                    version="p201-a", unit=unit, live=False, provider=deepseek.profile(),
                    research_space=ablation.BPR_SPACE)))

    def test_numeric_induction_and_rejection(self):
        from mle_rec import ablation, deepseek, egress, learned
        from mle_rec.agent import ResearchAgent
        for key, settings in (("DIM", [16, 64]), ("INIT_STD", [.03, .05])):
            ctx = dict(experiments={}, parents={})
            for i, value in enumerate(settings, 1):
                eid = f"LIVE-C_17-{i:04d}"
                fact = dict(id=eid, iteration=i, metric="NDCG@10", value=.23, delta=-.01, direction="worse",
                            decision="REJECTED", failure="PERFORMANCE_FAILURE", seeds=[42, 43, 44], wins=0)
                ctx["experiments"][eid] = dict(fact=fact, target=["bpr_mf.py", key], setting=value, external=None)
            item = dict.fromkeys(learned.TEXT, "Uncertain ranking effect")
            item.update(verification="Check paired NDCG@10", tags=["diagnosis"], parents=[], action="new",
                        steps=[f"Check gradient shift before changing {key}", "Compare Search against the parent"],
                        observations=[1, 2], counter_evidence=[], external_ids=[])
            p = deepseek.DeepSeek(dict(protocol="p7-v15", role="main", runtime=dict(
                version="p201-a", unit="LIVE-C", live=False, provider=deepseek.profile(),
                research_space=ablation.BPR_SPACE)))
            receipt = p.reserve(learned.OP)
            requests = []
            with deepseek.simulated(lambda b: requests.append(b) or self.fixture["response"](dict(method=item))):
                result = ResearchAgent(p).learn_skill(ctx)
            self.assertEqual(receipt["status"], "OK")
            self.assertEqual(len(requests), 1)
            self.assertIn("Name " + key + " in steps", requests[0]["messages"][0]["content"])
            self.assertEqual(result["method"]["observations"], [x["fact"] for x in ctx["experiments"].values()])
            with self.assertRaises(ValueError):
                egress.outbound(learned.OP, ctx, "LIVE-C", "main", False)
            mixed = deepcopy(ctx)
            mixed["experiments"][eid].update(target=["sampler.json", "NEGATIVE_SAMPLING_EXPONENT"], setting=.5)
            self.assertFalse(learned.compatible(mixed))
            with self.assertRaises(ValueError):
                egress.outbound(learned.OP, mixed, "LIVE-C", "main", False, ablation.BPR_SPACE)


if __name__ == "__main__":
    unittest.main()
