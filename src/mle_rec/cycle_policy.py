"""Frozen offline policy for the P19 sampler exercise. No training or study authority."""
from dataclasses import replace

from . import actions, paired_cycle, sampling
from .memory import retrieval
from .skills import contract as skill_contract
from .campaign import CampaignSpec
from .diagnostics import P7_VERSION
from .schemas import require
from .skills import digest


def script(task, *, paired=False):
    from acceptance.p9_campaign import reply
    from acceptance.p13_actions import act
    from .experiment.simulation import sampling_plan

    def skills():
        return act("skills", "Check scoped advice on negative exposure", dict(query="negative sampling"))

    def history():
        return act("memory", "Check earlier sampler trials", dict(query="negative frequency"))

    sequence = []
    for i in range(3):
        pair = reply("fixed")
        sampling_plan(pair, i)  # Same predeclared exponents in every campaign; never reselect.
        plan = pair.pop("plan_enhanced")
        ids = plan["hypothesis"]["evidence_ids"]
        steps = [skills()] if paired else []
        if i and not paired:
            steps.append(history())
            previous = f"{task.campaign_id}-{i:04d}"
            ids.append(retrieval.Document("experiments", previous, {}, "").evidence_id)
            plan["novelty_check"]["related_experiment_ids"] = [previous]
        ids.append("EV:last-diagnostic")
        steps.append(act("diagnose", "Inspect parent negative exposure and Search groups", dict(id="EV:champion")))
        steps.append(act("submit", "Test the preregistered frequency contrast", plan, ids))
        pair["actions"] = steps
        pair["reflect_enhanced"]["INTERPRETATION"] = "Read the paired gate outcome separately from the sampling hypothesis."
        sequence.append(pair)
    if not paired:
        sequence[-1]["reflect_enhanced"]["request_skill"] = True
        sequence[-1][skill_contract.OP] = dict(policy=paired_cycle.VERSION)
        # An explicit observation, not another trial of a failed or unchanged setting.
        sequence.append(dict(actions=[history(), skills(), act("abstain",
            "No further preregistered contrast after the sampler trials; advice alone is not new experimental evidence.")],
            reflect_enhanced={}))
    # P13 reserves a closing call even on a round that will abstain.
    require(len(sequence) == task.max_iterations and
            sum(len(r["actions"]) + 1 + int(skill_contract.OP in r) for r in sequence) <= task.llm_call_budget,
            "insufficient skill cycle budget")
    return sequence


def validation(original, initial, spec, campaign_id, advice):
    """Independent held-out assignment. Only the study's advice varies between arms."""
    require(spec["skill_cycle"] == initial["comparison"]["skill_cycle"] == paired_cycle.VERSION
            and not initial["skills"] and initial["batch"] == digest(spec)
            and spec["study_training_seeds"] == paired_cycle.SEEDS
            and set(original.random_seeds).isdisjoint(paired_cycle.SEEDS), "invalid paired seeds or assignment")
    task = replace(original, campaign_id=campaign_id, random_seeds=list(paired_cycle.SEEDS),
                   min_seed_wins=2, max_iterations=3, llm_call_budget=12, max_repairs=0)
    study = dict(initial, skills=advice, comparison=dict(initial["comparison"], distill="STATIC"))
    cfg = CampaignSpec("Test paired Search under frozen sampler interventions.", spec["plan"]["validation"]["wall"],
                       stage="BENCHMARK", skill_mode="STATIC", api_retries=0, invalid_retries=0,
                       retrieval=retrieval.policy(dict(version=retrieval.VERSION, mode="legacy")),
                       actions=dict(version=actions.VERSION, steps=3, tools=2, skills=True,
                                    diagnostics=P7_VERSION, result_bytes=8192))
    return task, study, cfg, script(task, paired=True)


def induce(ctx):
    """Use the entire P12 window, not a favorable subset. Null is the P12 abstention."""
    evidence = ctx["experiments"]
    if len(evidence) != 2 or any(x["target"] != [sampling.FILE, sampling.VARIABLE] for x in evidence.values()):
        return dict(method=None)
    facts = sorted((x["fact"] for x in evidence.values()), key=lambda x: x["iteration"])
    first, second = facts
    if (set(evidence) != {x["id"] for x in facts} or [x["iteration"] for x in facts] != [1, 2]
            or len({x["setting"] for x in evidence.values()}) != 2
            or any(first[k] != second[k] for k in ("metric", "seed", "direction", "decision"))):
        return dict(method=None)
    direction = first["direction"]
    approach = {"worse": "Prefer a milder tilt before repeating either extreme.",
                "better": "Check whether a milder tilt retains the ranking improvement.",
                "flat": "Check for offsetting head and tail changes before changing exposure again."}
    if direction not in approach or first["decision"] not in ("PROMOTED", "REJECTED"):
        return dict(method=None)
    item = dict(action="new", parents=[], tags=["negative sampling", "paired ranking"],
                name="Check sensitivity to opposite frequency tilts",
                problem="Popularity weighting can move exposure without improving ranking.",
                trigger="Contrasting frequency tilts yield the same direction of paired Search change.",
                steps=[f"Compare head and tail support before changing {sampling.VARIABLE}.",
                       approach[direction], "Check sampled frequency against the parent before interpreting ranking."],
                interpretation=f"Both paired Search outcomes were {direction} relative to their parents.",
                prediction="A milder weighting may preserve tail recall while changing exposure.",
                verification=f"Compare paired Search {first['metric']} and inspect tail recall on independent seeds.",
                limitation="First-seed results do not establish causality or replication.",
                reason=f"Both interventions were {first['decision'].lower()} under the frozen gates.",
                observations=facts, counter_evidence=[], external_ids=[])
    return skill_contract.validate(ctx, dict(method=item))


def verify_followup(rows, state):
    """A fourth-round abstention has no submission view; verify the actual tool receipt."""
    if len(rows) <= 4 or rows[4].get("submission"):
        return
    steps = rows[4]["actions"]
    require([s["name"] for s in steps] == ["memory", "skills", "abstain"] and
            steps[-1]["status"] == "ABSTAINED" and not rows[4]["trials"] and not rows[4]["git_commit"],
            "missing follow-up abstention")
    skill = steps[1]
    result = skill["skills"]["result"]
    require(skill["status"] == ("OK" if result else "EMPTY") and skill["skills"]["sha256"] == digest(result)
            and [{k:v for k,v in item.items() if k != "evidence_id"} for item in result] == state["skill_snapshot"]
            and "EV:action:" + skill["id"] in steps[-1]["cited"], "follow-up advice mismatch")
