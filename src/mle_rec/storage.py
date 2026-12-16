"""SQLite is authoritative. Reports and JSON files can be rebuilt."""
from __future__ import annotations

import json
import sqlite3
import time
from datetime import datetime, timezone
from pathlib import Path

from .schemas import Record, TaskSpec, dump, require

EDGES = {
    "CREATED": {"PROPOSAL", "CANDIDATE", "FAILED"},
    "PROPOSAL": {"CANDIDATE", "FAILED", "MEMORY_UPDATE"},
    "CANDIDATE": {"PROPOSAL", "VERIFICATION", "FAILED"},
    "VERIFICATION": {"PROPOSAL", "TRAINING", "REJECTED", "FAILED"},
    "TRAINING": {"EVALUATION", "FAILED"},
    "EVALUATION": {"CONFIRMATION", "REJECTED", "FAILED"},
    "CONFIRMATION": {"TRAINING", "PROMOTION", "REJECTED", "FAILED"},
    "PROMOTION": {"PROMOTED", "REJECTED", "FAILED"},
    "PROMOTED": {"REFLECTION"}, "REJECTED": {"REFLECTION"}, "FAILED": {"REFLECTION"},
    "REFLECTION": {"MEMORY_UPDATE"}, "MEMORY_UPDATE": {"COMPLETED"},
    "COMPLETED": set(),
}


class Store:
    def __init__(self, root: Path, create: bool = False):
        self.memory = None
        self.root = root
        path = root / "harness.sqlite3"
        require(create or path.is_file(), "unknown campaign")
        self.db = sqlite3.connect(path)
        if create:
            self.db.executescript("""
                CREATE TABLE campaign (id INTEGER PRIMARY KEY, spec TEXT, state TEXT);
                CREATE TABLE experiments (iteration INTEGER PRIMARY KEY, record TEXT);
                CREATE TABLE events (id INTEGER PRIMARY KEY, at TEXT, experiment TEXT,
                                     phase TEXT, action TEXT, details TEXT);
            """)

    def initialize(self, spec: Record, state: Record) -> None:
        with self.db:
            self.db.execute("INSERT INTO campaign VALUES (1,?,?)", (dump(spec), dump(state)))
            self.event(None, "CREATED", "init", {})

    def load(self) -> tuple[TaskSpec, Record]:
        row = self.db.execute("SELECT spec,state FROM campaign").fetchone()
        require(row, "campaign initialization incomplete")
        return TaskSpec(**json.loads(row[0])), json.loads(row[1])

    def get(self, index: int) -> Record:
        return json.loads(self.db.execute("SELECT record FROM experiments WHERE iteration=?",
                                          (index,)).fetchone()[0])

    def history(self) -> list[Record]:
        return [json.loads(r[0]) for r in self.db.execute(
            "SELECT record FROM experiments ORDER BY iteration")]

    def event(self, eid: str | None, phase: str, action: str, details: Record) -> None:
        self.db.execute("INSERT INTO events(at,experiment,phase,action,details) VALUES(?,?,?,?,?)",
                        (datetime.now(timezone.utc).isoformat(), eid, phase, action, dump(details)))

    def save(self, state: Record, record: Record | None, action: str, **details) -> None:
        # Windows can briefly open an existing DB read-only. Retry only the
        # rolled-back transaction, never the agent, supervisor or training job.
        for attempt in range(4):
            try:
                self._persist(state, record, action, **details)
                return
            except sqlite3.OperationalError as exc:
                if (getattr(exc, "sqlite_errorcode", None) != sqlite3.SQLITE_READONLY
                        or attempt == 3 or self.db.in_transaction):
                    raise
                self.db.close()
                time.sleep(0.1 * 2**attempt)
                self.db = sqlite3.connect((self.root / "harness.sqlite3").resolve().as_uri()
                                          + "?mode=rw", uri=True)
                if self.memory is not None:
                    self.memory.bind(self.root.parent, self.db)

    def _persist(self, state: Record, record: Record | None, action: str, **details) -> None:
        with self.db:
            if self.memory and record and record["phase"] == "COMPLETED":
                task, _ = self.load()
                self.memory.archive(task, state, record)
            self.db.execute("UPDATE campaign SET state=? WHERE id=1", (dump(state),))
            if record is not None:
                self.db.execute("INSERT OR REPLACE INTO experiments VALUES (?,?)",
                                (record["iteration"], dump(record)))
            self.event(record["experiment_id"] if record else None,
                       record["phase"] if record else state["status"], action, details)
