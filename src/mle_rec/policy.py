from __future__ import annotations

from statistics import fmean

from .schemas import Record, TaskSpec, require


class BudgetManager:
    """Preauthorize wall time as an upper bound on single-device occupancy."""
    def __init__(self, task: TaskSpec, state: Record):
        self.task, self.state = task, state

    def remaining(self) -> Record:
        seconds = self.task.gpu_budget["campaign_seconds"] - self.state["seconds"]
        if "campaign" in self.state:
            from .campaign import wall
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


class PromotionPolicy:
    def __init__(self, task: TaskSpec):
        self.task = task

    def check_resources(self, r: Record) -> None:
        t = self.task
        require(r["gpu_seconds"] <= t.gpu_budget["experiment_seconds"], "GPU budget exceeded")
        if t.peak_gpu_limit_mb is not None:
            require(r["peak_gpu_memory"] <= t.peak_gpu_limit_mb, "GPU memory limit exceeded")
        if t.max_parameters is not None:
            require(r["parameters"] <= t.max_parameters, "parameter limit exceeded")

    def decide(self, r: Record, parent: Record | None) -> tuple[str, str]:
        t = self.task
        self.check_resources(r)
        require([v["seed"] for v in r["trials"]] == t.random_seeds, "incomplete trials")
        require(r["execution_status"] == "SUCCESS", "experiment not successful")
        key = t.primary_metric
        r["primary_metric"] = fmean(v["metrics"][key] for v in r["trials"])
        r["secondary_metrics"] = {m: fmean(v["metrics"][m] for v in r["trials"])
                                  for m in t.secondary_metrics}
        if not parent:
            return "BASELINE", "original baseline"
        require(parent["protocol_hash"] == r["protocol_hash"] and
                parent["experiment_id"] == r["parent_experiment_id"] and
                [v["seed"] for v in parent["trials"]] == t.random_seeds,
                "incomparable parent")
        sign = 1 if t.metric_direction == "maximize" else -1
        deltas = [sign * (v["metrics"][key] - p["metrics"][key])
                  for v, p in zip(r["trials"], parent["trials"], strict=True)]
        r.update(delta=fmean(deltas), seed_wins=sum(d > 0 for d in deltas))
        if r["delta"] <= 0 or r["delta"] < t.min_delta or r["seed_wins"] < t.min_seed_wins:
            return "REJECTED", "insufficient paired validation improvement"
        return "PROMOTED", f"passed configured threshold on {len(deltas)} seed(s)"
