"""Root-scoped library attached to the campaign transaction."""
from __future__ import annotations

import json
import sqlite3
from difflib import SequenceMatcher
from pathlib import Path

from ..schemas import Record, TaskSpec, require
from ..skills import SkillLibrary, digest
from . import archive as writes, defaults
from .episodes import episode_values
from .references import ExternalKnowledge, References
from .scope import scope_of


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
        db.executescript((Path(__file__).parent.parent / "memory.sql").read_text(encoding="utf-8"))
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

    _episode_values = staticmethod(episode_values)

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
        return defaults.retrieve(self, t, state, query, exclude)
