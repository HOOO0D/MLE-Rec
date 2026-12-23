"""Offline regression on frozen public contexts. Never dispatch a provider or resume a batch."""
from copy import deepcopy
from pathlib import Path
import sys
import unittest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import evidence_build as build
import c5_replay as archive

BATCH = "d58bedbfeca5fcf8dc71f9e0253bcec0cdd9bfed95dab6614a4d7043ec1d96d3"
AUDIT = "bb15042b7c1150c779f69bf7db10af663e5edf8254169bad4730de982f7466ac"


class Evidence(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        print(build.build())
        from mle_rec import live_budget, study_runner as runner
        from mle_rec.skills import digest
        from mle_rec.schemas import fingerprint
        root = build.BASE.parent / "A"
        archive.check(fingerprint(root.parent / "gate_audit.json") == AUDIT)
        archive.check(digest(runner.read(root / "batch.json")) == BATCH)
        cls.folder = root / "arms/LIVE-A_17/LIVE-A_17"
        cls.state, cls.rows = live_budget._read(cls.folder / "harness.sqlite3")
        cls.task = runner.read(cls.folder / "task.resolved.json")
        archive.check(cls.state["study"]["batch"] == BATCH and cls.state["calls"] == 9
                      and cls.state["status"] == "PAUSED" and cls.state["active"] == 5
                      and cls.rows[-1]["llm_calls"][-1]["failure_code"] == "EVIDENCE_UNKNOWN"
                      and not cls.rows[-1].get("structured_proposal"))

    def project(self, i, n=0, rows=None, state=None):
        row = self.rows[i]
        raw = archive.saved(self.folder, row, n)
        ctx = archive.enriched(state or self.state, rows or self.rows, i, raw, n == 0)
        view, _ = archive.wire(ctx, row["llm_calls"][n])
        return ctx, view

    def test_public_replays(self):
        from mle_rec import context, deepseek
        seen = maximum = 0
        for folder, state, rows in [archive.records("C3"), archive.records("C4"),
                                    (self.folder, self.state, self.rows)]:
            for i, row in enumerate(rows[1:], 1):
                for n, call in enumerate(row["llm_calls"]):
                    raw = archive.saved(folder, row, n)
                    plan = call["operation"] == deepseek.PLAN
                    ctx = archive.enriched(state, rows, i, raw, plan)
                    view, body = archive.wire(ctx, call)
                    self.assertLessEqual(context.length(ctx), 65536)
                    self.assertLessEqual(len(body), deepseek.BODY_LIMIT)
                    self.assertFalse(any(k in body.lower() for k in
                        (b'"g4"', b"confirm", b".tsv", b"api_key", b"reasoning_content",
                         b"source_dir", b"e:" + bytes([92]), BATCH.encode())))
                    self.assertEqual([x["experiment_id"] for x in view["recent_experiments"]],
                                     [x["experiment_id"] for x in raw["recent_experiments"]])
                    self.assertEqual(context.available_ids(view), context.available_ids(ctx))
                    if plan:
                        self.assertEqual(view["evidence_index"]["1"], "EV:champion")
                        self.assertEqual(set(view["evidence_index"].values()), context.available_ids(view))
                        if row.get("structured_proposal"):
                            reply = deepcopy(row["structured_proposal"])
                            resolved = deepseek._resolve_plan(view, reply)
                            deepseek._validate(deepseek.PLAN, view, resolved, ctx)
                            self.assertEqual(resolved, reply)
                    seen += 1
                    maximum = max(maximum, len(body))
        self.assertEqual(seen, 28)
        print("replayed", seen, "max_body_bytes", maximum)

    def test_paused_turn_can_cite_both_recent_trials(self):
        from mle_rec import ablation, context, deepseek, retrieval
        from mle_rec.agent import ResearchAgent
        from mle_rec.schemas import TaskSpec
        ctx, view = self.project(5)
        saved = archive.saved(self.folder, self.rows[5], 0)
        self.assertEqual(len(context.available_ids(saved)), 5)
        self.assertEqual(len(context.available_ids(view)), 7)
        options = {v:int(k) for k,v in view["evidence_index"].items()}
        recent = view["recent_experiments"]
        episodes = [r["experiment_id"] for r in recent]
        self.assertEqual(episodes, ["LIVE-A_17-0004","LIVE-A_17-0003"])
        self.assertTrue(all(x["search_result"]["coverage"] == "FULL" for x in recent))
        selected = [x["evidence_id"] for x in recent]
        # A synthetic contract exercise. No history update, hypothetical outcome or hidden HTTP response.
        fixture = deepcopy(context.PROPOSAL)
        fixture["hypothesis"].update(evidence_ids=[1, *(options[k] for k in selected)], target_component="DIM")
        fixture["experiment_plan"].update(primary_metric="NDCG@10", secondary_metrics=["Recall@10", "Hit@10"])
        fixture["novelty_check"]["related_experiment_ids"] = []
        fixture["change"] = dict(file="bpr_mf.py", variable="DIM", value=16)
        result = deepseek._resolve_plan(view, fixture)
        deepseek._validate(deepseek.PLAN, view, result, ctx)
        checked = ResearchAgent(None).check_proposal(TaskSpec(**self.task), ctx, result)
        ids = checked["structured_proposal"]["hypothesis"]["evidence_ids"]
        self.assertEqual(ids, ["EV:champion", *selected])
        audit = dict(phase="PROPOSAL", retrievals=[{}], memory_retrieval={})
        retrieval.delivery(audit, ctx, proposal=result)
        ablation.record_search_citations(audit, ctx, ids)
        trace = audit["retrievals"][0]
        self.assertEqual(trace["cited"], sorted(episodes))
        self.assertEqual(trace["search_citations"], dict(zip(selected, episodes)))
        self.assertEqual(ctx["retrieved_memory"], saved["retrieved_memory"])
        for other in (self.project(4)[1], self.project(4,1)[1],
                      self.project(5,state=dict(self.state, study=dict(self.state["study"], batch="a"*64)))[1]):
            with self.assertRaisesRegex(ValueError, "unknown proposal evidence ID"):
                deepseek._resolve_plan(other, result)

    def test_reflection_cites_outcome_without_fictitious_memory(self):
        from mle_rec import ablation, context, retrieval
        from mle_rec.agent import ResearchAgent
        ctx, _ = self.project(4, 1)
        ids = sorted(context.available_ids(ctx), key=lambda k: ("vs-" not in k,"gates" not in k,k))
        ctx["evidence_index"] = {str(i):k for i,k in enumerate(ids[:10],1)}
        view, _ = archive.wire(ctx, self.rows[4]["llm_calls"][1])
        target = view["outcome"]["evidence_id"]
        reply = dict(OBSERVED_FACT=[ids.index(target)+1], INTERPRETATION="Mixed results",
                     HYPOTHESIS="Factor scale", INCONCLUSIVE="No causal conclusion")
        actual = ResearchAgent.check_reflection(view, deepcopy(reply))
        self.assertEqual(actual, ResearchAgent.check_reflection(ctx, deepcopy(reply)))
        audit = dict(phase="REFLECTION", retrievals=[{}])
        retrieval.delivery(audit, ctx, reflection=actual)
        ablation.record_search_citations(audit,ctx,actual["OBSERVED_FACT"])
        self.assertEqual(audit["retrievals"][0]["cited"], [])
        self.assertEqual(audit["retrievals"][0]["search_citations"], {target:"LIVE-A_17-0004"})

    def test_scope_boundaries(self):
        for bad in (dict(hidden=True),dict(sealed=True),dict(phase="TRAINING"),dict(protocol_hash="other")):
            rows = deepcopy(self.rows)
            rows[4].update(bad)
            with self.assertRaises(ValueError):
                self.project(5,rows=rows)
        from mle_rec import context
        rows = deepcopy(self.rows)
        rows[4]["parent_commit"] = "other"
        # Rebuild from pre-enrichment data when simulating a different parent.
        raw = archive.saved(self.folder, self.rows[5], 0)
        for item in raw["recent_experiments"]:
            for key in ("change", "gate_feedback", "search_check"):
                item.pop(key,None)
        ctx = archive.enriched(self.state, rows, 5, raw, True)
        self.assertNotIn("LIVE-A_17-0004", context.search_citations(ctx).values())

    @classmethod
    def tearDownClass(cls):
        from mle_rec import live_budget
        from mle_rec.schemas import fingerprint
        archive.check(fingerprint(build.BASE.parent / "gate_audit.json") == AUDIT)
        archive.check(live_budget._read(cls.folder/"harness.sqlite3") == (cls.state, cls.rows))


if __name__ == "__main__":
    unittest.main()
