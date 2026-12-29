"""Root-scoped library. The campaign and attached memory DB commit together."""
from __future__ import annotations

import json
import re
import sqlite3
from collections import Counter
from difflib import SequenceMatcher
from pathlib import Path
from typing import Protocol

from .agent import summary
from .schemas import Record, TaskSpec, dump, require
from .skills import METHODS, SkillLibrary, digest, now


def scope_of(t: TaskSpec, state: Record) -> str:
    scope = [t.adapter, t.task_type, t.backbone_name, t.dataset_name, t.primary_metric,
                   t.metric_direction, t.secondary_metrics, t.protocol, state["original"],
                   sorted(state["inputs"].items()), t.training_config, t.module_bindings,
                   t.allowed_modifications, t.verification_loss]
    if t.mutation_mode != "NUMERIC_ONLY":
        scope.extend([t.mutation_mode, t.mutation_policy])
    study = state.get("study") or {}
    runtime = (study.get("comparison") or {}).get("runtime")
    if runtime and runtime.get("version") == "p201-a":
        # Bind the experiment to this frozen unit (including simulation vs live),
        # but not to its role or training seeds: both held-out arms need this scope.
        scope.extend([runtime, study["batch"]])
    return digest(scope)


def terms(text: str) -> set[str]:
    return set(re.findall(r"\w{2,}", text.lower()))


def lexical_score(t, tokens, row, same_scope, other_campaign):
    overlap = len(tokens & terms(row["hypothesis"] + " " + row["modification_summary"]))
    model = row["backbone"] == t.backbone_name
    dataset = row["dataset"] == t.dataset_name
    if overlap or model or dataset:
        return (same_scope, model, dataset, row["task"] == t.task_type, overlap, other_campaign)


def size(obj) -> int:
    return len(dump(obj).encode("utf-8"))


class ExternalKnowledge(Protocol):
    def search(self, query: str, limit: int) -> list[Record]: ...


class References:
    def __init__(self, db: sqlite3.Connection):
        self.db = db

    def register(self, kind: str, citation: str, abstract: str, keywords: str) -> None:
        require(kind in ("PAPER", "DOCUMENTATION", "IMPLEMENTATION", "EXISTING_SKILL")
                and citation.strip() and abstract.strip(), "invalid reference")
        self.db.execute("INSERT INTO mem.external_sources VALUES(?,?,?,?,?)",
                        (digest([kind, citation]), kind, citation, abstract, keywords))

    def search(self, query: str, limit: int) -> list[Record]:
        rows = self.db.execute("SELECT kind,citation,summary,keywords FROM mem.external_sources")
        ranked = [(len(terms(query) & terms(keys + " " + abstract)), kind, cite, abstract)
                  for kind, cite, abstract, keys in rows]
        return [dict(kind=k, citation=c, summary=a, applicability="EXTERNAL_REFERENCE")
                for score, k, c, a in sorted(ranked, reverse=True)[:limit] if score]


class Memory:
    def __init__(self, base: Path, db: sqlite3.Connection):
        self.base = base.resolve()
        self.encoder = self.encoder_path = None
        self.bind(base, db)
        self.external: ExternalKnowledge = References(db)

    def bind(self, base: Path, db: sqlite3.Connection) -> None:
        self.db = db
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("ATTACH DATABASE ? AS mem", (str(base / "knowledge.sqlite3"),))
        db.executescript(Path(__file__).with_name("memory.sql").read_text(encoding="utf-8"))
        self.skills = SkillLibrary(db)
        if isinstance(getattr(self, "external", None), References):
            self.external.db = db

    def episode(self, eid: str) -> Record:
        row = self.db.execute("""SELECT facts,hypothesis,interpretation FROM mem.episodes
                               WHERE id=?""", (eid,)).fetchone()
        require(row, "unknown experiment")
        return dict(zip(("OBSERVED_FACT", "HYPOTHESIS", "INTERPRETATION"), map(json.loads, row)))

    def match(self, t: TaskSpec, scope: str, parent: Record, r: Record) -> Record:
        change = r.get("change") or {}
        direction = digest([scope, parent.get("manifest"), change.get("file"), change.get("variable")])
        signature = digest([direction, change, t.random_seeds])
        match = dict(direction=direction, signature=signature, status="NEW", related=None)
        if not change:
            return match
        rows = self.db.execute("""SELECT id,signature,hypothesis FROM mem.episodes
            WHERE scope=? AND direction=? AND iteration>0 ORDER BY rowid DESC""", (scope, direction))
        for eid, sig, hyp in rows:
            if sig == signature:
                match.update(status="EXACT", related=eid)
                break

            # 字符串相似度而非语义相似度
            if match["status"] == "NEW" and SequenceMatcher(
                None, r["hypothesis"].lower()[:512], json.loads(hyp)["hypothesis"].lower()[:512]
            ).ratio() >= 0.8:
                match.update(status="SIMILAR", related=eid)
        return match

    @staticmethod
    def _episode_values(t, s, r, scope, subject):
        """Canonical archive columns except the timestamp, also used for read-only checks."""
        duplicate = r["duplicate"]
        hypothesis = {k: r[k] for k in ("hypothesis", "plan", "modification_summary")}
        if "structured_proposal" in r:
            hypothesis["structured_proposal"] = r["structured_proposal"]
        # A rolled-back Store.save may retry with the already enriched dict.
        if "research_trace" in r:
            hypothesis["research_trace"] = r["research_trace"]
        facts = {k: v for k, v in r.items() if k not in (*hypothesis, "reflection", "structured_reflection", "repair_history")}
        facts.update(subject, scope=scope)
        if (s.get("study") or {}).get("batch"):
            facts["memory_group"] = s["study"]["batch"]
        hypotheses = dict(hypothesis, repairs=[h.get("structured_proposal") or h.get("hypothesis")
                                                for h in r.get("repair_history", [])])
        facts["repair_history"] = [{k: v for k, v in h.items() if k not in ("hypothesis", "structured_proposal")}
                                   for h in r.get("repair_history", [])]
        projection = summary(r)
        projection["duplicate"] = duplicate["status"]
        projection["execution_status"] = r["execution_status"]
        return (r["experiment_id"], t.campaign_id, r["iteration"], scope, t.backbone_name, t.dataset_name, t.task_type,
                duplicate["signature"], duplicate["direction"], dump(facts), dump(hypotheses),
                dump({k: r[k] for k in ("reflection", "structured_reflection") if k in r}), dump(projection))

    def archive(self, t: TaskSpec, s: Record, r: Record) -> None:
        eid, i = r["experiment_id"], r["iteration"]
        scope = scope_of(t, s)
        if self.db.execute("SELECT 1 FROM mem.episodes WHERE id=?", (eid,)).fetchone():
            if (s.get("campaign") and self.episode(eid)["OBSERVED_FACT"].get("protocol_hash") == r["protocol_hash"]
                    and self.db.execute("SELECT record FROM experiments WHERE iteration=?", (i,)).fetchone()==(dump(r),)):
                return
            raise ValueError("campaign id already archived; choose a new id")
        subject = dict(backbone=t.backbone_name, dataset=t.dataset_name, task=t.task_type)
        parent = {}
        if r["parent_experiment_id"]:
            parent = self.episode(r["parent_experiment_id"])["OBSERVED_FACT"]
        r["duplicate"] = self.match(t, scope, parent, r)
        values = self._episode_values(t, s, r, scope, subject)
        self.db.execute("""INSERT INTO mem.episodes VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)""", (*values, now()))
        for pattern in r.get("failure_patterns", []):
            attempt = pattern["supporting_evidence"]["attempt"]
            attempted = (r.get("repair_history", []) + [r])[attempt]
            failure = dict(pattern, failed_hypothesis=attempted.get("hypothesis"),
                           failed_modification=attempted.get("change"), recovery_attempts=r["repairs"],
                           recovery_outcome=r["promotion_status"], detail=attempted.get("reason"),
                           repair_evidence=f"{eid}/repair_history/{attempt}" if attempt < r["repairs"]
                           else f"{eid}/verification")
            self.db.execute("INSERT INTO mem.failures VALUES(?,?,?,?,?)",
                            (eid, attempt, scope, pattern["failure_type"], dump(failure)))
        if i and (not s.get("study") or s["study"].get("comparison")) and r.get("proposal_status", "PROPOSED") == "PROPOSED":
            self.distill(t, scope, r, parent, subject, s)
        if s.get("campaign"):
            from .distillation import persist
            if s["campaign"]["skill_mode"] == "LEARNED_V1":
                from . import learned
                learned.persist(self, t, s, subject, r)
            persist(self,scope,subject,r)
            comparison = (s.get("study") or {}).get("comparison") or {}
            if i and (comparison.get("skill_cycle") == "bootstrap-v1" or "decision" in comparison
                      or "runtime" in comparison):
                from . import research_trace
                if research_trace.enabled(s):
                    research_trace.persist(self, t, s, r)

    def distill(self, t: TaskSpec, scope: str, r: Record, parent: Record, subject: Record,
                state: Record) -> None:
        # A repeated refusal is evidence of planning behaviour, not another training failure.
        current = r["experiment_id"]
        rows = [json.loads(p) for p, in self.db.execute("""SELECT projection FROM mem.episodes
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
            self.db.execute("INSERT OR REPLACE INTO mem.semantic VALUES(?,?,?,?,?,?)",
                            (digest([scope, kind, subject_key]), scope, kind, dump(evidence),
                             statement, now()))
        if len(measured) >= 2 and t.adapter == "torch":
            # Only describe measured metadata. Do not infer user or item cardinalities.
            profile = dict(dataset=t.dataset_name, train_bytes=state.get("train_bytes"),
                           train_sha256=state["inputs"][t.dataset_path], task=t.task_type)
            self.db.execute("INSERT OR REPLACE INTO mem.semantic VALUES(?,?,?,?,?,?)",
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
            previous = self.db.execute("SELECT status FROM mem.skills WHERE id=? ORDER BY version DESC LIMIT 1",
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
            draft = self.skills.propose(scope, subject, category, evidence, finding, procedure)
            self.skills.organize(sid, draft["version"])
            versions.append([sid, draft["version"]])
        self.db.execute("INSERT INTO mem.distillations VALUES(?,?,?,?)",
                        (current, dump(triggers), dump(versions), now()))

    def retrieve(self, t: TaskSpec, state: Record, query: str, *, exclude: str = "",
                 trace=None, rebuild=False) -> Record:
        if state.get("campaign", {}).get("retrieval") is not None:
            from .retrieval import search
            return search(self, t, state, query, exclude, trace if trace is not None else {}, rebuild=rebuild)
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
            for skill in self.skills.list(scope, "ACTIVE"):
                append("skills", self.skills.advice(skill))
        comparison=(state.get("study") or {}).get("comparison")
        if comparison:
            for item in comparison.get("references",[]):
                if not append("experiments",item):
                    break
            if not comparison["memory"]:
                return result
        recent = self.db.execute("""SELECT projection FROM mem.episodes WHERE campaign=? AND id!=?
                                  ORDER BY iteration DESC LIMIT 5""", (t.campaign_id, exclude))
        for p, in recent:
            row = json.loads(p)
            if len(result["recent"]) and size(result) + size(row) > budget * 0.60:
                break
            if not append("recent", row):
                append("recent", {k: row[k] for k in ("experiment_id", "iteration", "promotion_status")})
        result["recent"].reverse()
        for eid, kind, data in self.db.execute("""SELECT episode,kind,data FROM mem.failures
                WHERE scope=? ORDER BY rowid DESC LIMIT 3""", (scope,)):
            f = json.loads(data)
            append("failures", dict(id=eid, kind=kind, modification=f["failed_modification"],
                                    check=f["supporting_evidence"]["check"]))
        for statement, evidence in self.db.execute("""SELECT statement,evidence FROM mem.semantic
                WHERE scope=? ORDER BY updated_at DESC LIMIT 4""", (scope,)):
            append("semantic", dict(statement=statement, evidence=json.loads(evidence)[:3]))
        tokens = terms(query)
        ranked = []
        for eid, campaign, other, backbone, dataset, task, data in self.db.execute("""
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
            for ref in self.external.search(f"{t.backbone_name} {t.dataset_name} {query}", 3):
                append("external", ref)
        return result
