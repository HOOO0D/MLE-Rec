"""Run a local enhanced campaign using a scripted plan. Never connects to a provider."""
import argparse
import json
import sys
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from mle_rec.agent import MockProvider
from mle_rec.harness import Harness
from mle_rec.schemas import TaskSpec, dump, require, write
from mle_rec.storage import Store


class DiagnosticFixture(MockProvider):
    def complete(self, operation, context):
        reply = super().complete(operation, context)
        if operation == "plan_enhanced":
            evidence = context["training_diagnostics"]
            source = next(e for e in evidence if e["availability_status"] == "AVAILABLE")
            loss = source["value"]["epochs"][-1]["training_loss"]
            sasrec = context["task_specification"]["backbone_name"] == "SASRec"
            field, value = ("DROPOUT", .2) if sasrec else ("INIT_STD", .03)
            reply["change"].update(variable=field, value=value)
            reply["hypothesis"] = dict(observation=f"Last recorded training loss {loss:.5g}.",
                evidence_ids=[source["evidence_id"]], target_component=field,
                suspected_mechanism="Weaker masking may help fitting" if sasrec else
                                    "Lower initialization variance may reduce early score noise",
                alternative_explanations=["Limited training epochs"], proposed_intervention=f"{field} -> {value}",
                predicted_outcomes=["Paired NDCG@10 increases by >=0.001 on both seeds"],
                falsification_conditions=["Either seed improves by less than 0.001"],
                assumptions=["Identical validation candidates"], uncertainty="No independent split")
            reply["experiment_plan"].update(controlled_variables=["seeds", "epochs"],
                diagnostic_targets=["loss", "NDCG@10"], success_criteria="Pass both paired seeds",
                failure_criteria="Either seed below threshold", estimated_cost="At most two seed runs")
            reply["novelty_check"].update(difference_from_prior_attempts="First candidate",
                                          justification="Single controlled intervention")
        else:
            comparison = context["experiment_comparison"][0]
            reply.update(OBSERVED_FACT=[comparison["evidence_id"]],
                         INTERPRETATION="Paired comparison: " + comparison["value"]["status"],
                         HYPOTHESIS="Training duration may matter", INCONCLUSIVE="No causal identification")
        return reply


def run(spec, root):
    source = TaskSpec.load(spec)
    task = replace(source, context_mode="ENHANCED_CONTEXT", collect_diagnostics=True,
                   campaign_id="fixture-"+source.campaign_id,
                   max_iterations=1, llm_call_budget=2, max_repairs=0)
    from mle_rec import harness
    from mle_rec.agent import ResearchAgent
    with patch.object(harness, "ResearchAgent", lambda _: ResearchAgent(DiagnosticFixture())), \
            patch.object(harness, "settings", return_value={"model": "fixture"}), \
            patch("urllib.request.build_opener", side_effect=AssertionError("no network")):
        h = Harness.initialize(root, task)
        require(h.run("baseline")["status"] == "READY", "baseline failed")
        state = h.run("run")
    export_evidence(h.root)


def export_evidence(root: Path):
    db = Store(root)
    try:
        task, state = db.load()
        baseline, candidate = db.history()
    finally:
        db.db.close()
    require(state["calls"] == 2 and candidate.get("structured_reflection"), "missing feedback")
    require(candidate["trials"] and candidate["changed_files"] == list(task.allowed_modifications),
            "invalid edit or missing trials")
    evidence = dict(mode="scripted proposal and reflection, real training",
                    backbone=task.backbone_name, baseline_id=baseline["experiment_id"],
                    profile=json.loads((root / "dataset_profile.json").read_text()),
                    diagnostic_reports=baseline["diagnostics"],
                    baseline_scores=[t["metrics"] for t in baseline["trials"]],
                    proposal=candidate["structured_proposal"], feedback=candidate["structured_reflection"],
                    decision=candidate["promotion_status"], comparison=candidate["comparisons"],
                    candidate_scores=[t["metrics"] for t in candidate["trials"]],
                    gates={g: v["status"] for g,v in candidate["verification"].items()})
    write(root / "evidence.json", dump(evidence))
    print(task.backbone_name, evidence["decision"], evidence["gates"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("config", type=Path)
    parser.add_argument("--root", required=True, type=Path)
    args = parser.parse_args()
    run(args.config, args.root)
