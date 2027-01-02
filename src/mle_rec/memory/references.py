"""External reference catalogue within the attached library."""
from __future__ import annotations

import sqlite3
from typing import Protocol

from ..schemas import Record, require
from ..skills import digest
from .scope import terms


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
