"""The resolved JSON form is the campaign contract."""
from __future__ import annotations

import hashlib
import json
import math
import os
import re
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

import yaml

Record = dict[str, Any]


def dump(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, allow_nan=False, sort_keys=True, indent=2)


def fingerprint(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def write(path: Path, text: str) -> None:
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    # Windows can briefly lock an exported report. Only retry the atomic rename.
    for attempt in range(6):
        try:
            tmp.replace(path)
            break
        except PermissionError:
            if os.name != "nt" or attempt == 5:
                raise
            import time
            time.sleep(.05 * 2**attempt)


def number(x: Any) -> bool:
    return type(x) in (float, int) and math.isfinite(x)


def require(condition: Any, message: str) -> None:
    if not condition:
        raise ValueError(message)


@dataclass(frozen=True)
class TaskSpec:
    campaign_id: str
    task_name: str
    task_type: str
    backbone_name: str
    dataset_name: str
    dataset_path: str
    source_dir: str
    train_entrypoint: str
    evaluation_entrypoint: str
    primary_metric: str
    metric_direction: str
    secondary_metrics: list[str]
    random_seeds: list[int]
    gpu_budget: dict[str, float]
    max_iterations: int
    experiment_timeout: float
    allowed_modifications: dict[str, list[str]]
    protected_files: list[str]
    llm_call_budget: int
    max_repairs: int
    min_delta: float
    min_seed_wins: int
    adapter: str = "torch"
    provider: str = "mock"
    validation_path: str = ""
    confirmation_path: str = ""
    verification_loss: str | None = None
    minimum_job_seconds: float = 0.01
    module_bindings: dict[str, str] = field(default_factory=dict)
    protocol: Record = field(default_factory=dict)
    training_config: Record = field(default_factory=dict)
    peak_gpu_limit_mb: float | None = None
    max_parameters: int | None = None
    memory_context_bytes: int = 16384
    distill_interval: int = 5
    context_mode: str = "BASIC_CONTEXT"
    context_bytes: int = 32768
    collect_diagnostics: bool = False
    mutation_mode: str = "NUMERIC_ONLY"
    mutation_policy: Record = field(default_factory=dict)

    @classmethod
    def load(cls, path: Path) -> TaskSpec:
        try:
            raw = yaml.safe_load(path.read_text(encoding="utf-8"))
        except yaml.YAMLError as exc:
            # PyYAML includes source lines in its exception, even for secret fields.
            mark = getattr(exc, "problem_mark", None)
            location = f" at line {mark.line + 1}, column {mark.column + 1}" if mark else ""
            raise ValueError("invalid task YAML" + location) from None
        require(isinstance(raw, dict), "expected a YAML mapping")
        require(raw.get("provider") != "deepseek", "DeepSeek requires a frozen p201-a assignment")
        for key in ("source_dir", "train_entrypoint", "evaluation_entrypoint",
                    "dataset_path", "validation_path", "confirmation_path"):
            if raw.get(key):
                raw[key] = str((path.parent / raw[key]).resolve())
        return cls(**raw)

    def __post_init__(self) -> None:
        from .mutation import MutationPolicy
        MutationPolicy.parse(self)
        require(self.context_mode in ("BASIC_CONTEXT", "ENHANCED_CONTEXT"), "invalid context mode")
        require(type(self.context_bytes) is int and self.context_bytes >= 1024, "invalid context budget")
        require(type(self.collect_diagnostics) is bool, "invalid diagnostic switch")
        require(all(isinstance(s, str) and s.strip() for s in (
            self.task_name, self.task_type, self.backbone_name, self.dataset_name,
            self.source_dir, self.train_entrypoint, self.evaluation_entrypoint)), "missing task field")
        require(self.verification_loss in (None, "mse", "cross_entropy", "bce_logits"),
                "unsupported reference loss")
        require(number(self.minimum_job_seconds) and 0 < self.minimum_job_seconds <= self.experiment_timeout,
                "invalid minimum job duration")
        require(not self.confirmation_path or self.confirmation_path not in (
            self.dataset_path, self.validation_path), "confirmation must be a separate file")
        require(re.fullmatch(r"[A-Za-z0-9][a-zA-Z0-9_-]{0,79}", self.campaign_id),
                "invalid campaign_id")
        require(self.adapter in ("torch", "mock"), "unknown adapter")
        if self.provider == "deepseek":
            from . import sampling, scoring
            require(self.mutation_mode in (scoring.VERSION, sampling.VERSION) and self.adapter == "torch"
                    and self.task_type == "next_rating_basket" and self.dataset_name in ("synthetic", "MovieLens-100K")
                    and self.training_config.get("device") == "cpu" and self.confirmation_path
                    and self.context_bytes == 65536 and self.distill_interval == 3,
                    "DeepSeek is restricted to CPU P7 runtime assignments")
        else:
            require(self.provider in ("mock", "openai_compatible", "local_policy", "offline_reply"), "unknown provider")
        require(self.metric_direction in ("maximize", "minimize"), "invalid direction")
        for names in (self.secondary_metrics, self.protected_files, self.random_seeds):
            require(isinstance(names, list) and len(set(names)) == len(names), "expected unique list")
        metrics = [self.primary_metric, *self.secondary_metrics]
        require(len(set(metrics)) == len(metrics) and all(
            isinstance(m, str) and m.strip() for m in metrics), "invalid metrics")
        require(self.random_seeds and all(type(s) is int and 0 <= s < 2**32
                                          for s in self.random_seeds), "invalid seeds")
        require(type(self.memory_context_bytes) is int and self.memory_context_bytes >= 512,
                "memory context must be at least 512 bytes")
        for n in (self.max_iterations, self.min_seed_wins, self.llm_call_budget, self.distill_interval):
            require(type(n) is int and n > 0, "expected positive integer limit")
        require(type(self.max_repairs) is int and self.max_repairs >= 0, "invalid repair limit")
        require(self.min_seed_wins <= len(self.random_seeds), "insufficient seeds")
        require(number(self.min_delta) and self.min_delta >= 0, "invalid min_delta")
        require(set(self.gpu_budget) == {"experiment_seconds", "campaign_seconds"}, "invalid budget")
        for limit in (self.experiment_timeout, *self.gpu_budget.values()):
            require(number(limit) and limit > 0, "invalid timeout or GPU budget")
        for cap in (self.peak_gpu_limit_mb, self.max_parameters):
            require(cap is None or (number(cap) and cap > 0), "invalid resource cap")
        require(isinstance(self.allowed_modifications, dict) and self.allowed_modifications,
                "no editable model files")
        files = [*self.allowed_modifications, *self.protected_files]
        require(len({p.casefold() for p in files}) == len(files), "protected or duplicate path")
        for name in files:
            require(re.fullmatch(r"(?:[A-Za-z_]\w*/)*[A-Za-z_]\w*\.py", name),
                    "only relative Python source files allowed")
        for variables in self.allowed_modifications.values():
            require(isinstance(variables, list) and variables and
                    all(v.isidentifier() for v in variables), "invalid editable assignments")
        require(isinstance(self.module_bindings, dict), "expected module binding mapping")
        for key, attribute in self.module_bindings.items():
            file, _, name = key.partition(":")
            require(name in self.allowed_modifications.get(file, []) and
                    all(not part.startswith("_") and (part.isidentifier() or part.isdigit())
                        for part in attribute.split(".")), "invalid module attribute binding")
        require(isinstance(self.training_config, dict) and isinstance(self.protocol, dict),
                "expected config mappings")
        require(self.protocol.get("split", "validation") == "validation", "validation only")
        require(not re.search(r'"test(?:_path|_set|_split|_labels)?"\s*:', dump(
            [self.protocol, self.training_config]), re.I), "test input forbidden")
        if self.adapter == "torch":
            require(self.dataset_path and self.validation_path and self.protocol,
                    "provide train data, validation data and fixed protocol")
            require(self.dataset_path != self.validation_path, "use separate train/validation inputs")
            require(self.provider != "mock", "mock strategy is only for the mock fixture")
        require(self.train_entrypoint != self.evaluation_entrypoint, "separate entrypoints required")
        serialized = dump(asdict(self))
        require(not re.search(r'"[^"]*(?:api_key|password|secret|access_token)"\s*:',
                              serialized, re.I), "secrets forbidden in tasks")
        if self.provider != "deepseek" and "MLE_REC_API_KEY" in os.environ:
            key = os.environ.get("MLE_REC_API_KEY")
            require(not key or key not in serialized, "API key forbidden in task")

    def inputs(self) -> dict[str, str]:
        files = [self.train_entrypoint, self.evaluation_entrypoint]
        if self.adapter == "torch":
            files.extend([self.dataset_path, self.validation_path])
        if self.confirmation_path:
            files.append(self.confirmation_path)
        hashes = {name: fingerprint(Path(name)) for name in files}
        if self.confirmation_path:
            require(all(hashes[self.confirmation_path] != hashes[p]
                        for p in (self.dataset_path, self.validation_path) if p),
                    "duplicate confirmation content")
        return hashes
