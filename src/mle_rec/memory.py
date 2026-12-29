"""Root-scoped library. The campaign and attached memory DB commit together."""
from __future__ import annotations

import json
import re
import sqlite3
from difflib import SequenceMatcher
from pathlib import Path
from typing import Protocol

from .agent import summary
from .schemas import Record, TaskSpec, dump, require
from .skills import SkillLibrary, digest
from .knowledge import archive as writes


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
        writes.archive(self, t, s, r, scope_of(t, s))

    def distill(self, t: TaskSpec, scope: str, r: Record, parent: Record, subject: Record,
                state: Record) -> None:
        writes.distill(self, t, scope, r, parent, subject, state)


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
