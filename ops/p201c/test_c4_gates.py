"""Characterize the existing thresholds using fictional metrics only, without a Campaign."""
from copy import deepcopy
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest

source = Path(__file__).resolve().parents[2]/"runs/c4-048e5e66/source"
sys.path[:0] = [str(source/"src"), str(source), str(Path(sys.executable).parent/"Lib/site-packages")]
from mle_rec import verification as gates
from mle_rec.policy import PromotionPolicy

TASK = SimpleNamespace(random_seeds=[42,43,44], min_delta=.001, min_seed_wins=2, primary_metric="NDCG@10",
                       secondary_metrics=[], metric_direction="maximize", confirmation_path="synthetic",
                       gpu_budget={"experiment_seconds":600}, peak_gpu_limit_mb=None, max_parameters=None)


def check_case(search, confirm=(.002, .002, .002)):
    def samples(deltas):
        return [dict(seed=s, metrics={TASK.primary_metric: .1 + d}, checkpoint_hash="synthetic")
                for s,d in zip(TASK.random_seeds, deltas, strict=True)]

    parent = dict(protocol_hash="synthetic", experiment_id="fixture-parent",
                  trials=samples([0]*3), confirmation=samples([0]*3))
    row = dict(protocol_hash="synthetic", parent_experiment_id=parent["experiment_id"],
               execution_status="SUCCESS", trials=samples(search), confirmation=samples(confirm),
               training_time=0, parameters=100, peak_gpu_memory=0, gpu_seconds=0,
               verification=gates.reports("synthetic"))
    # Separately compute the full Search policy on the complete artificial data.
    decision, _ = PromotionPolicy(TASK).decide(deepcopy(row),parent)
    try:
        gates.preliminary(TASK,row,parent)
        gates.confirmation(TASK,row,parent,decision)
    except gates.GateError as err:
        return decision, (err.gate, err.key)
    return decision, ("PASS", None)


class OrderEffects(unittest.TestCase):
    def test_first_seed(self):
        self.assertEqual(check_case([.0006,.0015,.0017]),("PROMOTED",("G3","minimum_improvement")))
        self.assertEqual(check_case([.0015,.0006,.0017]),("PROMOTED",("PASS",None)))

    def test_replication(self):
        self.assertEqual(check_case([.002,.0006,.0011]),("PROMOTED",("G4","paired_seeds")))
        self.assertEqual(check_case([.0011,.0006,.002]),("PROMOTED",("PASS",None)))

    def test_independent_confirm(self):
        self.assertEqual(check_case([.002]*3,[-.001]*3),("PROMOTED",("G4","confirmation_split")))


if __name__ == "__main__":
    unittest.main()
