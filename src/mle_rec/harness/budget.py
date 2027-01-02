"""Meter provider calls and worker leases against the same campaign state."""
from __future__ import annotations

import json
from pathlib import Path
from uuid import uuid4

from .. import actions, campaign, sampling, verification as V
from ..agent import OpenAICompatible
from ..schemas import Record, TaskSpec, require


class BudgetManager:
    """Preauthorize wall time as an upper bound on single-device occupancy."""
    def __init__(self, task: TaskSpec, state: Record):
        self.task, self.state = task, state

    def remaining(self) -> Record:
        seconds = self.task.gpu_budget["campaign_seconds"] - self.state["seconds"]
        if "campaign" in self.state:
            from ..campaign import wall
            seconds = min(seconds, wall(self.state))
        return dict(iterations=self.task.max_iterations - self.state["iterations"],
                    calls=self.task.llm_call_budget - self.state["calls"],
                    seconds=seconds)

    def exhausted(self) -> str | None:
        # Do not admit a round that cannot afford both planning and reflection.
        need = 3 if self.task.mutation_policy.get("level") == "L2" else 2
        return next((k for k, v in self.remaining().items() if v < need and k == "calls"
                     or v <= 0), None)

    def reserve(self, r: Record, stage: str, directory: str) -> Record:
        limit = min(self.task.experiment_timeout, self.remaining()["seconds"],
                    self.task.gpu_budget["experiment_seconds"] - r["gpu_seconds"])
        require(limit > 0, "GPU budget exhausted")
        index = len(r["confirmation"]) if stage == "confirm" else len(r["trials"])
        return dict(stage=stage, directory=directory, limit=limit,
                    seed=self.task.random_seeds[index])

    def settle(self, r: Record, seconds: float) -> None:
        self.state["seconds"] += seconds
        r["gpu_seconds"] += seconds


def charge_call(manager, r: Record, operation: str, *, settings) -> None:
    require(manager.budget.remaining()["calls"] > 0, "provider budget exhausted")
    provider = manager.agent.provider
    runtime = None
    if manager.task.provider == "deepseek":
        from .. import deepseek, live_budget
        require(isinstance(provider, deepseek.DeepSeek), "unexpected provider")
        runtime = manager.state["study"]["comparison"]["runtime"]
        receipt = provider.reserve(operation)
        live_budget.reserve(manager, r, receipt)
        r.setdefault("llm_calls", []).append(receipt)
        manager.state.setdefault("llm", runtime["provider"])
    elif isinstance(provider, OpenAICompatible):
        receipt = provider.reserve(operation)
        if (manager.state.get("campaign", {}).get("actions") or {}).get("window") == campaign.WINDOW:
            receipt.update(window=campaign.WINDOW, reserved_input=campaign.INPUT_LIMIT, reserved_output=2048)
        r.setdefault("llm_calls", []).append(receipt)
        manager.state.setdefault("llm", settings())
    manager.state["calls"] += 1
    r["provider_calls"] += 1
    if runtime:
        receipt.update(id=manager.state["calls"], key=campaign.call_key(r, operation))
    elif "campaign" in manager.state:
        if not isinstance(provider, OpenAICompatible):
            r.setdefault("llm_calls", []).append(dict(model=manager.task.provider, operation=operation,
                status="PENDING", input_tokens=None, output_tokens=None, estimated_usd=None, latency_ms=None))
        r["llm_calls"][-1].update(id=manager.state["calls"], prompt_version=campaign.VERSION,
            key=campaign.call_key(r,operation))
        if manager.task.provider == "offline_reply" or (actions.enabled(manager.state)
                and manager.task.provider in ("mock","local_policy")):
            r["llm_calls"][-1].update(input_tokens=0, output_tokens=0, estimated_usd=0,
                                       prompt_version=manager.task.mutation_mode)
        if operation == "learn_skill_enhanced":
            r["llm_calls"][-1]["prompt_version"] = "LEARNED_V1"
        if operation == actions.OP:
            r["llm_calls"][-1]["prompt_version"] = actions.VERSION
        if manager.workspace.sampling and operation in (actions.OP,"plan_enhanced"):
            r["llm_calls"][-1]["prompt_version"] = sampling.VERSION+"/"+operation
        provider.campaign_timeout = max(.01, min(45, campaign.wall(manager.state)))
    manager.db.save(manager.state, r, "provider_call", number=manager.state["calls"])
    if runtime:
        provider.campaign_timeout = min(runtime["budget"]["request_seconds"], campaign.wall(manager.state))


def _worker_deadline(manager) -> float:
    deadline = manager.state["started_at"] + manager.state["campaign"]["max_wall_seconds"]
    return min(deadline, manager.state.get("main_deadline", deadline))

def check_reservation(manager, r: Record) -> None:
    """Never issue a fresh lease or expand a recovered worker's allowance."""
    job = r.get("job")
    if manager.runtime and job:
        event = manager.db.db.execute("SELECT details FROM events WHERE experiment=? AND action='reserve' "
                                   "ORDER BY id DESC LIMIT 1", (r["experiment_id"],)).fetchone()
        limit = min(manager.task.experiment_timeout,
                    manager.task.gpu_budget["campaign_seconds"] - manager.state["seconds"],
                    manager.task.gpu_budget["experiment_seconds"] - r["gpu_seconds"])
        require(event and json.loads(event[0]) == job and 0 < job["limit"] <= limit and
                job["deadline"] == manager._worker_deadline(), "worker reservation integrity")


def reserve_worker(manager, r: Record, stage: str) -> Record:
    """Only a new job gets a fresh directory, limit and deadline."""
    if not r["job"]:
        if stage in ("evaluate", "confirm"):
            ref = r["trials"][len(r["confirmation"])] if stage == "confirm" else r
            manager.adapter.load_weights(ref)
        path = manager.root / r["experiment_id"] / (stage + "-" + uuid4().hex)
        r["job"] = manager.budget.reserve(r, stage, str(path))
        if manager.runtime:
            r["job"]["deadline"] = manager._worker_deadline()
        manager.db.save(manager.state, r, "reserve", **r["job"])
    return r["job"]


def settle_worker(manager, r: Record, job: Record, receipt: Record, gate: str) -> Path:
    """Account even a failed attempt before interpreting its output."""
    elapsed = receipt["seconds"]
    manager.budget.settle(r, elapsed)
    directory = Path(job["directory"])
    r["artifact_paths"].append(str(directory))
    r["attempts"].append({**job, **receipt, "gate": gate})
    r["job"] = None
    report = r["verification"][gate]
    report["execution_time"] += elapsed
    report["resource_usage"]["worker_seconds"] += elapsed
    return directory


def invalidate_worker(manager, r: Record) -> None:
    """A protocol violation forfeits the entire unresolved reservation."""
    manager.budget.settle(r, r["job"]["limit"])
    r["attempts"].append(dict(r["job"], status="INVALIDATED", estimated=True,
                              seconds=r["job"]["limit"]))
    r["job"] = None


def check_worker_time(manager, job: Record, elapsed: float, gate: str) -> None:
    if elapsed > job["limit"] or not campaign.wall(manager.state):
        raise V.GateError(gate, "campaign_budget", V.RESOURCE, "worker budget exceeded")
