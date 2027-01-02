"""One researcher. Validation and decisions only, without execution authority."""
from __future__ import annotations

from .. import context as research, scoring, sources
from ..mutation import FUNCTIONS, patch_template
from ..schemas import Record, TaskSpec, dump, require
from ..memory.episodes import summary
from .interface import Provider


class ResearchAgent:
    def act(self, context):
        from ..decision.stages import OP
        return self.provider.complete(OP, context)

    def learn_skill(self, context):
        from ..skills import contract as learned
        return learned.validate(context, self.provider.complete(learned.OP, context))

    def distill_skill(self, context):
        from ..skills.distillation import validate
        return validate(context, self.provider.complete("distill_skill", context))

    def __init__(self, provider: Provider):
        self.provider = provider

    def source_action(self, operation, context):
        reply = self.provider.complete(operation, context)
        if reply == {"skip": True}:
            return reply
        if operation == "source_query_enhanced":
            return sources.query(reply, context["sources"])
        require(operation == "source_read_enhanced", "unknown source operation")
        sources.selection(reply, context["untrusted_hits"])
        return reply

    def propose_structured(self, task, context):
        op = "plan_architecture" if "mutation_policy" in context else "plan_enhanced"
        return self.check_proposal(task, context, self.provider.complete(op, context))

    def check_proposal(self, task, context, proposal):
        result=research.proposal(task, context, proposal)
        if (task.mutation_mode != scoring.VERSION and "legal_changes" in context
                and result["proposal_status"]=="PROPOSED"):
            from .. import ablation
            require(ablation.permitted(result["change"], context) if context.get("training_contract", {}).get(
                "research_space") == ablation.BPR_SPACE else
                any(dump(result["change"])==dump(c) for c in context["legal_changes"]),
                    "change outside registered search space")
        return result

    def generate_patch(self, parent, record, budget, cap):
        prior = record.get("repair_history", [])
        ctx = dict(hypothesis=record["structured_proposal"], patch_template=patch_template(parent, record),
                   allowed_calls=FUNCTIONS, remaining_budget=budget)
        if hasattr(self.provider,"campaign_timeout"):
            from ..mutation import expression_contract
            ctx["expression_contract"] = expression_contract(ctx["patch_template"])
        if prior:
            ctx.update(previous_patch=prior[-1].get("patch"), verification_failure=prior[-1]["reason"])
        require(research.length(ctx) <= cap, "patch context exceeds byte budget")
        result = self.provider.complete("repair_patch" if prior else "generate_patch", ctx)
        if "expression_contract" in ctx:
            from ..mutation import render_expression
            require(isinstance(result,dict) and set(result)=={"expression","risk_assessment","expected_behavior"},
                    "invalid expression response")
            sig = ctx["patch_template"]["edits"][0]["replacement_source"].splitlines()[0]
            expression = render_expression(result.pop("expression"),ctx["expression_contract"]["inputs"])
            result["replacement_source"] = sig + "\n    return " + expression
        # Only a response containing exactly the mutable fields can inherit the frozen envelope.
        if isinstance(result, dict) and set(result) == {"replacement_source", "risk_assessment", "expected_behavior"}:
            patch = patch_template(parent, record)
            patch["edits"][0]["replacement_source"] = result["replacement_source"]
            patch.update(risk_assessment=result["risk_assessment"], expected_behavior=result["expected_behavior"])
            return patch
        return result

    def reflect_structured(self, context):
        return self.check_reflection(context, self.provider.complete("reflect_enhanced", context))

    @staticmethod
    def check_reflection(context, reply):
        from ..decision.contracts import check_reflection
        return check_reflection(context, reply)

    def propose(self, task: TaskSpec, champion: Record, memory: Record,
                structure: Record, remaining: Record, repair: str | None) -> Record:
        context = research.basic_context(task, champion, memory, structure, remaining, repair)
        require(research.length(context) <= task.context_bytes, "basic context exceeds byte budget")
        result = self.provider.complete("plan", context)
        strings = ["hypothesis", "plan", "modification_summary"]
        require(all(isinstance(result.get(k), str) and result[k].strip() for k in strings),
                "invalid research plan")
        change = result["change"]
        require(isinstance(change, dict) and set(change) == {"file", "variable", "value"},
                "invalid edit")
        return {k: result[k] for k in [*strings, "change"]}

    def reflect(self, record: Record, memory: Record) -> str:
        text = self.provider.complete("reflect", {**summary(record), **memory})["reflection"]
        require(isinstance(text, str) and text.strip(), "empty reflection")
        return text
