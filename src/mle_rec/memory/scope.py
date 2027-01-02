"""Memory partitions, lexical matching and encoded size."""
from __future__ import annotations

import re

from ..schemas import Record, TaskSpec, dump
from ..skills import digest


def scope_of(t: TaskSpec, state: Record) -> str:
    scope = [t.adapter, t.task_type, t.backbone_name, t.dataset_name, t.primary_metric,
                   t.metric_direction, t.secondary_metrics, t.protocol, state["original"],
                   sorted(state["inputs"].items()), t.training_config, t.module_bindings,
                   t.allowed_modifications, t.verification_loss]
    if t.mutation_mode != "NUMERIC_ONLY":
        scope.extend([t.mutation_mode, t.mutation_policy])
    study = state.get("study") or {}
    runtime = (study.get("comparison") or {}).get("runtime")
    if runtime and runtime.get("version") == "p201-a":
        # Bind the experiment to this frozen unit (including simulation vs live),
        # but not to its role or training seeds: both held-out arms need this scope.
        scope.extend([runtime, study["batch"]])
    return digest(scope)


def terms(text: str) -> set[str]:
    return set(re.findall(r"\w{2,}", text.lower()))


def lexical_score(t, tokens, row, same_scope, other_campaign):
    overlap = len(tokens & terms(row["hypothesis"] + " " + row["modification_summary"]))
    model = row["backbone"] == t.backbone_name
    dataset = row["dataset"] == t.dataset_name
    if overlap or model or dataset:
        return (same_scope, model, dataset, row["task"] == t.task_type, overlap, other_campaign)


def size(obj) -> int:
    return len(dump(obj).encode("utf-8"))
