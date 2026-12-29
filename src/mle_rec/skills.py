"""Versioned research methods. All transitions run inside a caller-owned transaction."""
from __future__ import annotations

import hashlib
import json
import sqlite3
from datetime import datetime, timezone

from .schemas import Record, dump, require


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


def digest(data) -> str:
    return hashlib.sha256(dump(data).encode()).hexdigest()


# These are compiler templates, not pre-approved skills.
METHODS = {
    "DIAGNOSIS": ("Trace recurring failures",
                  "Compare the first failing checks on two attempts. Separate an execution fault "
                  "from a failed validation hypothesis.", "Identify a testable failure mechanism."),
    "RESEARCH": ("Contrast supported and unsupported directions",
                 "Compare validation changes against the immediate parent. Predict a direction "
                 "and state which observation would disprove it.", "A falsifiable hypothesis."),
    "MODIFICATION": ("Check the effect of one edit",
                     "Trace the chosen assignment to the bound module attribute before changing it. "
                     "Keep unrelated settings fixed.", "One interpretable model change."),
    "EXPERIMENT_DESIGN": ("Avoid repeated unsuccessful edits",
                          "Compare the proposed assignment with prior rejections on this parent. "
                          "Choose an untried value if it repeats.", "Fewer duplicate experiments."),
    "REFLECTION": ("Separate evidence from interpretation",
                   "Report measured validation change, failed gates and available seed evidence. "
                   "List a competing explanation before drawing a conclusion.", "Calibrated reflection."),
}


class SkillLibrary:
    def __init__(self, db: sqlite3.Connection):
        self.db = db

    def provenance(self, skill):
        """Read legacy provenance without rewriting historical rows or advice."""
        if skill.get("strategy"):
            return skill["origin"], skill["strategy"]
        if skill["skill_id"].startswith("static-"):
            return "BUILTIN", "STATIC"
        for triggers, versions in self.db.execute("SELECT triggers,versions FROM mem.distillations"):
            if [skill["skill_id"], skill["version"]] in json.loads(versions):
                if "LLM_PERIODIC" in json.loads(triggers):
                    return "BUILTIN", "LLM_DISTILL"
                return "RULE", "RULE_DISTILL"
        return "LEGACY", "UNKNOWN"

    @staticmethod
    def _decode(raw):
        skill = json.loads(raw)
        if skill.get("strategy") == "LEARNED_V1":
            item = skill["method"]
            require(skill["content_hash"] == digest(item)
                    and skill["procedure"] == " ".join(item["steps"])
                    and skill["preconditions"] == [item["trigger"]]
                    and skill["expected_outcome"] == item["prediction"]
                    and skill["supporting_experiments"] == [x["id"] for x in item["observations"]],
                    "learned content integrity")
        return skill

    def list(self, scope: str | None = None, status: str | None = None) -> list[Record]:
        # 列出所有Skill
        rows = self.db.execute("""SELECT data FROM mem.skills WHERE
            (? IS NULL OR scope=?) AND (? IS NULL OR status=?) ORDER BY rowid""",
            (scope, scope, status, status))
        return [self._decode(row[0]) for row in rows]

    def get(self, sid: str, version: int) -> Record:
        # 获取Skill
        row = self.db.execute("SELECT data FROM mem.skills WHERE id=? AND version=?",
                              (sid, version)).fetchone()
        require(row, "unknown skill version")
        return self._decode(row[0])

    def _save(self, skill: Record, status: str, event: str) -> Record:
        sid, v = skill["skill_id"], skill["version"]
        previous = self.db.execute("SELECT status FROM mem.skills WHERE id=? AND version=?",
                                   (sid, v)).fetchone()
        edges = {None: {"PROPOSED"}, "PROPOSED": {"CANDIDATE"},
                 "CANDIDATE": {"VALIDATED", "DEPRECATED"},
                 "VALIDATED": {"ACTIVE", "DEPRECATED"}, "ACTIVE": {"ACTIVE", "DEPRECATED"}}
        require(status in edges.get(previous[0] if previous else None, ()), "invalid skill transition")
        skill.update(validation_status=status, updated_at=now())
        data = dump(skill)
        self.db.execute("""INSERT INTO mem.skills VALUES(?,?,?,?,?)
            ON CONFLICT(id,version) DO UPDATE SET status=excluded.status,data=excluded.data""",
            (sid, v, skill["scope"], status, data))
        self.db.execute("INSERT INTO mem.skill_events VALUES(?,?,?,?,?,?)",
                        (sid, v, skill["updated_at"], status, event, data))
        return skill

    def propose(self, scope: str, task: Record, category: str, evidence: list[str],
                finding: str, procedure: str | None = None) -> Record:
        name, template, outcome = METHODS[category]
        sid = category.lower() + "-" + scope[:12]
        version = self.db.execute("SELECT coalesce(max(version),0)+1 FROM mem.skills WHERE id=?",
                                  (sid,)).fetchone()[0]
        skill = dict(skill_id=sid, version=version, name=name, category=category,
                     description=finding, scope=scope, applicable_backbones=[task["backbone"]],
                     applicable_tasks=[task["task"]], applicable_datasets=[task["dataset"]],
                     preconditions=["same model, data and validation contract", finding],
                     procedure=procedure or template, expected_outcome=outcome,
                     supporting_experiments=list(dict.fromkeys(evidence)), counter_evidence=[],
                     confidence=0.0, created_at=now(), validation_ids=[])
        return self._save(skill, "PROPOSED", "draft")

    def organize(self, sid: str, v: int, *, counter_evidence=None, validation_plan=None) -> Record:
        skill = self.get(sid, v)
        evidence = skill["supporting_experiments"]
        require(len(set(evidence)) >= 2, "two distinct experiments required")
        if validation_plan is not None:
            skill.update(validation_plan=validation_plan,counter_evidence=counter_evidence or [])
        for eid in evidence + skill["counter_evidence"]:
            require(self.db.execute("""SELECT 1 FROM mem.episodes WHERE id=? AND scope=?
                AND iteration>0""", (eid, skill["scope"])).fetchone(), "invalid skill evidence")
        skill["confidence"] = 0.25
        return self._save(skill, "CANDIDATE", "evidence checked")

    def revise(self, sid: str, v: int, procedure: str) -> Record:
        old = self.get(sid, v)
        require(old.get("strategy") != "LEARNED_V1", "learned revision requires new evidence")
        require(0 < len(procedure.strip()) <= 1000 and procedure != old["procedure"],
                "provide a changed procedure of 1 to 1000 characters")
        context = dict(backbone=old["applicable_backbones"][0], task=old["applicable_tasks"][0],
                       dataset=old["applicable_datasets"][0])
        return self.propose(old["scope"], context, old["category"], old["supporting_experiments"],
                            old["description"], procedure)

    def record_study(self, report: Record) -> None:
        skill = self.get(report["skill_id"], report["version"])
        require(skill.get("strategy") != "LEARNED_V1", "trusted paired study required")
        require(skill["validation_status"] == "CANDIDATE", "not a candidate")
        self.db.execute("INSERT INTO mem.studies VALUES(?,?,?,?)",
                        (report["study_id"], skill["skill_id"], skill["version"], dump(report)))
        self._outcome(skill, report)

    @staticmethod
    def _runtime_study(skill, report, phase):
        if "runtime_sha256" in skill:
            require(report.get("cycle") == "p201-cycle-v1" and report.get("phase") == phase
                    and report.get("runtime_sha256") == skill["runtime_sha256"]
                    and report.get("synthetic") is skill["synthetic"]
                    and report.get("batch") == skill["group"] and report.get("scope") == skill["scope"]
                    and report.get("content_hash") == skill["content_hash"] and report.get("held_out_seeds") is True,
                    "mismatched LIVE-C study")

    def _outcome(self, skill, report):
        self._runtime_study(skill, report, "DECIDED")
        if skill.get("strategy") == "LEARNED_V1" and report["decision"] == "INCONCLUSIVE":
            return
        skill["validation_ids"].append(report["study_id"])
        if report["decision"] == "VALIDATED":
            skill["confidence"] = 0.75
            self._save(skill, "VALIDATED", "paired study passed")
        else:
            skill["confidence"] = 0.0
            skill["counter_evidence"].append(report["study_id"])
            self._save(skill, "DEPRECATED", "paired study rejected")

    def activate(self, sid: str, version: int) -> Record:
        skill = self.get(sid, version)
        require(skill["validation_status"] == "VALIDATED" and skill["validation_ids"],
                "independent validation required")
        if skill.get("strategy") == "LEARNED_V1":
            row = self.db.execute("SELECT report FROM mem.studies WHERE id=? AND skill=? AND version=?",
                                  (skill["validation_ids"][-1], sid, version)).fetchone()
            report = json.loads(row[0]) if row else {}
            self._runtime_study(skill, report, "ACTIVATED")
            require(report.get("decision") == "VALIDATED" and report.get("held_out_seeds")
                    and report.get("content_hash") == skill["content_hash"], "study integrity")
        for old in self.list(skill["scope"], "ACTIVE"):
            if old["skill_id"] == sid:
                require(old["version"] < version, "cannot roll back via activation")
                self._save(old, "DEPRECATED", "superseded by validated revision")
        return self._save(skill, "ACTIVE", "operator activation")

    def counter(self, sid: str, version: int, eid: str) -> Record:
        skill = self.get(sid, version)
        row = self.db.execute("SELECT facts FROM mem.episodes WHERE id=? AND scope=?",
                              (eid, skill["scope"])).fetchone()
        facts = json.loads(row[0]) if row else {}
        require(skill["validation_status"] == "ACTIVE" and eid not in skill["counter_evidence"]
                and [sid, version] in facts.get("skills_used", []) and facts.get("failure_type"),
                "expected a new failed experiment using this active skill")
        skill["counter_evidence"].append(eid)
        skill["confidence"] = max(0, skill["confidence"] - 0.25)
        return self._save(skill, "ACTIVE" if skill["confidence"] else "DEPRECATED", "counterexample")

    def deprecate(self, sid: str, version: int) -> Record:
        return self._save(self.get(sid, version), "DEPRECATED", "operator retirement")

    @staticmethod
    def advice(skill: Record) -> Record:
        advice = {k: skill[k] for k in ("skill_id", "version", "category", "procedure",
                                       "preconditions", "expected_outcome", "confidence")}
        if skill.get("strategy") == "LEARNED_V1":
            item = skill["method"]
            advice.update(strategy=skill["strategy"], trust="UNTRUSTED_ADVICE",
                          content_hash=skill["content_hash"], limitation=item["limitation"],
                          verification=item["verification"])
        return advice
