"""Bounded default recall for campaigns without a retrieval policy."""
from __future__ import annotations

import json

from ..schemas import Record, TaskSpec, require
from .scope import lexical_score, scope_of, size, terms


def retrieve(memory, t: TaskSpec, state: Record, query: str, exclude: str) -> Record:
    scope = scope_of(t, state)
    result = dict(recent=[], skills=[], experiments=[], failures=[], semantic=[], external=[])
    budget = t.memory_context_bytes

    def append(key, item):
        result[key].append(item)
        if size(result) > budget:
            result[key].pop()
            return False
        return True

    if "skill_snapshot" in state:
        for advice in state["skill_snapshot"]:
            require(append("skills", advice), "frozen skill context exceeds budget")
    elif state.get("study"):
        for advice in state["study"]["skills"]:
            require(append("skills", advice), "study skill context exceeds budget")
    else:
        for skill in memory.skills.list(scope, "ACTIVE"):
            append("skills", memory.skills.advice(skill))
    comparison=(state.get("study") or {}).get("comparison")
    if comparison:
        for item in comparison.get("references",[]):
            if not append("experiments",item):
                break
        if not comparison["memory"]:
            return result
    recent = memory.db.execute("""SELECT projection FROM mem.episodes WHERE campaign=? AND id!=?
                              ORDER BY iteration DESC LIMIT 5""", (t.campaign_id, exclude))
    for p, in recent:
        row = json.loads(p)
        if len(result["recent"]) and size(result) + size(row) > budget * 0.60:
            break
        if not append("recent", row):
            append("recent", {k: row[k] for k in ("experiment_id", "iteration", "promotion_status")})
    result["recent"].reverse()
    for eid, kind, data in memory.db.execute("""SELECT episode,kind,data FROM mem.failures
            WHERE scope=? ORDER BY rowid DESC LIMIT 3""", (scope,)):
        f = json.loads(data)
        append("failures", dict(id=eid, kind=kind, modification=f["failed_modification"],
                                check=f["supporting_evidence"]["check"]))
    for statement, evidence in memory.db.execute("""SELECT statement,evidence FROM mem.semantic
            WHERE scope=? ORDER BY updated_at DESC LIMIT 4""", (scope,)):
        append("semantic", dict(statement=statement, evidence=json.loads(evidence)[:3]))
    tokens = terms(query)
    ranked = []
    for eid, campaign, other, backbone, dataset, task, data in memory.db.execute("""
            SELECT id,campaign,scope,backbone,dataset,task,projection FROM mem.episodes
            WHERE iteration>0 AND id!=? ORDER BY rowid DESC""", (exclude,)):
        p = json.loads(data)
        score = lexical_score(t, tokens, dict(p, backbone=backbone, dataset=dataset, task=task),
                              scope == other, campaign != t.campaign_id)
        if score is None:
            continue
        label = ("CROSS_BACKBONE_REFERENCE" if backbone != t.backbone_name else
                 "SAME_SCOPE" if scope == other else "CONTEXT_REFERENCE")
        ranked.append((score, dict(id=eid, backbone=backbone, dataset=dataset, task=task,
            applicability=label, hypothesis=p["hypothesis"][:240],
            interpretation=(p["reflection"] or "")[:160], decision=p["promotion_status"],
            validation_delta=p.get("delta"), modification=p["modification_summary"][:160])))
    for _, reference in sorted(ranked, key=lambda pair: pair[0], reverse=True)[:8]:
        append("experiments", reference)
    if not state.get("study") and state.get("campaign", {}).get("literature", {}).get("mode", "local") == "local":
        for ref in memory.external.search(f"{t.backbone_name} {t.dataset_name} {query}", 3):
            append("external", ref)
    return result
