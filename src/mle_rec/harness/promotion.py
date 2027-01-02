"""Schedule paired Search and Confirm, then recheck evidence before changing Champion."""
from __future__ import annotations

from statistics import fmean

from .. import campaign, verification as V
from ..schemas import Record, TaskSpec, require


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


def confirm(manager, r: Record) -> None:
    t = manager.task
    remaining = len(t.random_seeds) - len(r["trials"])
    split_jobs = len(t.random_seeds) - len(r["confirmation"]) if t.confirmation_path else 0
    available = min(manager.budget.remaining()["seconds"],
                    t.gpu_budget["experiment_seconds"] - r["gpu_seconds"])
    if manager.runtime:
        from ..live_protocol import search_eligibility
        V.require_pass(r, "G0", "G1", "G2")
        require([tr["seed"] for tr in r["trials"]] == t.random_seeds[:len(r["trials"])]
                and [tr["seed"] for tr in r["confirmation"]] == t.random_seeds[:len(r["confirmation"])],
                "seed prefix integrity")
        if remaining:
            # CONFIRMATION is the inherited scheduler state between two Search trials.
            require(not r["confirmation"] and not r["job"], "premature split integrity")
            if available < 2 * remaining * t.minimum_job_seconds:
                raise V.GateError("G3", "budget", V.RESOURCE, "insufficient Search budget")
            manager.transition(r, "TRAINING")
            return
        # Reject ineligible Search before charging any split work or applying its budget test.
        search_eligibility(t, r, manager.champion())
    V.require_pass(r, "G0", "G1", "G2", "G3")
    if not r["job"] and available < (2 * remaining + split_jobs) * t.minimum_job_seconds:
        raise V.GateError("G4", "budget", V.RESOURCE, "insufficient confirmation budget")
    if remaining:
        manager.transition(r, "TRAINING")
    elif split_jobs:
        manager.run_job(r, "confirm")
    else:
        r["execution_status"] = "SUCCESS"
        parent = manager.champion()
        decision, _ = manager.policy.decide(r, parent)
        if manager.runtime:
            from ..live_protocol import full_confirmation
            full_confirmation(t, r, parent, decision)
        else:
            V.confirmation(t, r, parent, decision)
        manager.transition(r, "PROMOTION")


def promote(manager, r: Record, parent: Record | None) -> None:
    s = manager.state
    if manager.runtime and (not campaign.wall(s) or manager.budget.remaining()["seconds"] < 0):
        raise V.GateError("G4", "campaign_budget", V.RESOURCE, "campaign budget exceeded")
    V.require_pass(r, "G0", "G1", "G2", "G3")
    if parent:
        V.require_pass(r, "G4")
    manager.check_inputs(r)
    for trial in r["trials"]:
        manager.adapter.load_weights(trial)
    if parent:
        manager.check_inputs(parent)
    decision, reason = manager.policy.decide(r, parent)
    r.update(promotion_status=decision, reason=reason)
    if decision != "REJECTED":
        s["champion"] = r["iteration"]
        if not parent:
            s["baseline"] = r["experiment_id"]
        manager.transition(r, "PROMOTED")
    else:
        manager.transition(r, "REJECTED")
