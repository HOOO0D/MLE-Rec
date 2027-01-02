"""Same-agent evidence selection. Only trusted method templates can enter the library."""
import json

from .. import campaign
from ..memory import scope_of, size
from ..schemas import dump, require
from .methods import METHODS, now

GROUPS = ("new_skill_candidates", "revision_candidates", "merge_candidates", "deprecation_candidates")


def validate(ctx, reply):
    require(isinstance(reply,dict) and set(reply)=={*GROUPS,"evidence_summary"}
            and isinstance(reply["evidence_summary"],str) and len(reply["evidence_summary"])<=512,
            "invalid distillation")
    known = set(ctx["experiments"])
    for key in GROUPS:
        items = reply[key]
        require(isinstance(items,list) and len(items)<=3, "invalid candidate set")
        for item in items:
            require(isinstance(item,dict) and item.get("category") in METHODS, "invalid skill category")
            method = ctx["methods"][item["category"]]
            ids, counters = item.get("supporting_experiment_ids"),item.get("counter_evidence")
            expected=dict(method,supporting_experiment_ids=ids,counter_evidence=counters)
            if ctx.get("compose") and key in ("revision_candidates","merge_candidates"):
                parents=item.get("parent_skill_ids")
                active={s["skill_id"]:s for s in ctx["current_skills"]}
                count=1 if key=="revision_candidates" else 2
                require(isinstance(parents,list) and len(set(parents))==len(parents)==count
                        and set(parents)<=active.keys(),"invalid skill ancestry")
                expected["parent_skill_ids"]=parents
            require(isinstance(ids,list) and isinstance(counters,list) and
                    len(set(ids))>=2 and set(ids+counters)<=known and not set(ids)&set(counters)
                    and item==expected,
                    "unauthorized skill or unsupported evidence")
    return reply


def prepare(manager, row):
    state, t = manager.state, manager.task
    if state["campaign"]["skill_mode"] == "LEARNED_V1":
        from . import induction as learned
        return learned.prepare(manager, row)
    if (not row["iteration"] or state["campaign"]["skill_mode"]!="LLM_DISTILL"
            or row["iteration"] % t.distill_interval):
        return
    scope = scope_of(t,state)
    evidence = {eid:json.loads(data) for eid,data in manager.db.db.execute(
        "SELECT id,projection FROM mem.episodes WHERE scope=? AND iteration>0 ORDER BY rowid DESC LIMIT 12",
        (scope,))}
    if row["trials"]:
        evidence[row["experiment_id"]] = row
    seen = {eid:{k:p.get(k) for k in ("hypothesis","modification_summary","promotion_status","delta","failure_type")}
            for eid,p in evidence.items() if p.get("duplicate")!="EXACT"}
    if len(seen)<2:
        row["distillation_skip"]="insufficient scoped evidence"
        return
    methods = {k:dict(category=k,name=name,applicability_scope=scope,
        preconditions=["same task, data, backbone and protocol"],procedure=procedure,expected_effect=effect,
        validation_plan="independent paired skill study",uncertainty="unvalidated")
        for k,(name,procedure,effect) in METHODS.items()}
    ctx = dict(methods=methods,experiments=seen,current_skills=state["skill_snapshot"],
        failure_patterns=[eid for eid,p in seen.items() if p["failure_type"]],
        successful_patterns=[eid for eid,p in seen.items() if p["promotion_status"]=="PROMOTED"],
        counter_evidence=[eid for eid,p in seen.items() if p["promotion_status"]=="REJECTED"],
        schema=dict.fromkeys(GROUPS,[]), instruction="Return schema plus evidence_summary string. "
        "Copy a method exactly and add supporting_experiment_ids (>=2) and counter_evidence (IDs). "
        "Revisions, merges and deprecations are for human review only. Empty arrays allowed.")
    if (state.get("study") or {}).get("comparison"):
        ctx.update(compose=True,instruction="Return schema plus evidence_summary string. Copy one method "
            "per candidate exactly and add supporting_experiment_ids (>=2) and counter_evidence (IDs). "
            "For revision_candidates add parent_skill_ids with one current skill to augment. For "
            "merge_candidates use two distinct current skill IDs in execution order. Deprecation is review only.")
    if size(ctx)>t.context_bytes:
        row["distillation_skip"]="context cap"
        return
    try:
        row["skill_proposals"]=campaign.invoke(manager,row,"distill_skill",
            lambda: manager.agent.distill_skill(ctx))
        if ctx.get("compose"):
            active={s["skill_id"]:s for s in ctx["current_skills"]}
            row["compiled_skills"]=[]
            for key in ("revision_candidates","merge_candidates"):
                for item in row["skill_proposals"][key]:
                    parents=[active[k] for k in item["parent_skill_ids"]]
                    steps=list(dict.fromkeys([s["procedure"] for s in parents]+[item["procedure"]]))
                    if len(steps)>1:
                        row["compiled_skills"].append(dict(item,procedure=" ".join(steps)))
    except (RuntimeError, ValueError):
        row["distillation_skip"]="provider, response or budget failure"


def persist(memory, scope, subject, row):
    eid = row["experiment_id"]
    db = memory.db
    if "skill_proposals" in row:
        versions = []
        for item in row["skill_proposals"]["new_skill_candidates"]+row.get("compiled_skills",[]):
            draft = memory.skills.propose(scope,subject,item["category"],item["supporting_experiment_ids"],
                    item["uncertainty"],item["procedure"])
            sid,v = draft["skill_id"],draft["version"]
            memory.skills.organize(sid,v,counter_evidence=item["counter_evidence"],
                                   validation_plan=item["validation_plan"])
            versions.append([sid,v])
        db.execute("INSERT INTO mem.distillations VALUES(?,?,?,?)",(eid,dump(["LLM_PERIODIC"]),dump(versions),now()))
    event = db.execute("SELECT triggers,versions FROM mem.distillations WHERE episode=?", (eid,)).fetchone()
    row["skill_event"] = dict(triggers=json.loads(event[0]), versions=json.loads(event[1])) if event else None
    semantic = [key for key,ev in db.execute("SELECT id,evidence FROM mem.semantic WHERE scope=?", (scope,))
                if any(e.get("id")==eid for e in json.loads(ev))]
    row.update(memory_retrieval_trace=row.get("memory_retrieval",{}),
               evidence_references=row.get("structured_proposal",{}).get("hypothesis",{}).get("evidence_ids",[]),
               used_skills=row.get("skills_used",[]),duplicate_status=row["duplicate"]["status"],
               new_memory_items=dict(episode=eid,semantic=semantic,
                    failures=[p["pattern_id"] for p in row.get("failure_patterns",[])]))
    facts = memory.episode(eid)["OBSERVED_FACT"]
    for key in ("memory_retrieval_trace","evidence_references","used_skills","duplicate_status",
                "new_memory_items","skill_event"):
        facts[key]=row[key]
    db.execute("UPDATE mem.episodes SET facts=? WHERE id=?", (dump(facts),eid))
