"""Offline regression against the versioned projection. All adversarial values are synthetic."""
import sys
import unittest
from copy import deepcopy
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from c5_replay import PIN, build, records, saved, enriched, wire


class Feedback(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if build() != PIN:
            raise ValueError("C5 PIN")
        cls.root, cls.state, cls.rows = records("C4")

    def sample(self, i, n=1, *, rows=None, state=None):
        records = rows if rows is not None else self.rows
        ctx = saved(self.root, self.rows[i], n)
        row = records[i]
        return enriched(state or self.state, records, i, ctx, n == 0), row["llm_calls"][n]

    def test_first_seed_and_recall_direction(self):
        v, _ = wire(*self.sample(1))
        search = v["outcome"]["search_result"]
        self.assertEqual(search["reason"], "FIRST_SEED_BELOW_MINIMUM")
        self.assertGreater(search["delta_by_seed"]["42"]["Recall@10"], 0)
        self.assertLess(search["delta_by_seed"]["42"]["NDCG@10"], 0)
        self.assertEqual(v["search_protocol"]["visible_gates"], ["G0","G1","G2","G3"])

    def test_positive_is_not_a_pass_or_multiseed_evidence(self):
        v, _ = wire(*self.sample(2))
        search = v["outcome"]["search_result"]
        self.assertGreater(search["observed_mean_delta"], 0)
        self.assertEqual(search["unmet_search_checks"], ["FIRST_SEED_MIN_DELTA"])
        self.assertEqual(search["coverage"], "PARTIAL")
        self.assertIsNone(search["full_mean_met"])
        self.assertIsNone(search["full_wins_met"])
        self.assertIsNone(search["replication_met"])

    def test_duplicate_in_reflection_and_next_plan(self):
        r, _ = wire(*self.sample(3))
        p, _ = wire(*self.sample(4,0))
        for item in (r["outcome"], p["recent_experiments"][0]):
            s = item["search_result"]
            self.assertEqual(s["reason"], "DUPLICATE")
            self.assertIsNone(item["failure_type"])
            self.assertIsNone(s["observed_mean_delta"])
            self.assertEqual(s["coverage"], "UNMEASURED")
            self.assertEqual(s["delta_by_seed"], {})
        self.assertEqual(p["recent_experiments"][0]["change"],p["recent_experiments"][1]["change"])
        self.assertEqual(self.rows[3]["failure_type"],"PERFORMANCE_FAILURE")

    def test_wins_and_magnitude_independent(self):
        v, _ = wire(*self.sample(5))
        s = v["outcome"]["search_result"]
        self.assertEqual(s["observed_wins"], 2)
        self.assertTrue(s["full_wins_met"])
        self.assertFalse(s["full_mean_met"])
        self.assertFalse(s["replication_met"])
        self.assertEqual(s["unmet_search_checks"], ["MEAN_MIN_DELTA", "REPLICATION_MIN_DELTA"])
        self.assertAlmostEqual(s["replication_mean_delta"], -.00009984846556408)

    def test_no_hidden_or_private_inputs(self):
        first = self.sample(5)
        rows = deepcopy(self.rows)
        for row in rows:
            row["confirmation"] = ["hidden_canary"]
            row["verification"]["G4"] = {"status": "hidden_canary"}
            row["reason"] = "hidden_canary"
            for t in row["trials"]:
                t["metrics"]["other"] = "hidden_canary"
        ctx, c = self.sample(5, rows=rows)
        ctx["search_reference"]["private"] = "hidden_canary"
        ctx["outcome"]["search_check"]["delta"] = 999
        ctx["recent_experiments"][0]["search_check"]["scores"]["42"]["confirm"] = "hidden_canary"
        self.assertEqual(wire(*first)[1],wire(ctx,c)[1])

    def test_no_cross_arm_parent_or_forged_trial(self):
        for key,value in (("parent","LIVE-B_17-0000"),("scores",{})):
            ctx, c = self.sample(2)
            ctx["search_reference"][key] = value
            with self.assertRaises(ValueError):
                wire(ctx,c)
        for mutate in ("unknown_seed","changed_score","unbound_failure"):
            ctx, c = self.sample(2)
            record = ctx["outcome"]["search_check"]
            if mutate == "unknown_seed":
                record["scores"]["7"] = {}
            elif mutate == "changed_score":
                record["scores"]["42"]["NDCG@10"] = 1
            else:
                record["reason"] = "G1_FAIL"
            with self.assertRaises(ValueError):
                wire(ctx,c)

    def test_memory_off(self):
        state = deepcopy(self.state)
        state["study"]["comparison"]["memory"] = False
        v, _ = wire(*self.sample(4,0,state=state))
        self.assertEqual(v["recent_experiments"], [])
        self.assertEqual(v["retrieved_memory"], {})

    def test_unavailable_diagnostics_and_no_new_evidence_id(self):
        from mle_rec import context
        ctx, c = self.sample(5)
        before = saved(self.root,self.rows[5],1)
        self.assertEqual(context.available_ids(ctx),context.available_ids(before))
        v, _ = wire(ctx,c)
        self.assertEqual(v["search_protocol"]["training_diagnostics"],"NOT_COLLECTED")
        self.assertEqual(v["embedding_statistics"],[])

    def test_prior_context_untouched(self):
        from hashlib import sha256
        ctx = saved(self.root,self.rows[5],1)
        call = self.rows[5]["llm_calls"][1]
        v, raw = wire(ctx,call)
        self.assertNotIn("search_protocol", v)
        self.assertEqual(sha256(raw).hexdigest(),call["body_sha256"])


if __name__ == "__main__":
    unittest.main()
