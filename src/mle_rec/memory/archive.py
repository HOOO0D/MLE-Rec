"""Completion writes only. The caller owns the attached SQLite transaction."""
from __future__ import annotations

from collections import Counter
import json

from ..schemas import Record, TaskSpec, dump
from ..skills import METHODS, digest, now


def archive(memory, t: TaskSpec, s: Record, r: Record, scope: str) -> None:
    eid, i = r["experiment_id"], r["iteration"]
    if memory.db.execute("SELECT 1 FROM mem.episodes WHERE id=?", (eid,)).fetchone():
        if (s.get("campaign") and memory.episode(eid)["OBSERVED_FACT"].get("protocol_hash") == r["protocol_hash"]
                and memory.db.execute("SELECT record FROM experiments WHERE iteration=?", (i,)).fetchone()==(dump(r),)):
            return
        raise ValueError("campaign id already archived; choose a new id")
    subject = dict(backbone=t.backbone_name, dataset=t.dataset_name, task=t.task_type)
    parent = {}
    if r["parent_experiment_id"]:
        parent = memory.episode(r["parent_experiment_id"])["OBSERVED_FACT"]
    r["duplicate"] = memory.match(t, scope, parent, r)
    values = memory._episode_values(t, s, r, scope, subject)
    memory.db.execute("""INSERT INTO mem.episodes VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)""", (*values, now()))
    for pattern in r.get("failure_patterns", []):
        attempt = pattern["supporting_evidence"]["attempt"]
        attempted = (r.get("repair_history", []) + [r])[attempt]
        failure = dict(pattern, failed_hypothesis=attempted.get("hypothesis"),
                       failed_modification=attempted.get("change"), recovery_attempts=r["repairs"],
                       recovery_outcome=r["promotion_status"], detail=attempted.get("reason"),
                       repair_evidence=f"{eid}/repair_history/{attempt}" if attempt < r["repairs"]
                       else f"{eid}/verification")
        memory.db.execute("INSERT INTO mem.failures VALUES(?,?,?,?,?)",
                        (eid, attempt, scope, pattern["failure_type"], dump(failure)))
    if i and (not s.get("study") or s["study"].get("comparison")) and r.get("proposal_status", "PROPOSED") == "PROPOSED":
        memory.distill(t, scope, r, parent, subject, s)
    if s.get("campaign"):
        from ..skills.distillation import persist
        if s["campaign"]["skill_mode"] == "LEARNED_V1":
            from ..skills import induction as learned
            learned.persist(memory, t, s, subject, r)
        persist(memory,scope,subject,r)
        comparison = (s.get("study") or {}).get("comparison") or {}
        if i and (comparison.get("skill_cycle") == "bootstrap-v1" or "decision" in comparison
                  or "runtime" in comparison):
            from .. import research_trace
            if research_trace.enabled(s):
                research_trace.persist(memory, t, s, r)

def distill(memory, t: TaskSpec, scope: str, r: Record, parent: Record, subject: Record,
            state: Record) -> None:
    # A repeated refusal is evidence of planning behaviour, not another training failure.
    current = r["experiment_id"]
    rows = [json.loads(p) for p, in memory.db.execute("""SELECT projection FROM mem.episodes
        WHERE scope=? AND iteration>0 ORDER BY rowid DESC LIMIT 50""", (scope,))]
    history = [p for p in rows if p["experiment_id"].rsplit("-", 1)[0] == t.campaign_id]
    triggers = []
    if r["iteration"] % t.distill_interval == 0:
        triggers.append("PERIODIC")
    if len(history) > 1 and r.get("failure_type") and history[1]["failure_type"] == r["failure_type"]:
        triggers.append("REPEATED_FAILURE")
    if r["duplicate"]["status"] == "EXACT":
        triggers.append("REPEATED_DESIGN")
    if r["trials"] and parent and r["parameters"] != parent["parameters"]:
        triggers.append("STRUCTURE_CHANGE")

    def target(p):
        edit = (p.get("trajectory") or {}).get("previous_modification") or {}
        return edit.get("file"), edit.get("variable")

    group = [p for p in rows if target(p) == target(rows[0])]
    measured = [p for p in group if p["execution_status"] == "SUCCESS"
                and p.get("delta") is not None and p["duplicate"] != "EXACT"]
    successes = [p for p in measured if p["promotion_status"] == "PROMOTED"]
    failure_type = r.get("failure_type")
    failures = [p for p in group if failure_type and p["failure_type"] == failure_type
                and p["execution_status"] != "SKIPPED" and p["duplicate"] != "EXACT"]
    if len(successes) >= 2 and r["promotion_status"] == "PROMOTED":
        triggers.append("SIMILAR_SUCCESSES")
    subject_key = target(rows[0])
    for kind, items in [("MODEL_BEHAVIOR", measured), ("SUPPORTED_DIRECTION", successes),
                        (failure_type, failures)]:
        if len(items) < 2:
            continue
        evidence = [dict(id=x["experiment_id"], delta=x.get("delta"),
                         decision=x["promotion_status"]) for x in items]
        statement = (f"{t.backbone_name} on {t.dataset_name} ({t.task_type}), {subject_key}: "
                     f"{len(items)} {kind}, {sum(p['promotion_status']=='PROMOTED' for p in items)} "
                     f"promotions. Metric {t.primary_metric}.")
        memory.db.execute("INSERT OR REPLACE INTO mem.semantic VALUES(?,?,?,?,?,?)",
                        (digest([scope, kind, subject_key]), scope, kind, dump(evidence),
                         statement, now()))
    if len(measured) >= 2 and t.adapter == "torch":
        # Only describe measured metadata. Do not infer user or item cardinalities.
        profile = dict(dataset=t.dataset_name, train_bytes=state.get("train_bytes"),
                       train_sha256=state["inputs"][t.dataset_path], task=t.task_type)
        memory.db.execute("INSERT OR REPLACE INTO mem.semantic VALUES(?,?,?,?,?,?)",
                        (digest([scope, "DATASET_PROFILE"]), scope, "DATASET_PROFILE",
                         dump([{"id": p["experiment_id"]} for p in measured]), dump(profile), now()))
    if not triggers or state.get("campaign",{}).get("skill_mode") in ("STATIC","LLM_DISTILL","LEARNED_V1"):
        return
    versions = []
    groups = {}
    repeats = [p for p in group if p["duplicate"] == "EXACT"]
    if repeats:
        groups["EXPERIMENT_DESIGN"] = group
    if len(failures) >= 2 or "REPEATED_FAILURE" in triggers:
        groups["DIAGNOSIS"] = failures if len(failures) >= 2 else history[:2]
    if len(successes) >= 2:
        groups["RESEARCH"] = successes
    if "STRUCTURE_CHANGE" in triggers or len(successes) >= 2:
        groups["MODIFICATION"] = successes if len(successes) >= 2 else group
    if "PERIODIC" in triggers:
        groups["REFLECTION"] = history[:t.distill_interval]
    for category, items in groups.items():
        evidence = [p["experiment_id"] for p in items[:10]]
        if len(evidence) < 2:
            continue
        sid = category.lower() + "-" + scope[:12]
        previous = memory.db.execute("SELECT status FROM mem.skills WHERE id=? ORDER BY version DESC LIMIT 1",
                                   (sid,)).fetchone()
        if previous and previous[0] in ("PROPOSED", "CANDIDATE", "VALIDATED"):
            continue
        finding = (f"{t.backbone_name} / {t.dataset_name}, {category}, "
                   f"{len(evidence)} scoped observations, "
                   f"{sum(x['promotion_status']=='PROMOTED' for x in items[:10])} promotions, "
                   f"{sum(x['duplicate']=='EXACT' for x in items[:10])} duplicate proposals.")
        checks = Counter(key for p in items[:10]
                         for gate in p["trajectory"]["verification_diagnostics"].values()
                         for key in gate["failed_checks"])
        targets = Counter(target(p) for p in items[:10] if all(target(p)))
        procedure = METHODS[category][1]
        if targets:
            (file, variable), occurrences = targets.most_common(1)[0]
            procedure += (f" Start with {file} / {variable} when relevant "
                          f"({occurrences} prior proposals).")
        if checks:
            key, occurrences = checks.most_common(1)[0]
            procedure += f" Recheck {key} ({occurrences} prior flags) before interpreting the result."
        draft = memory.skills.propose(scope, subject, category, evidence, finding, procedure)
        memory.skills.organize(sid, draft["version"])
        versions.append([sid, draft["version"]])
    memory.db.execute("INSERT INTO mem.distillations VALUES(?,?,?,?)",
                    (current, dump(triggers), dump(versions), now()))
