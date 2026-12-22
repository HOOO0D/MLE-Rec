"""Synthetic CPU measurements with a scripted provider. No remote model or dataset."""
from dataclasses import replace
from pathlib import Path
import argparse
from unittest.mock import patch

from mle_rec import learned, study, study_runner
from mle_rec.agent import MockProvider
from mle_rec.campaign import CampaignSpec
from mle_rec.harness import Harness
from mle_rec.memory import Memory
from mle_rec.schemas import TaskSpec, dump, fingerprint, require, write
from mle_rec.skills import digest
from mle_rec.storage import Store

ROOT = study_runner.ROOT
ORIGINAL = MockProvider.complete


def scripted(context):
    # Synthetic response, dependent on measured direction. Never part of the production prompt.
    rows = list(reversed(list(context["experiments"].values())))
    first = rows[0]["fact"]
    support = [x["fact"] for x in rows if all(x["fact"][k] == first[k] for k in ("direction","decision"))]
    if len(support) < 2:
        return {"method": None}
    direction = "advance" if first["direction"] == "better" else "retreat"
    if abs(first["delta"]) < .15:
        direction = "interpolation"
    return dict(method=dict(action="new", parents=[], name="Residual bracket " + direction,
        tags=["scalar dynamics", "bracketing"], problem="Step gains may reverse past the optimum.",
        trigger="Successive comparable changes in the scalar step.",
        observations=support, interpretation="A contracting residual could explain this direction.",
        steps=["Order prior STEP_SIZE settings by the signed residual.",
               "Use a smaller " + direction + " within the nearest residual bracket."],
        prediction="The paired gain should remain positive without oscillation.",
        verification="Compare mock_score with the immediate parent on fresh paired seeds.",
        limitation="Stochastic gradients may change the residual ordering.",
        counter_evidence=[x["fact"]["id"] for x in rows if x["fact"] not in support],
        external_ids=[], reason="Probe stability near the last observed bracket."))


def provider(self, op, ctx):
    if op == learned.OP:
        return scripted(ctx)
    result = ORIGINAL(self, op, ctx)
    if op == "plan_enhanced":
        old = ctx["backbone_structure"]["model.py"]["editable"]["STEP_SIZE"]
        value = {.25:.45, .45:.65, .65:.35}.get(old, .85)
        if any(x["promotion_status"] == "REJECTED" for x in ctx["recent_experiments"]):
            value = .85
        result["change"]["value"] = value
        result["hypothesis"]["proposed_intervention"] = f"Set STEP_SIZE to {value}"
    return result


def task():
    return replace(TaskSpec.load(ROOT/"configs/tasks/mock.yaml"), campaign_id="p12dev",
                   context_mode="ENHANCED_CONTEXT", distill_interval=4, llm_call_budget=12)


def generate(root, *, narrow=False):
    t = task()
    config = CampaignSpec("Probe scalar dynamics", 900, skill_mode=learned.MODE,
                          invalid_retries=0, api_retries=0)
    h = Harness.initialize(root, t, config=config)
    def replay(self, op, ctx):
        answer = provider(self, op, ctx)
        if narrow and op == "plan_enhanced":
            old = ctx["backbone_structure"]["model.py"]["editable"]["STEP_SIZE"]
            value = {.25:.35,.35:.45,.45:.15}.get(old,.55)
            if any(x["promotion_status"] == "REJECTED" for x in ctx["recent_experiments"]):
                value = .55
            answer["change"]["value"] = value
            answer["hypothesis"]["proposed_intervention"] = f"Set STEP_SIZE to {value}"
        return answer
    with patch.object(MockProvider, "complete", replay):
        h.run("baseline")
        state = h.run("run", 4)
    row = study_runner.history(h.root)[-1]
    require(row.get("skill_event") and row["skill_event"]["versions"] and state["calls"] == 9,
            "generation failed: " + str(row.get("distillation_skip", row.get("reason"))))
    require(h.run("resume") == state, "resume changed accounting")
    return h, state, row


def run(root):
    root.mkdir(parents=True, exist_ok=False)
    hashes = study_runner.sources()
    hashes["acceptance/p12_skills.py"] = fingerprint(Path(__file__))
    write(root/"sources.json", dump(hashes))
    h, state, row = generate(root)
    _, _, alternate = generate(root/"narrow", narrow=True)
    changed = alternate["learned_output"]["method"]
    require(changed["steps"] != row["learned_output"]["method"]["steps"], "constant reply")
    db = Store(h.root)
    try:
        memory = Memory(root, db.db)
        sid, version = row["skill_event"]["versions"][0]
        before = memory.skills.get(sid, version)
        require(before["validation_status"] == "CANDIDATE" and not state["skill_snapshot"],
                "unexpected exposure")
        other = replace(task(), random_seeds=[103,104], max_iterations=3)
        with patch.object(MockProvider, "complete", provider):
            report = study.validate(root, memory, sid, version, other)
        require(report["decision"] == "REJECTED", "expected no improvement in matched scripted arms")
        events = [x[0] for x in db.db.execute(
            "SELECT status FROM mem.skill_events WHERE id=? ORDER BY rowid", (sid,))]
        require(events == ["PROPOSED", "CANDIDATE", "DEPRECATED"], "unexpected lifecycle")
        follow = Harness.initialize(root, replace(task(), campaign_id="p12follow"),
                                    config=CampaignSpec("Check visibility", 300, skill_mode="STATIC"))
        visible = study_runner.checkpoint(follow.root)["skill_snapshot"]
        require(not visible, "rejected skill leaked")
        summary = dict(provider="scripted MockProvider", remote="NOT_RUN", source=digest(hashes),
            context=row["learned_context_sha256"], output=row["learned_output"], calls=state["calls"],
            candidate=[sid,version,before["content_hash"]], lifecycle=events, follow_snapshot=visible,
            alternate=dict(observations=changed["observations"],steps=changed["steps"]),
            evidence=report["evidence"], study=report["study_id"], seeds=report["seeds"],
            decision=report["decision"], arms=report["arms"])
        write(root/"summary.json", dump(summary))
        print(root, events, report["decision"], fingerprint(root/"summary.json"))
    finally:
        db.db.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("root", type=Path)
    run(parser.parse_args().root.resolve())
