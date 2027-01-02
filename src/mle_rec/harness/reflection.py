"""Bind the outcome to its parent and record the authorized reflection."""
from __future__ import annotations

from .. import actions, campaign, feedback, verification as V
from ..memory import retrieval
from ..agent import OpenAICompatible, ProviderUnavailable
from ..comparison import ExperimentComparator
from ..context import ResearchContext
from ..memory import size
from ..schemas import Record, dump, fingerprint, require, write


def compare(manager, r: Record) -> None:
    previous = manager.db.get(r["parent_iteration"]) if r["parent_iteration"] is not None else None
    if previous:
        r["comparisons"] = ExperimentComparator().report(r, manager.db.history()[:-1])
    r["trajectory"] = feedback.trajectory(r, previous)
    manager.transition(r, "REFLECTION")


def enhanced_reflection(manager, r: Record, view: Record) -> None:
    r["structured_reflection"] = campaign.invoke(manager, r, "reflect_enhanced",
        lambda: manager.agent.reflect_structured(view))
    r["reflection"] = dump(r["structured_reflection"])
    if retrieval.enabled(manager.state) and not actions.enabled(manager.state):
        retrieval.delivery(r, view, reflection=r["structured_reflection"])
        if manager.runtime:
            from ..ablation import record_search_citations
            record_search_citations(r, view, r["structured_reflection"]["OBSERVED_FACT"])


def reflect(manager, r: Record) -> None:
    s, t = manager.state, manager.task
    from .. import research_trace
    from ..skills import induction as skill_induction
    review = manager._cycle() and skill_induction.boundary_abstention(r)
    if review:
        research_trace.check_calls(s, r)
        basis = skill_induction.review_basis(manager.memory, t, s, r["iteration"])
        require(r.setdefault("abstention_basis", basis) == basis, "abstention evidence drift")
        if basis in ("INCOMPATIBLE_PAIRED_EVIDENCE", "INDUCTION_CONTEXT_LIMIT"):
            r["distillation_skip"] = basis
            manager.transition(r, "MEMORY_UPDATE")
            return
    if not r["iteration"]:
        r["reflection"] = "Baseline recorded." if s["baseline"] else "Baseline failed."
    elif r.get("failure_type") in ("API_FAILURE","INVALID_RESPONSE"):
        r["reflection"] = (f"Fallback. {r['failure_type']} during {r['failed_stage']}. "
                           "No candidate validation evidence or agent reflection.")
    elif r.get("failed_stage") == "PROPOSAL" and r.get("failure_type") == V.INFRA:
        r["reflection"] = "Fallback. Provider unavailable before proposal."
    elif (cached := manager._cached_view(r, "reflect_enhanced")) is not None:
        manager._enhanced_reflection(r, cached)
    else:
        try:
            context = (actions.empty() if actions.enabled(s) else
                       manager._recall(r, r["hypothesis"]) if retrieval.enabled(s) else
                       manager.memory.retrieve(t, s, r["hypothesis"], exclude=r["experiment_id"]))
            if t.context_mode == "ENHANCED_CONTEXT":
                ref = manager.db.get(r["parent_iteration"])
                current = dict(r, comparisons={}, novelty=None) if retrieval.enabled(s) else r
                if actions.diagnostic_mode(s):
                    # Observations are opt-in tools, including after a failed gate.
                    current = dict(current, diagnostics={})
                view = ResearchContext(t, manager.root).build(ref, context, {},
                    manager.budget.remaining(), current=current)
                if manager.comparison:
                    from ..ablation import prepare_view
                    prepare_view(manager,r,view)
                if manager._may_learn(r):
                    view["may_learn"] = True
                if "campaign" in s and isinstance(manager.agent.provider, OpenAICompatible):
                    from ..context import available_ids
                    options = sorted(available_ids(view),key=lambda k:("vs-" not in k, "gates" not in k,k))
                    view["evidence_index"] = {str(i):k for i,k in enumerate(options[:10],1)}
                    while size(view)>t.context_bytes and view["retrieved_memory"]:
                        view["retrieved_memory"].popitem()
                    require(size(view)<=t.context_bytes,"reflection context exceeds byte budget")
                if retrieval.enabled(s) and not actions.enabled(s):
                    retrieval.delivery(r, view)
                folder = manager.root / r["experiment_id"]
                folder.mkdir(exist_ok=True)
                path = folder / f"reflection_context_{r['provider_calls']}.json"
                write(path, dump(view))
                if manager.runtime:
                    r["reflection_context"] = dict(file=path.name, sha256=fingerprint(path))
                manager._enhanced_reflection(r, view)
            else:
                r["reflection"] = campaign.invoke(manager,r,"reflect",lambda: manager.agent.reflect(r, context))
        except ProviderUnavailable:
            if review:
                raise
            if manager.budget.remaining()["calls"] > 0:
                raise
            r["reflection"] = "Fallback. Provider unavailable and call budget exhausted."
        except (ValueError, RuntimeError, TypeError, KeyError, AttributeError) as exc:
            if review:
                raise
            if "campaign" in s:
                r["reflection_failure"] = "API_FAILURE" if str(exc).startswith("API_FAILURE") else "INVALID_RESPONSE"
            r["reflection"] = f"Fallback. {r['promotion_status']} · {r['reason']}"
    manager.transition(r, "MEMORY_UPDATE")
