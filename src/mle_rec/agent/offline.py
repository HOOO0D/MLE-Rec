"""Deterministic replies for offline campaigns."""
from __future__ import annotations

import json

from .. import context as research, sources
from ..schemas import Record, dump, require


class OfflineReplies:
    """Frozen structured responses, indexed by Harness iteration, with no transport."""
    def __init__(self, state):
        self.state = state

    def complete(self, operation, context):
        index = self.state["active"]
        require(index and index <= len(self.state["replies"]), "missing offline reply")
        arm = (self.state.get("study") or {}).get("comparison", {})
        if "decision" in arm:
            from ..p20_decision import complete
            return complete(arm["decision"], index, self.state["replies"][index-1], operation, context)
        cycle = arm.get("skill_cycle")
        if cycle == "bootstrap-v1" and operation == "learn_skill_enhanced":
            from ..cycle_policy import induce
            require(index == 3 and self.state["replies"][index-1][operation] == dict(policy=cycle),
                    "unexpected induction script")
            return induce(context)
        if cycle == "bootstrap-v1" and operation == "reflect_enhanced":
            reply = dict(self.state["replies"][index-1][operation])
            if not context.get("may_learn"):
                reply.pop("request_skill", None)
            reply["OBSERVED_FACT"] = [*reply["OBSERVED_FACT"], *(x["evidence_id"] for x in
                context["verification"] if x["availability_status"] == "AVAILABLE")]
            return reply
        if operation == "research_action_enhanced":
            sequence = self.state["replies"][index-1]["actions"]
            require(isinstance(sequence,list) and len(sequence)>=context["step"],"missing offline action")
            reply = sequence[context["step"]-1]
            if cycle == "bootstrap-v1" and reply.get("name") == "abstain":
                last = context["last_observation"]
                require(last["name"] == "skills" and last["status"] in ("EMPTY", "OK"),
                        "missing follow-up skill query")
                history = context["retrieved_memory"].get("experiments", [])
                return dict(reply, evidence_ids=["EV:champion", last["evidence_id"],
                                                  *(x["evidence_id"] for x in history)])
            if "method_evidence" in context:
                from .. import method_evidence
                require(reply==dict(policy=method_evidence.VERSION),"unexpected evidence script")
                return method_evidence.decide(context)
            if ((self.state.get("campaign", {}).get("actions") or {}).get("diagnostics")
                    and isinstance(reply, dict) and reply.get("name") == "submit"
                    and "EV:last-diagnostic" in reply.get("evidence_ids", [])):
                from copy import deepcopy
                last = context["last_observation"]
                require(last["name"]=="diagnose" and last["status"]=="OK", "missing scripted observation")
                reply = deepcopy(reply)
                ids = [last["evidence_id"] if x=="EV:last-diagnostic" else x for x in reply["evidence_ids"]]
                reply["evidence_ids"] = reply["parameters"]["hypothesis"]["evidence_ids"] = ids
            return reply
        if operation in ("source_query_enhanced", "source_read_enhanced"):
            return self.state["replies"][index-1].get(operation, {"skip": True})
        return self.state["replies"][index-1][operation]


class MockProvider:
    def complete(self, operation: str, context: Record) -> Record:
        if operation == "research_action_enhanced":
            from ..actions import direct
            return direct(self, context)
        if operation == "learn_skill_enhanced":
            return {"method": None}
        if operation in ("source_query_enhanced", "source_read_enhanced"):
            return sources.local_action(operation, context)
        if operation == "reflect_enhanced":
            return dict(OBSERVED_FACT=["EV:champion"], INTERPRETATION="Mock trial",
                        HYPOTHESIS="Step size may matter", INCONCLUSIVE="No causal claim")
        if operation == "plan_enhanced":
            task = context.get("task_specification", context.get("task"))
            source = context.get("backbone_structure", context.get("structure"))
            file = next(iter(source))
            field, old = next(iter(source[file]["editable"].items()))
            value = (0.75 if old < .75 else .5) if field == "STEP_SIZE" else old*2
            plan = json.loads(dump(research.PROPOSAL))
            plan["hypothesis"].update(observation="Mock validation", evidence_ids=["EV:champion"],
                                      suspected_mechanism="Alter step size", target_component=field,
                                      proposed_intervention=f"Set {field} to {value}")
            plan["experiment_plan"].update(primary_metric=task["primary_metric"],
                                           secondary_metrics=task["secondary_metrics"])
            plan["novelty_check"]["related_experiment_ids"] = []
            plan["change"] = dict(file=file, variable=field, value=value)
            sources.local_citation(context, plan)
            return plan
        if operation == "reflect":
            return {"reflection": f"Mock {context['promotion_status']}, "
                                  f"validation delta {context.get('delta')}. Fixture only."}
        current = context["structure"]["model.py"]["editable"]["STEP_SIZE"]
        new = 0.75 if current < 0.75 else 0.5
        # Offline fixture for the duplicate-avoidance method. Only prior feedback
        # is visible here, never the study arm or the validation objective.
        if any(s["category"] == "EXPERIMENT_DESIGN" and "untried" in s["procedure"]
               for s in context["skills"]):
            rejected = [p["modification"] for p in context["failures"]
                        if p["kind"] == "PERFORMANCE_FAILURE"]
            if any(m and m.get("value") == new for m in rejected):
                new = current + (current - new) / 2
        return dict(hypothesis=f"A step of {new} may reduce scalar validation error.",
                    plan="Change only STEP_SIZE, compare paired validation scores.",
                    modification_summary=f"STEP_SIZE {current} -> {new}",
                    change=dict(file="model.py", variable="STEP_SIZE", value=new))
