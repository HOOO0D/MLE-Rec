"""Offline proposal checks on an already projected, finite StudyRunner view."""
from copy import deepcopy
from collections.abc import Callable

from mle_rec.agent import OpenAICompatible, Provider, ResearchAgent
from mle_rec.context import length
from mle_rec.schemas import Record, TaskSpec, require


def replay_proposal(task: TaskSpec, view: Record, policy: Provider, *,
                    rank: Callable[[list[Record]], list[int]] | None = None) -> Record:
    """Replay one trusted local policy. A ranker may select/reorder visible references only."""
    require(not isinstance(policy, OpenAICompatible), "offline policies only")
    require(task.context_mode == "ENHANCED_CONTEXT" and view.get("legal_changes")
            and "outcome" not in view and length(view) <= task.context_bytes,
            "expected a bounded finite proposal context")
    context = deepcopy(view)
    memory = context["retrieved_memory"]
    if rank is not None:
        refs = memory.get("experiments", [])
        order = rank(deepcopy(refs))
        require(isinstance(order, list) and all(type(i) is int and 0 <= i < len(refs) for i in order)
                and len(order) == len(set(order)), "invalid reference selection")
        if order:
            memory["experiments"] = [refs[i] for i in order]
        else:
            memory.pop("experiments", None)

    class LocalReplay:
        def complete(self, operation, context):
            # Validate the reply against the original menu and evidence, even for mutable policies.
            return policy.complete(operation, deepcopy(context))

    return ResearchAgent(LocalReplay()).propose_structured(task, context)
