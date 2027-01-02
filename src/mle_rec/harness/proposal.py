"""Build the authorized proposal view and route a single research action."""
from __future__ import annotations

from pathlib import Path

from .. import actions, campaign, literature, sources
from ..memory import retrieval
from ..context import ResearchContext
from ..memory import size
from ..schemas import Record, dump, fingerprint, write


def enhanced_plan(manager, r: Record, view: Record) -> None:
    op = "plan_architecture" if manager.workspace.policy.level != "L0" else "plan_enhanced"
    r.update(campaign.invoke(manager, r, op, lambda: manager.agent.propose_structured(manager.task, view)))
    if any(a.get("strategy") == "LEARNED_V1" for a in view["active_skills"]):
        h = r["structured_proposal"].get("hypothesis", {})
        r["skill_exposure"] = dict(provided=r["skills_used"], claimed=h.get("adopted_skills", []))
    if sources.enabled(manager.state):
        r["source_link"] = literature.binding(r, manager.root)
    if retrieval.enabled(manager.state):
        retrieval.delivery(r, view, proposal=r["structured_proposal"])
        if manager.runtime:
            from ..ablation import record_search_citations
            record_search_citations(r, view, r["structured_proposal"].get("hypothesis", {}).get("evidence_ids", []))
    if r["proposal_status"] != "PROPOSED":
        for name in ("change", "novelty", "numeric_settings"):
            r.pop(name, None)
        r.update(execution_status="SKIPPED", promotion_status="SKIPPED",
                 reason=r["plan"], hypothesis="", modification_summary="",
                 reflection="No training evidence collected.")
        manager.transition(r, "MEMORY_UPDATE")
        return
    manager._candidate(r)


def propose(manager, r: Record, parent: Record | None) -> None:
    s, t = manager.state, manager.task
    manager.check_inputs(parent)
    if manager.workspace.policy.level == "L2" and r.get("hypothesis_id"):
        manager.transition(r, "CANDIDATE")
        return
    if actions.enabled(s):
        return actions.advance(manager,r,parent)
    cached = manager._cached_view(r, "plan_enhanced")
    if cached is not None:
        return manager._enhanced_plan(r, cached)
    structure = manager.adapter.structure(Path(parent["source"]))
    query = r.get("hypothesis") or parent["hypothesis"] + " " + t.task_name
    if retrieval.enabled(s) and not parent["iteration"] and not r.get("hypothesis"):
        query = t.task_name
    context = manager._recall(r, query) if retrieval.enabled(s) else manager.memory.retrieve(t, s, query)
    r["skills_used"] = [[x["skill_id"], x["version"]] for x in context["skills"]]
    r["memory_retrieval"] = dict(bytes=size(context), references=[
        x["id"] for x in context["experiments"]])
    if t.context_mode == "ENHANCED_CONTEXT":
        visible_parent = dict(parent, comparisons={}) if retrieval.enabled(s) else parent
        view = ResearchContext(t, manager.root).build(visible_parent, context, structure,
            manager.budget.remaining(), r.get("repair_reason"))
        if manager.workspace.sampling:
            attempted = [old.get("change") for old in manager.db.history()[:-1]
                         if old.get("parent_commit")==r["parent_commit"]]
            view["legal_changes"] = [c for c in view["legal_changes"] if c not in attempted]
        if "campaign" in s:
            view["research_objective"] = s["campaign"]["research_objective"]
            view["stagnation_review"] = s.get("review") if not manager.comparison or manager.comparison["memory"] else None
            if retrieval.enabled(s) and retrieval.mode(s) == "off":
                view["stagnation_review"] = None
            while size(view) > t.context_bytes:
                if view["retrieved_memory"]:
                    view["retrieved_memory"].popitem()
                elif view["recent_experiments"]:
                    view["recent_experiments"].pop()
                else:
                    raise ValueError("campaign context exceeds byte budget")
            r["memory_retrieval"]["provided"] = [a["experiment_id"] for a in view["recent_experiments"]]
        if manager.comparison:
            from ..ablation import prepare_view
            prepare_view(manager,r,view,structure)
        if sources.enabled(s):
            literature.consult(manager, r, view)
        if retrieval.enabled(s):
            retrieval.delivery(r, view)
        folder = manager.root / r["experiment_id"]
        folder.mkdir(exist_ok=True)
        path = folder / f"research_context_{r['provider_calls']}.json"
        write(path, dump(view))
        r.setdefault("research_contexts", []).append(dict(file=path.name, sha256=fingerprint(path),
                                                          bytes=size(view)))
        return manager._enhanced_plan(r, view)
    else:
        r.update(campaign.invoke(manager,r,"plan",lambda: manager.agent.propose(
            t, parent, context, structure, manager.budget.remaining(), r.get("repair_reason"))))
    manager._candidate(r)
