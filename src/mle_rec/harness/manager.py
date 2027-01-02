"""Per-campaign dependencies and the interface used by actions, Campaign and StudyRunner."""
from __future__ import annotations

from pathlib import Path

from .. import actions
from ..adapters import EvaluationAdapter
from ..agent import MockProvider, OpenAICompatible
from ..schemas import Record, require
from ..storage import Store
from ..workspace import Workspace
from . import budget, candidate, failures, jobs, promotion, proposal, reflection, retrieval, state
from .runtime import _runtime, adapter_for


class ExperimentManager:
    def __init__(self, root: Path, db: Store):
        from . import Memory, ResearchAgent

        self.root, self.db = root, db
        self.source_transport = None
        self.source_origin = "fixture"
        self.task, self.state = db.load()
        self.comparison = (self.state.get("study") or {}).get("comparison")
        self.runtime = _runtime(self.task, self.comparison)
        self.memory = db.memory = Memory(root.parent, db.db)
        t = self.task
        self.workspace = Workspace(root, t)
        self.adapter = adapter_for(t, self.workspace)
        self.budget = budget.BudgetManager(t, self.state)
        self.policy = promotion.PromotionPolicy(t)
        self.evaluator = EvaluationAdapter(t)
        if self.runtime:
            from ..deepseek import DeepSeek
            spec = self.state["campaign"]
            limits = self.runtime["budget"]["roles"][self.comparison["role"]]
            require(spec["stage"] == "BENCHMARK" and "replies" not in self.state and
                    spec["max_wall_seconds"] <= limits["wall_seconds"], "unauthorized runtime")
            self.agent = ResearchAgent(DeepSeek(self.comparison))
        elif t.provider == "offline_reply":
            from ..agent import OfflineReplies
            self.agent = ResearchAgent(OfflineReplies(self.state))
        elif t.provider=="local_policy":
            from ..ablation import LocalPolicy
            require(self.comparison,"local policy requires a comparison arm")
            self.agent=ResearchAgent(LocalPolicy(self.comparison))
        else:
            self.agent = ResearchAgent(MockProvider() if t.provider == "mock" else OpenAICompatible())
            if self.comparison:
                self.agent.provider.sampling = self.comparison["sampling"]

    def _cycle(self) -> bool:
        return bool(self.runtime and self.runtime["unit"] == "LIVE-C" and self.comparison["role"] == "main"
                    and not self.runtime.get("memory_condition"))

    def _may_learn(self, r: Record) -> bool:
        from ..skills import induction as skill_induction
        from ..skills import lifecycle as skill_lifecycle
        return bool(actions.enabled(self.state) and self.state["campaign"]["skill_mode"] == "LEARNED_V1"
                    and (r["trials"] or self._cycle() and skill_induction.boundary_abstention(r))
                    and (self._cycle() and skill_lifecycle.due(r) if self.runtime else
                         r["iteration"] % self.task.distill_interval == 0))

    def _study_due(self):
        from ..skills.lifecycle import cutoff
        return self.state["iterations"] == cutoff(self.db.history())

    def champion(self) -> Record | None:
        # 获取当前最优实验
        index = self.state["champion"]
        return self.db.get(index) if index is not None else None

    def create(self, baseline: bool) -> Record:
        return state.create(self, baseline)

    def transition(self, r: Record, phase: str) -> None:
        state.transition(self, r, phase)

    def advance(self, r: Record) -> None:
        return state.advance(self, r)

    def charge_call(self, r: Record, operation: str) -> None:
        from . import settings
        budget.charge_call(self, r, operation, settings=settings)

    def check_inputs(self, r: Record) -> None:
        candidate.check_inputs(self, r)

    def _cached_view(self, r: Record, op: str) -> Record | None:
        return retrieval.cached_view(self, r, op)

    def _enhanced_plan(self, r: Record, view: Record) -> None:
        proposal.enhanced_plan(self, r, view)

    def _enhanced_reflection(self, r: Record, view: Record) -> None:
        reflection.enhanced_reflection(self, r, view)

    def _candidate(self, r: Record) -> None:
        candidate.submit(self, r)

    def _worker_deadline(self) -> float:
        return budget._worker_deadline(self)

    def check_reservation(self, r: Record) -> None:
        budget.check_reservation(self, r)

    def run_job(self, r: Record, stage: str) -> None:
        jobs.run_job(self, r, stage)

    def confirm(self, r: Record) -> None:
        promotion.confirm(self, r)

    def query_memory(self, query: str) -> Record:
        return retrieval.query_memory(self, query)

    def _recall(self, r: Record, query: str) -> Record:
        return retrieval.recall(self, r, query)

    def handle_error(self, r: Record, error: Exception) -> None:
        failures.handle_error(self, r, error)
