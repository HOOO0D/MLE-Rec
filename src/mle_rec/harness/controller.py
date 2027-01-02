"""Public campaign lifecycle. Keep one runner lock and store for the entire command."""
from __future__ import annotations

from pathlib import Path

from filelock import FileLock

from .. import campaign
from ..schemas import Record, TaskSpec, require
from ..storage import Store
from . import initialization, runner
from .manager import ExperimentManager


class Harness:
    def __init__(self, root: Path):
        self.root = root.resolve()
        self.pause_flag = self.root / "pause.request"
        self.lock = FileLock(self.root.parent / ".runner.lock", timeout=0)

    @classmethod
    def initialize(cls, base: Path, t: TaskSpec, *, study: Record | None = None,
                   config: campaign.CampaignSpec | None = None, replies: list | None = None) -> Harness:
        return cls(initialization.initialize(base, t, study=study, config=config, replies=replies))

    def pause(self) -> None:
        require((self.root / "harness.sqlite3").is_file(), "unknown campaign")
        self.pause_flag.touch()
        try:
            with self.lock:
                db = Store(self.root)
                try:
                    _, s = db.load()
                    if s["status"] not in ("COMPLETED", "FAILED"):
                        s["status"] = "PAUSED"
                        if "campaign" in s:
                            s["interventions"].append(dict(action="pause",iteration=s["iterations"]))
                        db.save(s, None, "paused")
                finally:
                    db.db.close()
        except TimeoutError:
            pass  # runner polls the durable request at phase boundaries

    def run(self, command: str, count: int = 1, *, authorize_sources=False, source_transport=None) -> Record:
        require(command in ("baseline", "run", "resume") and type(count) is int and count > 0,
                "invalid run request")
        with self.lock:
            db = Store(self.root)
            try:
                manager = ExperimentManager(self.root, db)
                return runner.run_locked(manager, self.pause_flag, command, count,
                                         authorize_sources=authorize_sources, source_transport=source_transport)
            finally:
                db.db.close()
