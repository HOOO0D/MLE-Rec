"""One bounded decision per PROPOSAL advance. No training or promotion capabilities."""
from copy import deepcopy
from pathlib import Path

from . import campaign, context, literature, paper_evidence, scoring, sources
from .memory import size
from .diagnostics import P7_VERSION
from .novelty import novelty
from .schemas import dump, fingerprint, require, write
from .skills import digest
from .decision import inquiry
from .decision.contracts import OP, PROMPT, validate, visible
from .decision.stages import STAGED, staged, stage, check_inquiry
from .memory import history, retrieval
from .tools import dispatch, policy
from .tools.external import external_tool
from .tools.local import diagnostic_mode, local_tool
from .tools.policy import budget, menu
from .tools.projection import project

VERSION = "actions-v1"


def enabled(state):
    return bool(state.get("campaign", {}).get("actions"))


def configure(spec, state, task):
    policy.configure(spec, state, task, version=VERSION)


def observe(m, r, parent, view, step, action):
    dispatch.observe(m, r, parent, view, step, action, local_tool=local_tool)


def empty():
    return {k: [] for k in retrieval.CHANNELS}


def direct(provider, view):
    proposal = provider.complete("plan_architecture" if "mutation_policy" in view else "plan_enhanced",view)
    return dict(name="submit", parameters=proposal, purpose="Test one change against the parent",
                evidence_ids=proposal["hypothesis"]["evidence_ids"])


def pause(manager, row):
    manager.state.update(status="PAUSED", reason="unknown external outcome, reconciliation required")
    if row.get("actions") and row["phase"] == "PROPOSAL":
        row["actions"][-1]["status"] = "UNKNOWN"
    manager.db.save(manager.state, row, "action_unknown")
    raise campaign.Pause


def advance_inquiry(m, r, view, step, action):
    """Consume one reserved action. No writes to the archive, model or skill store."""
    from . import live_cycle

    def fetch(eid):
        old = history.prior(m, r, eid)
        data = history.packet(old, m.db.get(old["parent_iteration"]))
        return history.packet_key(step, old), data

    new, checks = inquiry.advance(view, action, m.task.context_bytes, fetch=fetch, grade=live_cycle.grade)
    if checks is not None:
        r["fact_checks"] = checks
    step.update(status="OK", observation=digest(new), delivered=sorted(visible(new)-visible(view)))
    r["action_view"] = new
    m.db.save(m.state, r, "action_observed", step=step["id"])


def initial(m, r, parent):
    structure = m.adapter.structure(Path(parent["source"]))
    public = {k: dict(editable=v["editable"]) for k,v in structure.items()}
    # Build the original submission contract without any retrieved history or diagnostics.
    view = context.ResearchContext(m.task,m.root).build(
        dict(parent, comparisons={}, diagnostics={}), empty(), public, m.budget.remaining())
    for key in ("dataset_profile","training_diagnostics","gradient_statistics","embedding_statistics",
                "evaluation_diagnostics","experiment_comparison","verification"):
        view.pop(key, None)
    r.update(skills_used=[], memory_retrieval=dict(bytes=0,references=[],provided=[]))
    if m.comparison:
        from .ablation import prepare_view
        prepare_view(m,r,view,structure)
    view.update(action_evidence={}, research_objective=m.state["campaign"]["research_objective"])
    if diagnostic_mode(m.state):
        view["observation_protocol"] = P7_VERSION
    if (m.comparison or {}).get("method_evidence"):
        view["method_evidence"] = m.comparison["method_evidence"]
        if view["method_evidence"] == paper_evidence.VERSION:
            r["method_evidence"] = paper_evidence.VERSION
    if (m.comparison or {}).get("runtime", {}).get("intent_protocol"):
        view["intent_protocol"] = m.comparison["runtime"]["intent_protocol"]
    if "training_contract" in view:
        attempted = [old.get("change") for old in m.db.history()[:-1]
                     if old.get("parent_commit")==r["parent_commit"]]
        view["legal_changes"] = [c for c in view["legal_changes"] if c not in attempted]
        from . import ablation
        if view["training_contract"].get("research_space") == ablation.BPR_SPACE:
            view["training_contract"]["attempted_designs"] = [
                ablation.canonical(c) for c in attempted if ablation.generated(c)]
        if m.comparison:
            r["injection"]["legal_changes"] = view["legal_changes"]
    if staged(m.comparison or {}):
        require(view["history_directory"] == [f"{r['campaign_id']}-{i:04d}" for i in range(1,r["iteration"])],
                "inquiry history cutoff drift")
        view["inquiry"] = dict(catalog=[m.db.get(i).get("change") for i in range(1,r["iteration"])])
    return view


def seal(r):
    return digest([r["experiment_id"],r["parent_iteration"],r["parent_commit"],
                   r["structured_proposal"],r["research_contexts"][-1]["sha256"]])


def verify(m,r,parent):
    require(r.get("submission")==seal(r) and r["parent_iteration"]==m.state["champion"]
            and r["parent_commit"]==parent["git_commit"]
            and r["actions"][-1]["status"]=="SUBMITTED", "submission integrity")
    ctx = r["research_contexts"][-1]
    require(fingerprint(m.root/r["experiment_id"]/ctx["file"])==ctx["sha256"], "context integrity")
    if m.workspace.policy.level=="L0":
        import json
        view = json.loads((m.root/r["experiment_id"]/ctx["file"]).read_bytes())
        arm = (m.state.get("study") or {}).get("comparison") or {}
        if arm.get("method_evidence") == paper_evidence.VERSION:
            require(r.get("source_link"), "missing paper binding integrity")
            paper_evidence.check_view(view, r, m.state["campaign"]["literature"])
        expected = m.agent.check_proposal(m.task,view,r["structured_proposal"])
        require(expected["change"]==r["change"], "bound change integrity")


def stop(m,r,reason):
    from .skills import lifecycle as skill_lifecycle
    # Only an accepted terminal action may open the unmeasured review.
    steps = r.get("actions") or []
    review = bool(steps and steps[-1].get("status") == "ABSTAINED"
                  and not r.get("memory_condition") and skill_lifecycle.due(r) and r["campaign_id"] == "LIVE-C_17"
                  and (m.state.get("study", {}).get("comparison") or {}).get("runtime", {}).get("unit") == "LIVE-C"
                  and m.state["study"]["comparison"]["role"] == "main")
    if (staged(m.comparison or {}) and steps and steps[-1]["status"]=="ABSTAINED") or review or r.get("action_view",{}).get("method_evidence") or (r.get("memory_condition")
            and steps and steps[-1].get("status") == "ABSTAINED"):
        folder = m.root/r["experiment_id"]
        folder.mkdir(exist_ok=True)
        dest = folder/"research_context_actions.json"
        write(dest,dump(r["action_view"]))
        r["research_contexts"] = [dict(file=dest.name,sha256=fingerprint(dest),bytes=size(r["action_view"]))]
    r.update(proposal_status="INSUFFICIENT_EVIDENCE",plan=reason,execution_status="SKIPPED",
             structured_proposal=dict(status="INSUFFICIENT_EVIDENCE", reason=reason),
             promotion_status="SKIPPED",reason=reason,hypothesis="",modification_summary="",
             reflection="No candidate submitted.")
    r.pop("action_view",None)
    m.transition(r,"REFLECTION" if review else "MEMORY_UPDATE")


def submit(m,r,parent,view,step,action):
    require(not r.get("submission") and m.db.get(r["iteration"])["phase"]=="PROPOSAL",
            "second submission forbidden")
    require(all(e not in view["action_evidence"] or view["action_evidence"][e].get("value")
                for e in action["evidence_ids"]), "unavailable observation")
    proposal = m.agent.check_proposal(m.task,view,action["parameters"])
    folder = m.root/r["experiment_id"]
    folder.mkdir(exist_ok=True)
    path = folder/"research_context_actions.json"
    write(path,dump(view))
    r.update(proposal,research_contexts=[dict(file=path.name,sha256=fingerprint(path),bytes=size(view))])
    r["skills_used"] = [[s["skill_id"],s["version"]] for s in view["active_skills"]]
    if r["skills_used"]:
        r["skill_exposure"] = dict(provided=r["skills_used"],
            claimed=r["structured_proposal"]["hypothesis"].get("adopted_skills",[]))
    r["memory_retrieval"].update(provided=[x["id"] for x in view["retrieved_memory"].get("experiments",[])],
                                 bytes=size(view["retrieved_memory"])+size(view["active_skills"]))
    if sources.enabled(m.state):
        r["source_link"] = literature.binding(r,m.root)
    if r.get("retrievals"):
        retrieval.delivery(r,view,proposal=r["structured_proposal"])
    r["novelty"] = novelty(r,m.db.history()[:-1])
    if m.workspace.generated:
        r["proposal_sha256"] = scoring.sha(r["structured_proposal"])
    if m.workspace.policy.level != "L0":
        from .mutation import digest as patch_digest
        r["hypothesis_id"] = patch_digest(r["structured_proposal"])
    step.update(status="SUBMITTED")
    r["submission"] = seal(r)
    r.pop("action_view",None)
    m.transition(r,"CANDIDATE")


def advance(m,r,parent):
    """The Harness repeats PROPOSAL only while collecting observations."""
    s = m.state
    campaign.check(m)
    saved = m.db.get(r["iteration"])
    require(enabled(s) and s["active"]==r["iteration"] and r["phase"]==saved["phase"]=="PROPOSAL"
            and not r.get("submission") and not saved.get("submission")
            and parent["git_commit"]==r["parent_commit"] and s["champion"]==r["parent_iteration"],
            "forbidden second or stale proposal")
    steps = r.setdefault("actions",[])
    view = r.get("action_view")
    if steps and steps[-1]["status"]=="UNKNOWN":
        pause(m,r)
    if steps and steps[-1]["status"]=="PENDING":
        step = steps[-1]
        require(step["input"]==digest(view), "action input integrity")
    else:
        if not steps:
            view = initial(m,r,parent)
        else:
            require(steps[-1]["observation"]==digest(view), "observation integrity")
        remaining = budget(m,r)
        if remaining["decisions"]<=0 or remaining["seconds"]<=0:
            return stop(m,r,"Action or closing budget exhausted")
        view.update(remaining_budget=remaining, step=len(steps)+1, tools=menu(s,view,remaining))
        if size(view)>m.task.context_bytes:
            return stop(m,r,"Context budget exhausted")
        identity = [r["experiment_id"],r["parent_commit"],len(steps)]
        if diagnostic_mode(s):
            identity.extend([s["campaign_hash"], r["protocol_hash"]])
        if "training_contract" in view:
            identity.append(digest(view["training_contract"]))
        step = dict(id=digest(identity)[:24],
                    status="PENDING",input=digest(view),input_bytes=size(view),
                    visible=sorted(visible(view)),available=sorted(view["tools"]),
                    remaining=remaining,requests=0,bytes=0)
        if stage(view):
            step.update(stage=stage(view), context=deepcopy(view))
        steps.append(step)
        r["action_view"] = view
        m.db.save(s,r,"action_reserved",step=step["id"])
    try:
        if (m.comparison or {}).get("method_evidence") == paper_evidence.VERSION:
            paper_evidence.check_view(view, r, s["campaign"]["literature"])
            require(view["tools"] == menu(s, view, view["remaining_budget"]), "paper menu integrity")
        raw = campaign.invoke(m,r,OP,lambda:m.agent.act(deepcopy(view)))
        receipt = next(c for c in r["llm_calls"] if c["key"] == campaign.call_key(r,OP))
        step["bill"] = {k:receipt.get(k) for k in ("id","input_tokens","output_tokens","estimated_usd","latency_ms")}
        step["output"] = digest(raw)
        action = validate(raw,view)
        name = action["name"]
        step.update(name=name,purpose=action["purpose"],cited=action["evidence_ids"],
                    parameters_sha256=digest(action["parameters"]))
        if name in ("acquire","assess"):
            return advance_inquiry(m,r,view,step,action)
        if name=="abstain":
            step.update(status="ABSTAINED")
            return stop(m,r,action["purpose"])
        if name!="submit":
            require(not any(x.get("name")==name and x.get("parameters_sha256")==step["parameters_sha256"]
                            for x in steps[:-1]), "duplicate tool")
            return observe(m,r,parent,view,step,action)
        submit(m,r,parent,view,step,action)
    except (KeyError,TypeError,ValueError,RuntimeError,AttributeError) as exc:
        if r["phase"] != "PROPOSAL" or "integrity" in str(exc):
            raise
        step.update(status="INVALID",error=type(exc).__name__)
        stop(m,r,"Invalid or unavailable action")
