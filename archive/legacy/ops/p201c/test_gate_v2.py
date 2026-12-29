"""Offline full-pairing regressions. C3/C4 records are read-only fixtures, never re-adjudicated."""
from copy import deepcopy
from itertools import permutations
from pathlib import Path
from types import SimpleNamespace as Obj
from unittest.mock import Mock, patch
import math
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import gate_build
import c5_replay as replay


def setUpModule():
    global gates, V, harness, egress, scoring
    print(gate_build.build())
    from mle_rec import live_protocol as gates, verification as V, harness, egress, scoring


def trials(deltas):
    return [dict(seed=42+i, metrics={m: .5+d for m in egress.METRICS}, checkpoint_hash=str(i))
            for i, d in enumerate(deltas)]


def fixture(deltas):
    m = object.__new__(harness.ExperimentManager)
    m.task = Obj(random_seeds=[42, 43, 44], min_delta=.001, min_seed_wins=2,
                 primary_metric=egress.METRICS[0], secondary_metrics=egress.METRICS[1:],
                 metric_direction="maximize", confirmation_path="independent", minimum_job_seconds=1,
                 gpu_budget=dict(experiment_seconds=500), max_parameters=1000, peak_gpu_limit_mb=None,
                 provider="deepseek", backbone_name="BPR-MF", dataset_name="synthetic", task_type="ranking")
    m.runtime = dict(gate_protocol=gates.GATE_VERSION)
    m.comparison = None
    m.policy = harness.PromotionPolicy(m.task)
    m.state = dict(champion=0, reason=None)
    m.budget = Obj(remaining=lambda: dict(seconds=500, calls=1))
    m.workspace = Obj(generated=True, sampling=False, policy=Obj(level="L0"))
    m.run_job = Mock()
    parent = dict(protocol_hash="abc", experiment_id="base", trials=trials([0]*3),
                  confirmation=trials([0]*3), score_spec=scoring.DOT)
    r = dict(experiment_id="candidate", parent_experiment_id="base", parent_commit="p",
             protocol_hash="abc", verification=V.reports("candidate"), iteration=1, job=None,
             phase="CONFIRMATION", trials=trials(deltas), confirmation=[], attempts=[], repairs=0, gpu_seconds=0,
             training_time=1, parameters=10, peak_gpu_memory=0, execution_status="PENDING")
    for g in ("G0", "G1", "G2"):
        r["verification"][g]["status"] = V.PASS
    m.db = Obj(get=lambda i: parent, save=Mock(), history=lambda: [parent, r])
    return m, r, parent


class Gates(unittest.TestCase):
    def test_original_gate_and_probe_preserved(self):
        for name in ("verification", "probe", "policy", "scoring", "novelty"):
            rel = f"src/mle_rec/{name}.py"
            self.assertEqual((gate_build.BASE/rel).read_bytes(), (gate_build.SOURCE/rel).read_bytes())
        m, r, p = fixture([.005]*3)
        r["verification"]["G0"]["status"] = V.FAIL
        with self.assertRaisesRegex(V.GateError, "G0 approval missing"):
            m.confirm(r)
        m.run_job.assert_not_called()

    def test_full_mean_and_strict_wins_are_order_independent(self):
        for values, accepted in (((-.004,.006,.007), True), ((.01,.001,-.003), True),
                                 ((.02,0,-.001), False), ((.002,.001,-.002), False)):
            for delta in permutations(values):
                m, r, p = fixture(delta)
                gates.complete_search(m.task, r, p)
                if accepted:
                    m.confirm(r)
                    m.run_job.assert_called_once_with(r, "confirm")
                    self.assertEqual(r["verification"]["G4"]["status"], V.NV)
                    r["confirmation"] = trials([.005,.004,-.001])
                    m.confirm(r)
                    self.assertEqual(r["phase"], "PROMOTION")
                    V.require_pass(r, "G3", "G4")
                else:
                    with self.assertRaises(V.GateError) as e:
                        m.confirm(r)
                    self.assertEqual((e.exception.gate,e.exception.key,e.exception.kind),
                                     ("G4","paired_search",V.PERFORMANCE))
                    m.handle_error(r, e.exception)
                    self.assertEqual(r["phase"], "REJECTED")
                    self.assertEqual(r["confirmation"], [])
                    gates.audit_rejection(m.task, r, p, [])
                    with self.assertRaises(ValueError):
                        gates.audit_rejection(m.task, dict(r, confirmation=trials([.1]*3)), p, [])
                    m.run_job.assert_not_called()

    def test_confirm_is_independent_and_complete(self):
        for delta, kind in (([.002,.001,-.002],V.PERFORMANCE), ([.02,0,-.001],V.PERFORMANCE),
                            ([.01,.01],V.PROTOCOL)):
            m, r, p = fixture([.02]*3)
            gates.complete_search(m.task, r, p)
            r["confirmation"] = trials(delta)
            with self.assertRaises(V.GateError) as e:
                gates.full_confirmation(m.task, r, p, "PROMOTED")
            self.assertEqual(e.exception.kind, kind)
            self.assertNotEqual(r["verification"]["G4"]["status"], V.PASS)
            if kind == V.PERFORMANCE:
                m.handle_error(r, e.exception)
                gates.audit_rejection(m.task, r, p, [])
                with self.assertRaises(ValueError):
                    gates.audit_rejection(m.task, dict(r, confirmation=trials([.1]*3)), p, [])

    def test_no_first_veto_or_partial_pass(self):
        for delta in ([-.2], [-.2,-.1]):
            m, r, p = fixture(delta)
            m.confirm(r)
            self.assertEqual(r["phase"], "TRAINING")
            self.assertEqual(r["verification"]["G3"]["status"], V.NV)
            m.run_job.assert_not_called()
            with self.assertRaises(V.GateError):
                gates.complete_search(m.task, r, p)
            m.budget.remaining = lambda: dict(seconds=.1)
            with self.assertRaises(V.GateError) as e:
                m.confirm(r)
            self.assertEqual((e.exception.gate, e.exception.kind), ("G3", V.RESOURCE))

    def test_no_invalid_trial_or_mispairing(self):
        for value in (float("nan"), float("inf"), -1, True):
            m, r, p = fixture([.002]*3)
            r["trials"][1]["metrics"][egress.METRICS[1]] = value
            with self.assertRaises(V.GateError):
                gates.complete_search(m.task, r, p)
        m, r, p = fixture([.002]*3)
        p["trials"].reverse()
        with self.assertRaises(V.GateError):
            gates.complete_search(m.task, r, p)

    def test_duplicate_class_and_advisory_do_not_conflict(self):
        _, _, history = replay.records("C3")
        for same, scope in ((True,True),(False,True),(True,False)):
            m, r, p = fixture([])
            r.update(phase="VERIFICATION", change=history[2]["change"], score_spec=history[2]["score_spec"],
                     structured_proposal=history[2]["structured_proposal"])
            past = dict(r, experiment_id="prior", parent_commit="p" if same else "other",
                        protocol_hash="abc" if scope else "different")
            m.db.history = lambda: [p, past, r]
            with patch.object(V, "protocol"), patch.object(harness.actions, "enabled", return_value=False), \
                    patch.object(harness.sources, "enabled", return_value=False):
                if same and scope:
                    with self.assertRaises(V.GateError) as e:
                        m.advance(r)
                    m.handle_error(r, e.exception)
                    m.run_job.assert_not_called()
                    self.assertEqual((r["failure_type"],r["execution_status"]), ("DUPLICATE_EXPERIMENT","SKIPPED"))
                    self.assertEqual(r["failure_patterns"][0]["failure_type"], "DUPLICATE_EXPERIMENT")
                    gates.audit_rejection(m.task, r, p, [past])
                    with self.assertRaises(ValueError):
                        gates.audit_rejection(m.task, r, p, [])
                else:
                    m.advance(r)
                    m.run_job.assert_called_once_with(r,"verify")
            self.assertEqual(r["verification"]["G1"]["mechanism_review"]["status"], "INCONSISTENT")

    def test_signed_term_and_narrow_numeric_claims(self):
        _, _, rows = replay.records("C3")
        p, r = rows[0], deepcopy(rows[2])
        self.assertEqual(gates.mechanism_review(r,p)["status"], "INCONSISTENT")
        r["score_spec"]["tree"][1][2][1] = -.25
        self.assertEqual(gates.mechanism_review(r,p)["status"], "CONSISTENT")
        r["structured_proposal"]["hypothesis"]["suspected_mechanism"] = "May or may not penalize distances"
        self.assertEqual(gates.mechanism_review(r,p)["status"], V.NV)
        _, _, rows = replay.records("C4")
        r = deepcopy(rows[4])
        for claim, expected in (("Increase DIM from 32 to 64", "CONSISTENT"),
                                ("Decrease DIM", "INCONSISTENT"), ("May generalize", V.NV)):
            r["structured_proposal"]["hypothesis"]["proposed_intervention"] = claim
            self.assertEqual(gates.mechanism_review(r,rows[0])["status"], expected)

    def test_probe_errors_reach_reflection_and_next_plan(self):
        root, state, records = replay.records("C4")
        for key, expected in (("parameter_update", "NO_PARAMETER_CHANGED"),
                              ("finite", "NONFINITE_PARAMETER_AFTER_STEP"),
                              ("optimizer_step", "OPTIMIZER_STEP_FAILED"),
                              ("smoke_training", "SMOKE_TEST_FAILED"),
                              ("private_canary", "NO_TRUSTED_DETAIL")):
            rows = deepcopy(records)
            m, _, _ = fixture([])
            row = rows[3]
            row.update(phase="VERIFICATION", verification=V.reports(row["experiment_id"]),
                       proposal_sha256="present", failure_patterns=[])
            probe = dict(durations={}, peak_gpu_memory=0, diagnostics=dict(
                G1={"input_shapes":[V.PASS, ""]}, G2={key:[V.FAIL, "private_canary"]}))
            with self.assertRaises(V.GateError) as e:
                V.verify_probe(row, probe, 1)
            m.handle_error(row, e.exception)
            self.assertEqual(row["phase"], "FAILED")
            row["phase"] = "COMPLETED"
            for i, n in ((3,1),(4,0)):
                ctx = replay.saved(root, records[i], n)
                if n:
                    item = ctx["outcome"]
                    ctx["verification"][0]["value"] = row["verification"]
                else:
                    item = ctx["recent_experiments"][0]
                item.update(failure_type=row["failure_type"], promotion_status="FAILED")
                view = replay.enriched(state, rows, i, ctx, not n)
                out, raw = replay.wire(view, rows[i]["llm_calls"][n])
                self.assertNotIn(b"private_canary", raw)
                projected = out["outcome"] if n else out["recent_experiments"][0]
                self.assertEqual(projected["probe_failure"]["code"], expected)
                self.assertEqual(projected["probe_failure"]["gate"], "G2")
                self.assertEqual(projected["search_result"]["coverage"], "UNMEASURED")
                self.assertFalse(projected["probe_failure"]["performance_measured"])
                item = view["outcome"] if n else view["recent_experiments"][0]
                item["gate_feedback"]["diagnostic"]["code"] = "private_canary"
                with self.assertRaises(ValueError):
                    replay.wire(view, rows[i]["llm_calls"][n])
                item["gate_feedback"]["diagnostic"]["code"] = expected

    def test_no_model_failure_reclassified_as_probe_failure(self):
        m, r, _ = fixture([])
        r.update(phase="PROPOSAL")
        m.handle_error(r, ValueError("INVALID_RESPONSE invalid JSON"))
        self.assertEqual(r["failure_type"], "INVALID_RESPONSE")
        self.assertNotIn("diagnostic", r["verification"]["G1"])

    def test_inclusive_mean_exact_boundary(self):
        m, r, parent = fixture([.001]*3)
        m.task.min_delta = math.fsum(x["metrics"]["NDCG@10"]-.5 for x in r["trials"])/3
        gates.complete_search(m.task, r, parent)
        r["confirmation"] = trials([.001]*3)
        m.confirm(r)
        V.require_pass(r, "G3", "G4")

    def test_public_history_projection(self):
        count = 0
        for label in replay.CASES:
            root, state, rows = replay.records(label)
            for i, row in enumerate(rows[1:],1):
                row["verification"]["G1"]["mechanism_review"] = gates.mechanism_review(row,rows[0])
                row["confirmation"] = ["private_canary"]
                row["verification"]["G4"] = {"status":"private_canary"}
                for n, call in enumerate(row["llm_calls"]):
                    ctx = replay.saved(root,row,n)
                    view = replay.enriched(state,rows,i,ctx,not n)
                    projected, raw = replay.wire(view,call)
                    protocol = projected["search_protocol"]
                    self.assertEqual(protocol["required_seeds"], [42,43,44])
                    self.assertEqual(protocol["min_strict_wins"], 2)
                    for word in (b"private_canary", b'"G4"', b"first_seed", b"replication_", b"confirm"):
                        self.assertNotIn(word, raw)
                    if n and label=="C3" and i==2:
                        outcome = projected["outcome"]
                        self.assertEqual(outcome["mechanism_review"]["status"], "INCONSISTENT")
                        self.assertFalse(outcome["mechanism_review"]["binding"])
                        self.assertIsNone(outcome["search_result"]["full_mean_met"])
                    count += 1
        self.assertEqual(count, 19)


if __name__ == "__main__":
    unittest.main()
