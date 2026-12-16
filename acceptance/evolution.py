"""Short isolated SASRec studies. Each live arm permits one plan, patch and reflection."""
from __future__ import annotations

import argparse
import json
import os
from dataclasses import replace
from pathlib import Path
import sys
from urllib.parse import urlsplit
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/"src"))

from mle_rec import harness
from mle_rec.agent import MockProvider, ResearchAgent
from mle_rec.harness import Harness
from mle_rec.llm import settings, load_settings_file
from mle_rec.schemas import TaskSpec, dump, fingerprint, require, write
from mle_rec.storage import Store


class ScriptedResearch(MockProvider):
    """Local test plans. Application, gates, training, scoring and decisions are real."""
    def __init__(self, symbol, expression, faults):
        self.symbol, self.expression, self.faults = symbol, expression, faults

    def complete(self, operation, context):
        if operation == "plan_architecture":
            from mle_rec.context import PROPOSAL
            plan = json.loads(dump(PROPOSAL))
            plan["hypothesis"].update(evidence_ids=["EV:champion"], observation="Frozen SASRec score",
                target_component=self.symbol, suspected_mechanism="Change "+self.symbol+" response",
                proposed_intervention=self.expression, alternative_explanations=["seed variation"],
                predicted_outcomes=["NDCG gain"], falsification_conditions=["fails paired threshold"])
            plan["experiment_plan"].update(primary_metric="NDCG@10", secondary_metrics=["Hit@10"])
            plan["novelty_check"]["related_experiment_ids"] = []
            plan["change"] = dict(file="components.py", variable=self.symbol, value=self.expression)
            return plan
        if operation in ("generate_patch", "repair_patch"):
            result = context["patch_template"]
            edit = result["edits"][0]
            signature = edit["replacement_source"].splitlines()[0]
            expression = "(" if self.faults > 0 else self.expression
            self.faults -= 1
            edit["replacement_source"] = signature + "\n    return " + expression
            return result
        return super().complete(operation, context)


def arm(root, source, name, symbol, expression="", faults=0, live=False, level="L2"):
    task = replace(source, campaign_id=name, max_iterations=1, llm_call_budget=3 if live else 5,
                   mutation_policy=dict(level=level, components=[symbol]))
    h = Harness.initialize(root/name, task)
    require(h.run("baseline")["status"] == "READY", "baseline failed")
    before = json.loads((h.root/"champion.json").read_text(encoding="utf-8"))
    if live:
        state = h.run("run", 1)
    else:
        provider = ScriptedResearch(symbol, expression, faults)
        with patch.object(harness, "ResearchAgent", lambda _: ResearchAgent(provider)), \
             patch.object(harness, "settings", return_value=dict(model="fixture")), \
             patch("urllib.request.build_opener", side_effect=AssertionError("no network")):
            state = h.run("run", 1)
    db = Store(h.root)
    try:
        candidate = db.get(1)
    finally:
        db.db.close()
    require(all(fingerprint(Path(before["source"])/file)==sha for file,sha in before["manifest"].items())
            and all(fingerprint(Path(t["checkpoint"]))==t["checkpoint_hash"] for t in before["trials"]),
            "parent changed")
    if candidate["promotion_status"] != "PROMOTED":
        require(state["champion"] == 0, "failed candidate displaced parent")
    mode = "targeted_real_patch" if name.startswith("targeted-") else ("live" if live else "scripted")
    result = dict(mode=mode, level=level, parent_preserved=True,
                  name=name, symbol=symbol, calls=state["calls"], repairs=candidate["repairs"],
                  receipt_status=[c["status"] for c in candidate.get("llm_calls", [])],
                  gates={k:v["status"] for k,v in candidate["verification"].items()},
                  status=candidate["promotion_status"], reason=candidate.get("reason"),
                  commit=candidate["git_commit"], parent=before["git_commit"],
                  patch_hash=candidate.get("patch_hash"), isolation=candidate.get("isolation", []),
                  baseline_scores=[t["metrics"] for t in before["trials"]],
                  scores=[t["metrics"] for t in candidate["trials"]])
    write(h.root/"acceptance.json", dump(result))
    print(name, result["status"], result["gates"], result["calls"], result["repairs"], flush=True)
    return result


CASES = {
    "A": ("residual", "skip + branch * 1.0", 0),
    "B": ("ffn", "torch.nn.functional.gelu(hidden)", 0),
    "C": ("attention", "logits * 0.8", 0),
    "D": ("embedding", "item + position * 0.5", 0),
    "I": ("ffn", "torch.nn.functional.silu(hidden)", 1),
    "J": ("ffn", "torch.nn.functional.silu(hidden)", 3),
    "L1": ("ffn", "gelu", 0),
    # A separate hand-written study. Never replay or execute the rejected response.
    "FFN-rewrite": ("ffn", "torch.relu(hidden) + 0.1 * (hidden - torch.relu(hidden))", 0),
}


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("config", type=Path)
    p.add_argument("--root", required=True, type=Path)
    p.add_argument("--live", action="store_true")
    p.add_argument("--cases", nargs="+", choices=CASES, default=list(CASES))
    args = p.parse_args()
    source = TaskSpec.load(args.config)
    require(source.mutation_policy["level"]=="L2", "prepare a CPU L2 SASRec task first")
    if args.live:
        load_settings_file(Path(".env"))
        settings()
        base = os.environ["MLE_REC_ENDPOINT"].rstrip("/")
        path = urlsplit(base).path
        if path in ("", "/v1", "/api/v1"):
            os.environ["MLE_REC_ENDPOINT"] = base + ("/v1/chat/completions" if not path else "/chat/completions")
        args.root.mkdir(parents=True, exist_ok=False)
        for component in ("attention", "ffn"):
            arm(args.root, source, "live-"+component, component, live=True)
    else:
        for name in args.cases:
            result = arm(args.root, source, "case-"+name, *CASES[name], level="L1" if name=="L1" else "L2")
            if name == "J":
                require(result["repairs"] == 2 and result["status"] == "REJECTED", "repair cap failure")
            else:
                require(result["scores"] and result["gates"]["G2"] == "PASS", "no valid execution")
                require(result["repairs"] == CASES[name][2], "unexpected repairs")
                if name == "A":
                    require(result["scores"][0] == result["baseline_scores"][0], "identity changed scores")
