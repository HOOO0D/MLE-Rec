"""Optional offline sidecar for trusted research code. Never part of the promotion path."""
from copy import deepcopy
from dataclasses import asdict, dataclass, replace
from statistics import fmean
from time import perf_counter
from typing import Callable

from mle_rec.campaign import FidelityObservation
from mle_rec.schemas import Record, TaskSpec, number, require
from mle_rec.skills import digest


@dataclass(frozen=True)
class Estimate:
    metric: str
    prediction: float
    epochs: int | None = None
    checkpoint_sha256: str | None = None
    diagnostics: Record | None = None


ProxyEvaluator = Callable[[Record], Estimate]


def identity(row):
    return {key: row[key] for key in ("protocol_hash", "experiment_id", "parent_commit",
                                      "git_commit", "change", "metric_name", "random_seeds")}


@dataclass(frozen=True)
class Observation:
    candidate: str
    estimate: Estimate
    fidelity: FidelityObservation


def observe(row: Record, proxy: ProxyEvaluator | None = None) -> Observation | None:
    """Call once after verification and before training. Supply only the candidate projection."""
    if proxy is None:
        return None
    require(row["iteration"] > 0 and not row["trials"] and row["git_commit"] and
            all(row["verification"][g]["status"] == "PASS" for g in ("G0", "G1", "G2")),
            "expected verified untrained candidate")
    candidate = identity(row)
    start = perf_counter()
    estimate = proxy(deepcopy(candidate))
    seconds = perf_counter() - start
    require(isinstance(estimate, Estimate) and isinstance(estimate.metric, str) and estimate.metric
            and number(estimate.prediction), "invalid proxy observation")
    require(estimate.epochs is None or type(estimate.epochs) is int and estimate.epochs > 0,
            "invalid epoch count")
    sha = estimate.checkpoint_sha256
    require(sha is None or isinstance(sha, str) and len(sha) == 64 and
            all(c in "0123456789abcdef" for c in sha), "invalid checkpoint digest")
    return Observation(digest(candidate), estimate, FidelityObservation(
        fidelity_level="PROXY", proxy_metric=estimate.metric, proxy_cost=seconds,
        proxy_prediction=estimate.prediction, calibration_status="PENDING"))


def pair(observation: Observation, task: TaskSpec, row: Record) -> Record:
    """Join to a trusted terminal record. A partial run never yields a calibration target."""
    require(row["phase"] == "COMPLETED" and digest(identity(row)) == observation.candidate
            and row["metric_name"] == task.primary_metric and row["random_seeds"] == task.random_seeds,
            "different or unfinished candidate")
    complete = (row["execution_status"] == "SUCCESS" and
                [v["seed"] for v in row["trials"]] == task.random_seeds and
                (not task.confirmation_path or
                 [v["seed"] for v in row["confirmation"]] == task.random_seeds))
    score = fmean(v["metrics"][task.primary_metric] for v in row["trials"]) if complete else None
    require(score is None or number(score), "invalid full result")
    fidelity = replace(observation.fidelity, full_evaluation_result=score,
                       calibration_status="PAIRED" if complete else "INCOMPLETE")
    return dict(experiment_id=row["experiment_id"], candidate=observation.candidate,
                metric=task.primary_metric, decision=row["promotion_status"],
                full_worker_seconds=row["gpu_seconds"], fidelity=asdict(fidelity),
                partial=asdict(observation.estimate))
