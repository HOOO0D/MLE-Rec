"""Adapter contract and serial Python entrypoint runner."""
from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Protocol

from . import worker_guard
from .schemas import Record, TaskSpec, dump, fingerprint, number, require, write
from .workspace import Workspace


class BackboneAdapter(Protocol):
    def check(self) -> None: ...
    def structure(self, source: Path) -> Record: ...
    def verify(self, job: Record, record: Record) -> Record: ...
    def train(self, job: Record, record: Record) -> Record: ...
    def logs(self, job: Record) -> str: ...
    def load_weights(self, record: Record) -> Path: ...
    def evaluate(self, job: Record, record: Record) -> Record: ...
    def resources(self, output: Record) -> Record: ...


class PyTorchAdapter:
    def __init__(self, task: TaskSpec, workspace: Workspace):
        self.task, self.workspace = task, workspace

    def check(self) -> None:
        require(importlib.util.find_spec("torch") is not None, "torch unavailable")
        self._check_source()

    def _check_source(self) -> None:
        self.task.inputs()
        source = Path(self.task.source_dir)
        self.workspace.manifest(source)
        self.structure(source)
        for path in (self.task.train_entrypoint, self.task.evaluation_entrypoint):
            compile(Path(path).read_bytes(), path, "exec")

    def structure(self, source: Path) -> Record:
        return self.workspace.structure(source)

    def verify(self, job: Record, record: Record) -> Record:
        return self._launch(job, record)

    def train(self, job: Record, record: Record) -> Record:
        return self._launch(job, record)

    def logs(self, job: Record) -> str:
        return (Path(job["directory"]) / "worker.log").read_text(encoding="utf-8", errors="replace")

    def load_weights(self, record: Record) -> Path:
        # Deserialization and strict model loading happen in the isolated evaluator.
        checkpoint = Path(record["checkpoint"])
        require(fingerprint(checkpoint) == record["checkpoint_hash"], "checkpoint changed")
        return checkpoint

    def evaluate(self, job: Record, record: Record) -> Record:
        ref = record["trials"][len(record["confirmation"])] if job["stage"] == "confirm" else record
        return self._launch(job, record, self.load_weights(ref))

    @staticmethod
    def resources(output: Record) -> Record:
        result = {k: output[k] for k in ("training_time", "peak_gpu_memory", "parameters")
                  if k in output}
        require(all(number(v) and v >= 0 for v in result.values()), "invalid resource measurement")
        return result

    def _launch(self, job: Record, record: Record, checkpoint: Path | None = None) -> Record:
        directory = Path(job["directory"])
        directory.mkdir(parents=True, exist_ok=True)
        request = dict(stage=job["stage"], limit=job["limit"], seed=job["seed"],
                       source=record["source"], config=self.task.training_config,
                       adapter=self.task.adapter, entry=self.task.train_entrypoint,
                       checkpoint=str(checkpoint or directory / "weights.pt"))
        if "deadline" in job:
            request["deadline"] = job["deadline"]
        if self.workspace.sampling:
            from . import sampling
            request["sampling"] = sampling.binding(record, job["seed"])
            if job["stage"] == "verify" and (record.get("change") or {}).get("variable") == "score":
                request["parent_spec"] = record["parent_score_spec"]
            if job["stage"] in ("train","verify"):
                request["prefix_sha256"] = self.task.protocol["train_sha256"]
        if self.workspace.generated:
            request["binding"] = dict(manifest=record["manifest"], commit=record["git_commit"],
                                      score_sha256=record["score_sha256"],
                                      protocol=record["protocol_hash"], seed=job["seed"])
            if job["stage"] == "verify" and record.get("parent_score_sha256") not in (
                    None, record["score_sha256"]):
                request["parent_spec"] = record["parent_score_spec"]
        if self.task.collect_diagnostics and self.task.adapter == "torch" and job["stage"] in ("train", "evaluate"):
            request["diagnostic_groups"] = str(self.workspace.root / "dataset_groups.json")
        if self.workspace.policy.level != "L0":
            request.update(architecture=True, reference=record["iteration"] == 0,
                           backend=self.workspace.policy.backend,
                           training_input=self.task.dataset_path)
        if job["stage"] == "verify":
            request["reference_loss"] = self.task.verification_loss
            request["peak_limit"] = self.task.peak_gpu_limit_mb
            structure = self.structure(Path(record["source"]))
            request["bindings"] = []
            for key, attr in self.task.module_bindings.items():
                if self.workspace.policy.level != "L0":
                    continue
                file, _, name = key.partition(":")
                request["bindings"].append([attr, structure[file]["editable"][name]])
        if checkpoint:
            request.update(entry=self.task.evaluation_entrypoint, protocol=self.task.protocol,
                           validation_path=(self.task.confirmation_path if job["stage"] == "confirm"
                                            else self.task.validation_path))
            if job["stage"]=="confirm" and "confirmation_users" in self.task.protocol:
                request["protocol"]=dict(self.task.protocol,validation_users=self.task.protocol["confirmation_users"])
        elif job["stage"] == "train":
            request["dataset_path"] = self.task.dataset_path
        path = directory / "request.json"
        if path.exists():
            require(path.read_text(encoding="utf-8") == dump(request), "job spec changed")
        else:
            write(path, dump(request))
        env = worker_guard.environment(directory, request["config"])
        flags = subprocess.CREATE_NEW_PROCESS_GROUP if os.name == "nt" else 0
        subprocess.run([sys.executable, "-I", "-B", "-S", str(Path(__file__).with_name("supervisor.py"))],
                       stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                       close_fds=True,
                       cwd=directory, env=env, check=True, timeout=job["limit"] + 30,
                       creationflags=flags, start_new_session=os.name != "nt")
        return json.loads((directory / "receipt.json").read_text(encoding="utf-8"))


class MockAdapter(PyTorchAdapter):
    def check(self) -> None:
        self._check_source()


class EvaluationAdapter:
    def __init__(self, task: TaskSpec):
        self.task = task

    def metrics(self, output: Record) -> Record:
        metrics = output["metrics"]
        names = {self.task.primary_metric, *self.task.secondary_metrics}
        require(isinstance(metrics, dict) and set(metrics) == names and
                all(number(v) for v in metrics.values()), "invalid validation metrics")
        return metrics
