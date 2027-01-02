"""Validate frozen provider settings and bind the task to a trusted adapter."""
from __future__ import annotations

import platform
import sys
from importlib.metadata import PackageNotFoundError, version

from .. import sampling, scoring
from ..adapters import BackboneAdapter, MockAdapter, PyTorchAdapter
from ..package_files import package_files
from ..schemas import Record, TaskSpec, fingerprint, require
from ..workspace import Workspace


def environment() -> Record:
    packages = {}
    for name in ("torch", "numpy", "filelock", "PyYAML"):
        try:
            packages[name] = version(name)
        except PackageNotFoundError:
            pass
    return dict(python=sys.version, executable=sys.executable, platform=platform.platform(),
                packages=packages, harness={name: fingerprint(path) for name, path in package_files().items()})


def adapter_for(t: TaskSpec, workspace: Workspace) -> BackboneAdapter:
    return {"mock": MockAdapter, "torch": PyTorchAdapter}[t.adapter](t, workspace)


def _runtime(t: TaskSpec, arm: Record | None) -> Record | None:
    """The new provider and the frozen P20.1 arm must occur together, even on resume."""
    if t.provider != "deepseek":
        require("runtime" not in (arm or {}), "unexpected runtime for legacy provider")
        return None
    from ..live_protocol import GATE_VERSION
    rt = (arm or {}).get("runtime")
    require(isinstance(rt, dict) and rt.get("version") == "p201-a" and
            rt.get("gate_protocol") == GATE_VERSION and
            arm.get("protocol") == "p7-v15" and "skill_cycle" not in arm and
            type(rt.get("live")) is bool and rt["live"] == (t.dataset_name != "synthetic") and
            t.adapter == "torch" and t.training_config.get("device") == "cpu" and
            t.context_mode == "ENHANCED_CONTEXT" and t.distill_interval == 3 and
            t.mutation_policy.get("level", "L0") == "L0" and
            t.mutation_mode == (scoring.VERSION if rt.get("unit") == "LIVE-A" else sampling.VERSION),
            "DeepSeek requires a frozen p201-a CPU arm")
    from .. import deepseek, live_budget
    plan = live_budget.for_runtime(rt)
    transport = deepseek._transport.get()
    require(transport is deepseek._LIVE if rt["live"] else callable(transport),
            "DeepSeek transport not authorized by StudyRunner")
    limits = plan["roles"].get(arm.get("role"))
    require(rt["provider"] == deepseek.profile() and rt["budget"] == plan and limits and
            t.max_iterations == limits["rounds"] and t.llm_call_budget == limits["calls"] and
            t.gpu_budget["campaign_seconds"] <= limits["cpu_seconds"], "runtime profile drift")
    return rt
