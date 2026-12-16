"""Scoped failure patterns and the deliberately small Agent-visible projection."""
import hashlib

from .schemas import Record, TaskSpec, dump
from .verification import PERFORMANCE


def trigger(t: TaskSpec, r: Record) -> Record:
    return dict(backbone=t.backbone_name, dataset=t.dataset_name, task=t.task_type,
                protocol_hash=r["protocol_hash"], parent_commit=r["parent_commit"],
                change=r.get("change"))


def patterns(history: list[Record]) -> list[Record]:
    return [p for row in history for p in row.get("failure_patterns", [])]


def blocked(t: TaskSpec, r: Record, history: list[Record]) -> bool:
    return any(p["failure_type"] == PERFORMANCE and p["trigger_condition"] == trigger(t, r)
               for p in patterns(history))


def record_failure(t: TaskSpec, r: Record, history: list[Record], error) -> None:
    condition = trigger(t, r)
    pid = hashlib.sha256(dump([condition, error.kind]).encode()).hexdigest()[:20]
    previous = [p for p in patterns(history) + r.get("failure_patterns", []) if p["pattern_id"] == pid]
    ids = list(dict.fromkeys([eid for p in previous for eid in p["related_experiments"]]
                            + [r["experiment_id"]]))
    pattern = dict(pattern_id=pid, failure_type=error.kind, trigger_condition=condition,
                   supporting_evidence={"gate_id": error.gate, "check": error.key,
                                        "experiment": r["experiment_id"], "attempt": r["repairs"]},
                   scope={k: condition[k] for k in ("task", "dataset", "backbone", "protocol_hash")},
                   confidence="observed_exact_case", related_experiments=ids)
    r.setdefault("failure_patterns", []).append(pattern)


def trajectory(r: Record, parent: Record | None) -> Record:
    diagnostic = {}
    for gate, report in r["verification"].items():
        diagnostic[gate] = dict(status=report["status"], failed_checks=report["failed_checks"],
                                unverified=[k for k, v in report["checks"].items()
                                            if v == "NOT_VERIFIABLE"])
    comparison = r.get("comparisons", {}).get(r.get("parent_experiment_id"), {})
    details = {}
    if comparison:
        details = dict(comparison_status=comparison["status"],
                       historical_references=list(r["comparisons"]),
                       paired_performance=comparison.get("per_seed_delta"),
                       training_dynamics={k: v.get("training_diagnostics", {}).get("observations", [])
                                          for k, v in r.get("diagnostics", {}).items()},
                       diagnostic_evidence={k: f"{r['experiment_id']}/comparison.json#/{r['parent_experiment_id']}/{k}"
                         for k in ("gradient_statistics_delta", "embedding_statistics_delta", "group_metric_delta")
                         if k in comparison})
    return dict(**details, previous_modification=r.get("change"), verification_diagnostics=diagnostic,
                metric_changes={"directional_validation_delta": r.get("delta")},
                resource_changes={k: r[k] - parent[k] for k in (
                    "training_time", "peak_gpu_memory", "parameters", "gpu_seconds")}
                    if parent and len(parent["trials"]) == len(r["trials"]) else {},
                failure_patterns=r.get("failure_patterns", []),
                repeated_failed_directions=[p["pattern_id"] for p in r.get("failure_patterns", [])
                                            if len(p["related_experiments"]) > 1])
