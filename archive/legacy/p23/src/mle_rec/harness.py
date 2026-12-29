"""Serial, checkpointed campaign controller. No agent-controlled transitions."""
from __future__ import annotations

import hashlib
import json
import platform
import subprocess
import sys
import time
from dataclasses import asdict
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
from uuid import uuid4

from filelock import FileLock

from . import campaign, distillation, feedback, verification as V
from .adapters import BackboneAdapter, EvaluationAdapter, MockAdapter, PyTorchAdapter
from .agent import MockProvider, OpenAICompatible, ProviderUnavailable, ResearchAgent
from .comparison import ExperimentComparator
from .context import ResearchContext
from .diagnostics import DatasetProfiler, P7_VERSION
from .novelty import novelty
from .mutation import FILE, MutationPolicy, PatchValidator, digest, registered_patch
from .llm import settings
from .memory import Memory, size
from .policy import BudgetManager, PromotionPolicy
from .reporting import export
from .schemas import Record, TaskSpec, dump, fingerprint, require, write
from .storage import EDGES, Store
from .workspace import Workspace
from . import scoring, retrieval, literature, sources, source_http, actions, sampling


def environment() -> Record:
    packages = {}
    for name in ("torch", "numpy", "filelock", "PyYAML"):
        try:
            packages[name] = version(name)
        except PackageNotFoundError:
            pass
    return dict(python=sys.version, executable=sys.executable, platform=platform.platform(),
                packages=packages, harness={p.name: fingerprint(p) for p in
                    Path(__file__).parent.iterdir() if p.suffix in (".py", ".sql")})


def adapter_for(t: TaskSpec, workspace: Workspace) -> BackboneAdapter:
    return {"mock": MockAdapter, "torch": PyTorchAdapter}[t.adapter](t, workspace)


def _runtime(t: TaskSpec, arm: Record | None) -> Record | None:
    """The new provider and the frozen P20.1 arm must occur together, even on resume."""
    if t.provider != "deepseek":
        require("runtime" not in (arm or {}), "unexpected runtime for legacy provider")
        return None
    from .live_protocol import GATE_VERSION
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
    from . import deepseek, live_budget
    plan = live_budget.design(rt["unit"], rt.get("research_space"), rt.get("memory_condition"))
    transport = deepseek._transport.get()
    require(transport is deepseek._LIVE if rt["live"] else callable(transport),
            "DeepSeek transport not authorized by StudyRunner")
    limits = plan["roles"].get(arm.get("role"))
    require(rt["provider"] == deepseek.profile() and rt["budget"] == plan and limits and
            t.max_iterations == limits["rounds"] and t.llm_call_budget == limits["calls"] and
            t.gpu_budget["campaign_seconds"] <= limits["cpu_seconds"], "runtime profile drift")
    return rt


class ExperimentManager:
    def __init__(self, root: Path, db: Store):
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
        self.budget = BudgetManager(t, self.state)
        self.policy = PromotionPolicy(t)
        self.evaluator = EvaluationAdapter(t)
        if self.runtime:
            from .deepseek import DeepSeek
            spec = self.state["campaign"]
            limits = self.runtime["budget"]["roles"][self.comparison["role"]]
            require(spec["stage"] == "BENCHMARK" and "replies" not in self.state and
                    spec["max_wall_seconds"] <= limits["wall_seconds"], "unauthorized runtime")
            self.agent = ResearchAgent(DeepSeek(self.comparison))
        elif t.provider == "offline_reply":
            from .agent import OfflineReplies
            self.agent = ResearchAgent(OfflineReplies(self.state))
        elif t.provider=="local_policy":
            from .ablation import LocalPolicy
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
        from . import learned
        return bool(actions.enabled(self.state) and self.state["campaign"]["skill_mode"] == "LEARNED_V1"
                    and (r["trials"] or self._cycle() and learned.boundary_abstention(r))
                    and (self._cycle() and learned.due(r) if self.runtime else
                         r["iteration"] % self.task.distill_interval == 0))

    def _study_due(self):
        from .learned import cutoff
        return self.state["iterations"] == cutoff(self.db.history())

    def champion(self) -> Record | None:
        # 获取当前最优实验
        index = self.state["champion"]
        return self.db.get(index) if index is not None else None

    def create(self, baseline: bool) -> Record:
        # 创建实验，Baseline=True表示创建基线实验
        s, t = self.state, self.task
        parent = self.champion()
        require(s["active"] is None and baseline == (parent is None), "invalid experiment start")
        if not baseline:
            if self._cycle() and self._study_due():
                from . import live_cycle, study_runner
                base = self.root.parent
                spec, _ = study_runner.load(base.parent.parent)
                live_cycle.verify(base, self.root, t, self.comparison, spec, s)
            elif ((self.comparison or {}).get("skill_cycle") and s["iterations"] == t.distill_interval
                  and s["campaign"]["skill_mode"] == "LEARNED_V1"):
                from . import paired_cycle, study_runner
                base = self.root.parent
                spec, _ = study_runner.load(base.parent.parent)
                paired_cycle.verify(base, self.root, t, self.comparison, spec, s)
            s["iterations"] += 1
            if "campaign" in s:
                campaign.boundary(self, s["iterations"])
        i = s["iterations"]
        if retrieval.enabled(s):
            from .skills import now
            s["retrieval_cutoff"] = now()
        eid = f"{t.campaign_id}-{i:04d}"
        s.update(active=i, status="BASELINE" if baseline else "RUNNING", reason=None)
        r = dict(experiment_id=eid, campaign_id=t.campaign_id, iteration=i,
                 parent_experiment_id=parent["experiment_id"] if parent else None,
                 parent_commit=parent["git_commit"] if parent else None,
                 phase="CREATED", hypothesis="Original baseline" if baseline else "",
                 plan="", modification_summary="", changed_files=[], code_diff="", git_commit=None,
                 random_seed=t.random_seeds[0], random_seeds=t.random_seeds,
                 training_config=t.training_config, primary_metric=None, secondary_metrics={},
                 metric_name=t.primary_metric, training_time=0.0, peak_gpu_memory=0, gpu_seconds=0.0,
                 parameters=0, execution_status="PENDING", promotion_status="PENDING", reflection="",
                 artifact_paths=[], trials=[], confirmation=[], repairs=0, attempts=[], job=None,
                 parent_iteration=s["champion"], verification=V.reports(eid),
                 protocol_hash=s["protocol_hash"], adapter=t.adapter, provider_calls=0)
        if self.runtime and self.runtime.get("research_space"):
            r["research_space"] = self.runtime["research_space"]
            if self.runtime.get("memory_condition"):
                r["memory_condition"] = self.runtime["memory_condition"]
            if self._cycle() and i == 5:
                r["generation_used"] = "learned_output" in self.db.get(3)
        if self.workspace.sampling and parent:
            r["parent_method_sha256"] = parent["method_sha256"]
        if self.workspace.generated and parent:
            r["parent_score_sha256"] = parent["score_sha256"]
            r["parent_score_spec"] = parent["score_spec"]
        self.db.save(s, r, "created")
        return r

    def transition(self, r: Record, phase: str) -> None:
        previous = r["phase"]
        # P19 bootstrap and p201-a need verifiable, phase-keyed caches after archival.
        arm = self.comparison or {}
        if not (self.task.provider == "deepseek" and arm.get("runtime", {}).get("version") == "p201-a"
                or self.task.provider == "offline_reply" and arm.get("skill_cycle") == "bootstrap-v1"):
            r.pop("operation_results", None)
        if previous == "PROPOSAL" and phase == "REFLECTION":
            from . import learned, research_trace
            require(self._cycle() and learned.boundary_abstention(r) and self._may_learn(r),
                    "forbidden abstention transition integrity")
            research_trace.check_calls(self.state, r)
        else:
            require(phase in EDGES[previous], f"illegal transition {previous} -> {phase}")
        r["phase"] = phase
        self.db.save(self.state, r, "transition", previous=previous)

    def charge_call(self, r: Record, operation: str) -> None:
        require(self.budget.remaining()["calls"] > 0, "provider budget exhausted")
        provider = self.agent.provider
        runtime = None
        if self.task.provider == "deepseek":
            from . import deepseek, live_budget
            require(isinstance(provider, deepseek.DeepSeek), "unexpected provider")
            runtime = self.state["study"]["comparison"]["runtime"]
            receipt = provider.reserve(operation)
            live_budget.reserve(self, r, receipt)
            r.setdefault("llm_calls", []).append(receipt)
            self.state.setdefault("llm", runtime["provider"])
        elif isinstance(provider, OpenAICompatible):
            receipt = provider.reserve(operation)
            if (self.state.get("campaign", {}).get("actions") or {}).get("window") == campaign.WINDOW:
                receipt.update(window=campaign.WINDOW, reserved_input=campaign.INPUT_LIMIT, reserved_output=2048)
            r.setdefault("llm_calls", []).append(receipt)
            self.state.setdefault("llm", settings())
        self.state["calls"] += 1
        r["provider_calls"] += 1
        if runtime:
            receipt.update(id=self.state["calls"], key=campaign.call_key(r, operation))
        elif "campaign" in self.state:
            if not isinstance(provider, OpenAICompatible):
                r.setdefault("llm_calls", []).append(dict(model=self.task.provider, operation=operation,
                    status="PENDING", input_tokens=None, output_tokens=None, estimated_usd=None, latency_ms=None))
            r["llm_calls"][-1].update(id=self.state["calls"], prompt_version=campaign.VERSION,
                key=campaign.call_key(r,operation))
            if self.task.provider == "offline_reply" or (actions.enabled(self.state)
                    and self.task.provider in ("mock","local_policy")):
                r["llm_calls"][-1].update(input_tokens=0, output_tokens=0, estimated_usd=0,
                                           prompt_version=self.task.mutation_mode)
            if operation == "learn_skill_enhanced":
                r["llm_calls"][-1]["prompt_version"] = "LEARNED_V1"
            if operation == actions.OP:
                r["llm_calls"][-1]["prompt_version"] = actions.VERSION
            if self.workspace.sampling and operation in (actions.OP,"plan_enhanced"):
                r["llm_calls"][-1]["prompt_version"] = sampling.VERSION+"/"+operation
            provider.campaign_timeout = max(.01, min(45, campaign.wall(self.state)))
        self.db.save(self.state, r, "provider_call", number=self.state["calls"])
        if runtime:
            provider.campaign_timeout = min(runtime["budget"]["request_seconds"], campaign.wall(self.state))

    def check_inputs(self, r: Record) -> None:
        try:
            require(self.task.inputs() == self.state["inputs"], "fixed inputs changed")
            for name, sha in self.state.get("profile_files", {}).items():
                require(fingerprint(self.root / name) == sha, "dataset profile changed")
            if r.get("source"):
                self.workspace.verify(Path(r["source"]), r["manifest"])
                if self.workspace.sampling:
                    parent = self.db.get(r["parent_iteration"]) if r["iteration"] else None
                    self.workspace.check_method(r, parent)
                if self.workspace.generated:
                    spec = self.workspace.score_spec(Path(r["source"]))
                    require(spec == r["score_spec"] and scoring.sha(spec) == r["score_sha256"],
                            "score integrity")
                    if r["parent_iteration"] is not None:
                        self.workspace.check_change(r, self.db.get(r["parent_iteration"]))
        except (ValueError, OSError, KeyError) as exc:
            raise V.GateError("G0", "integrity", V.PROTOCOL, str(exc)) from exc

    def _worker_deadline(self) -> float:
        deadline = self.state["started_at"] + self.state["campaign"]["max_wall_seconds"]
        return min(deadline, self.state.get("main_deadline", deadline))

    def check_reservation(self, r: Record) -> None:
        """Never issue a fresh lease or expand a recovered worker's allowance."""
        job = r.get("job")
        if self.runtime and job:
            event = self.db.db.execute("SELECT details FROM events WHERE experiment=? AND action='reserve' "
                                       "ORDER BY id DESC LIMIT 1", (r["experiment_id"],)).fetchone()
            limit = min(self.task.experiment_timeout,
                        self.task.gpu_budget["campaign_seconds"] - self.state["seconds"],
                        self.task.gpu_budget["experiment_seconds"] - r["gpu_seconds"])
            require(event and json.loads(event[0]) == job and 0 < job["limit"] <= limit and
                    job["deadline"] == self._worker_deadline(), "worker reservation integrity")

    def run_job(self, r: Record, stage: str) -> None:
        confirmation_job = stage == "confirm" if self.runtime else bool(r["trials"])
        gate = "G2" if stage == "verify" else ("G4" if confirmation_job else "G3")
        if gate == "G2":
            V.require_pass(r, "G0")
        else:
            V.require_pass(r, "G0", "G1", "G2")
            if gate == "G4":
                V.require_pass(r, "G3")
                if self.runtime:
                    from .live_protocol import search_eligibility
                    search_eligibility(self.task, r, self.champion())
        self.check_inputs(r)
        if stage == "verify" and not r["iteration"] and actions.diagnostic_mode(self.state):
            from .observations import profile
            profile(self, r)
        if not r["job"]:
            if stage in ("evaluate", "confirm"):
                ref = r["trials"][len(r["confirmation"])] if stage == "confirm" else r
                self.adapter.load_weights(ref)
            path = self.root / r["experiment_id"] / (stage + "-" + uuid4().hex)
            r["job"] = self.budget.reserve(r, stage, str(path))
            if self.runtime:
                r["job"]["deadline"] = self._worker_deadline()
            self.db.save(self.state, r, "reserve", **r["job"])
        job = r["job"]
        operation = {"verify": self.adapter.verify, "train": self.adapter.train,
                     "evaluate": self.adapter.evaluate, "confirm": self.adapter.evaluate}[stage]
        receipt = operation(job, r)
        elapsed = receipt["seconds"]
        self.budget.settle(r, elapsed)
        directory = Path(job["directory"])
        r["artifact_paths"].append(str(directory))
        r["attempts"].append({**job, **receipt, "gate": gate})
        r["job"] = None
        report = r["verification"][gate]
        report["execution_time"] += elapsed
        report["resource_usage"]["worker_seconds"] += elapsed
        if receipt["status"] != "OK":
            status = receipt["status"]
            if status in ("TIMEOUT", "INTERRUPTED"):
                self.state["reason"] = "worker " + status.lower()
            error = directory / "error.json"
            detail = f"{stage} {status}"
            info = {}
            if error.exists():
                info = json.loads(error.read_text(encoding="utf-8"))
                detail += f" {info['type']}: {info['message']}"
            key = stage
            if self.runtime and stage == "verify":
                if status in ("TIMEOUT", "INTERRUPTED"):
                    key = status.lower()
                elif info.get("probe_stage") in ("import", "initialization", "binding"):
                    key = info["probe_stage"]
            raise V.GateError(gate, key, V.classify(gate, detail), detail)
        self.check_inputs(r)
        if self.workspace.generated or self.workspace.sampling:
            require(fingerprint(directory / "output.json") == receipt["output_sha256"],
                    "worker output integrity")
        output = json.loads((directory / "output.json").read_text(encoding="utf-8"))
        if self.runtime:
            from . import worker_guard
            require(output.get("worker_guard") == worker_guard.VERSION, "worker guard integrity")
            if elapsed > job["limit"] or not campaign.wall(self.state):
                raise V.GateError(gate, "campaign_budget", V.RESOURCE, "worker budget exceeded")
        if self.workspace.sampling:
            require(receipt["method_sha256"]==output["method_sha256"]==r["method_sha256"]
                    and receipt["request_sha256"]==fingerprint(directory/"request.json"),
                    "sampling receipt integrity")
            if stage=="verify":
                r["sampling_contrast"] = output["sampling_witness"]["contrast"]
            elif stage=="train":
                require(fingerprint(directory/"weights.pt")==receipt["weights_sha256"],
                        "training checkpoint integrity")
                r.setdefault("sampling_witnesses",{})[str(job["seed"])] = output["sampling_witness"]
        if self.workspace.generated and stage != "verify":
            proof = output["score_witness"]
            proofs = r.setdefault("score_witnesses", {}).setdefault(str(job["seed"]), {})
            require(stage == "train" or proofs.get("train") == proof, "reconstruction integrity")
            proofs[stage] = proof
        if self.workspace.policy.level == "L2":
            require(output.get("isolation", {}).get("blocked") is True, "isolation proof missing")
            r.setdefault("isolation", []).append(dict(stage=stage, seed=job["seed"], **output["isolation"]))
        if self.task.collect_diagnostics and stage in ("train", "evaluate"):
            diag = r.setdefault("diagnostics", {}).setdefault(str(job["seed"]), {})
            diag.update(output.get("diagnostics", {}))
            path = directory / "diagnostics.json"
            if path.exists():
                key = "train_artifact" if stage == "train" else "eval_artifact"
                diag[key] = path.relative_to(self.root).as_posix()
                diag[key+"_sha256"] = fingerprint(path)
            if stage == "train":
                diag["training_time"] = output["training_time"]
        resources = self.adapter.resources(output)
        r["parameters"] = resources.get("parameters", r["parameters"])
        peak = resources.get("peak_gpu_memory", 0)
        usage = report["resource_usage"]
        usage["peak_gpu_memory_mb"] = max(usage["peak_gpu_memory_mb"], peak)
        r["peak_gpu_memory"] = max(r["peak_gpu_memory"], peak)
        r["training_time"] += resources.get("training_time", 0)
        self.policy.check_resources(r)
        if self.budget.remaining()["seconds"] < 0:
            raise V.GateError(gate, "campaign_budget", V.RESOURCE, "campaign budget exceeded")
        if stage == "verify":
            V.verify_probe(r, output, elapsed)
            V.require_pass(r, "G1", "G2")
            self.transition(r, "TRAINING")
        elif stage == "train":
            file = directory / "weights.pt"
            r.update(checkpoint=str(file), checkpoint_hash=fingerprint(file))
            if actions.diagnostic_mode(self.state):
                from .observations import bind
                bind(self.state, r, job["seed"])
            V.check(r, gate, f"training_seed_{job['seed']}", V.PASS, resources)
            self.transition(r, "EVALUATION")
        elif stage == "confirm":
            metrics = self.evaluator.metrics(output)
            r["confirmation"].append(dict(seed=job["seed"], metrics=metrics))
            self.db.save(self.state, r, "confirmation_evaluated", seed=job["seed"])
        else:
            metrics = self.evaluator.metrics(output)
            r["trials"].append(dict(seed=job["seed"], metrics=metrics,
                                    checkpoint=r["checkpoint"], checkpoint_hash=r["checkpoint_hash"]))
            if actions.diagnostic_mode(self.state):
                from .observations import bind
                bind(self.state, r, job["seed"])
            if gate == "G3":
                if self.runtime:
                    if len(r["trials"]) == len(self.task.random_seeds):
                        from .live_protocol import complete_search
                        complete_search(self.task, r, self.champion())
                else:
                    V.preliminary(self.task, r, self.champion())
            self.transition(r, "CONFIRMATION")

    def confirm(self, r: Record) -> None:
        t = self.task
        remaining = len(t.random_seeds) - len(r["trials"])
        split_jobs = len(t.random_seeds) - len(r["confirmation"]) if t.confirmation_path else 0
        available = min(self.budget.remaining()["seconds"],
                        t.gpu_budget["experiment_seconds"] - r["gpu_seconds"])
        if self.runtime:
            from .live_protocol import search_eligibility
            V.require_pass(r, "G0", "G1", "G2")
            require([tr["seed"] for tr in r["trials"]] == t.random_seeds[:len(r["trials"])]
                    and [tr["seed"] for tr in r["confirmation"]] == t.random_seeds[:len(r["confirmation"])],
                    "seed prefix integrity")
            if remaining:
                # CONFIRMATION is the inherited scheduler state between two Search trials.
                require(not r["confirmation"] and not r["job"], "premature split integrity")
                if available < 2 * remaining * t.minimum_job_seconds:
                    raise V.GateError("G3", "budget", V.RESOURCE, "insufficient Search budget")
                self.transition(r, "TRAINING")
                return
            # Reject ineligible Search before charging any split work or applying its budget test.
            search_eligibility(t, r, self.champion())
        V.require_pass(r, "G0", "G1", "G2", "G3")
        if not r["job"] and available < (2 * remaining + split_jobs) * t.minimum_job_seconds:
            raise V.GateError("G4", "budget", V.RESOURCE, "insufficient confirmation budget")
        if remaining:
            self.transition(r, "TRAINING")
        elif split_jobs:
            self.run_job(r, "confirm")
        else:
            r["execution_status"] = "SUCCESS"
            parent = self.champion()
            decision, _ = self.policy.decide(r, parent)
            if self.runtime:
                from .live_protocol import full_confirmation
                full_confirmation(t, r, parent, decision)
            else:
                V.confirmation(t, r, parent, decision)
            self.transition(r, "PROMOTION")

    def query_memory(self, query: str) -> Record:
        """For a trusted controller holding the runner lock. Expose only the query string."""
        index = self.state["active"]
        require(not actions.enabled(self.state), "use the metered action interface")
        require(index and isinstance(query, str) and 0 < len(query) <= 512, "inactive or invalid query")
        row = self.db.get(index)
        context = self._recall(row, query)
        view = dict(recent_experiments=context["recent"], active_skills=context["skills"],
                    retrieved_memory={k: context[k] for k in ("experiments", "failures", "semantic")
                                      if context[k]})
        retrieval.delivery(row, view, tool=True)
        self.db.save(self.state, row, "retrieval_delivered")
        return context

    def _recall(self, r: Record, query: str) -> Record:
        t, s = self.task, self.state
        require(retrieval.enabled(s) and s["active"] == r["iteration"]
                and r["phase"] in ("PROPOSAL", "REFLECTION"), "inactive retrieval")
        campaign.check(self)
        traces = r.setdefault("retrievals", [])
        if traces and traces[-1]["status"] == "PENDING":
            last = traces[-1]
            self.budget.settle(r, last["limit"])
            last.update(status="INTERRUPTED", seconds=last["limit"], estimated=True)
            self.db.save(s, r, "retrieval_interrupted")
            raise V.GateError("G0", "retrieval", V.RESOURCE, "unknown retrieval cost charged")
        limit = min(self.budget.remaining()["seconds"], t.experiment_timeout,
                    t.gpu_budget["experiment_seconds"] - r["gpu_seconds"])
        require(limit > 0, "retrieval budget exhausted")
        trace = dict(status="PENDING", phase=r["phase"], limit=limit, attempt=len(traces)+1)
        traces.append(trace)
        self.db.save(s, r, "retrieval_reserved", limit=limit)
        start = time.perf_counter()
        try:
            context = self.memory.retrieve(t, s, query, exclude=r["experiment_id"], trace=trace)
        except Exception as exc:
            trace.update(status="FAILED", error=type(exc).__name__)
            raise ValueError("retrieval unavailable: " + str(exc)[:160]) from exc
        except BaseException:
            trace.update(status="INTERRUPTED")
            raise
        else:
            trace.update(status="OK")
        finally:
            seconds = time.perf_counter()-start
            self.budget.settle(r, seconds)
            trace.update(seconds=seconds, elapsed_ms=seconds*1000)
            if seconds > limit:
                trace["status"] = "OVER_BUDGET"
            self.db.save(s, r, "retrieval_settled", seconds=seconds)
        require(seconds <= limit, "retrieval budget exhausted")
        return context

    def _cached_view(self, r: Record, op: str) -> Record | None:
        # A crash between the atomic receipt/result save and the next transition
        # must not bill another retrieval or archive a fictitious second prompt.
        if not self.runtime or campaign.call_key(r, op) not in r.get("operation_results", {}):
            return None
        plan = op == "plan_enhanced"
        entry = r["research_contexts"][-1] if plan else r["reflection_context"]
        prefix = "research" if plan else "reflection"
        path = self.root / r["experiment_id"] / f"{prefix}_context_{r['provider_calls']-1}.json"
        require(entry["file"] == path.name and fingerprint(path) == entry["sha256"], "cached view integrity")
        return json.loads(path.read_bytes())

    def _enhanced_plan(self, r: Record, view: Record) -> None:
        op = "plan_architecture" if self.workspace.policy.level != "L0" else "plan_enhanced"
        r.update(campaign.invoke(self, r, op, lambda: self.agent.propose_structured(self.task, view)))
        if any(a.get("strategy") == "LEARNED_V1" for a in view["active_skills"]):
            h = r["structured_proposal"].get("hypothesis", {})
            r["skill_exposure"] = dict(provided=r["skills_used"], claimed=h.get("adopted_skills", []))
        if sources.enabled(self.state):
            r["source_link"] = literature.binding(r, self.root)
        if retrieval.enabled(self.state):
            retrieval.delivery(r, view, proposal=r["structured_proposal"])
            if self.runtime:
                from .ablation import record_search_citations
                record_search_citations(r, view, r["structured_proposal"].get("hypothesis", {}).get("evidence_ids", []))
        if r["proposal_status"] != "PROPOSED":
            for name in ("change", "novelty", "numeric_settings"):
                r.pop(name, None)
            r.update(execution_status="SKIPPED", promotion_status="SKIPPED",
                     reason=r["plan"], hypothesis="", modification_summary="",
                     reflection="No training evidence collected.")
            self.transition(r, "MEMORY_UPDATE")
            return
        self._candidate(r)

    def _candidate(self, r: Record) -> None:
        r["novelty"] = novelty(r, self.db.history()[:-1])
        if self.workspace.generated:
            r["proposal_sha256"] = scoring.sha(r["structured_proposal"])
        if self.workspace.policy.level != "L0":
            r["hypothesis_id"] = digest(r["structured_proposal"])
        self.transition(r, "CANDIDATE")

    def _enhanced_reflection(self, r: Record, view: Record) -> None:
        r["structured_reflection"] = campaign.invoke(self, r, "reflect_enhanced",
            lambda: self.agent.reflect_structured(view))
        r["reflection"] = dump(r["structured_reflection"])
        if retrieval.enabled(self.state) and not actions.enabled(self.state):
            retrieval.delivery(r, view, reflection=r["structured_reflection"])
            if self.runtime:
                from .ablation import record_search_citations
                record_search_citations(r, view, r["structured_reflection"]["OBSERVED_FACT"])

    def advance(self, r: Record) -> None:
        # 状态机
        s, t, phase = self.state, self.task, r["phase"]
        parent = self.champion()
        if phase == "CREATED":
            self.transition(r, "PROPOSAL" if parent else "CANDIDATE")
        elif phase == "PROPOSAL":
            self.check_inputs(parent)
            if self.workspace.policy.level == "L2" and r.get("hypothesis_id"):
                self.transition(r, "CANDIDATE")
                return
            if actions.enabled(s):
                return actions.advance(self,r,parent)
            cached = self._cached_view(r, "plan_enhanced")
            if cached is not None:
                return self._enhanced_plan(r, cached)
            structure = self.adapter.structure(Path(parent["source"]))
            query = r.get("hypothesis") or parent["hypothesis"] + " " + t.task_name
            if retrieval.enabled(s) and not parent["iteration"] and not r.get("hypothesis"):
                query = t.task_name
            context = self._recall(r, query) if retrieval.enabled(s) else self.memory.retrieve(t, s, query)
            r["skills_used"] = [[x["skill_id"], x["version"]] for x in context["skills"]]
            r["memory_retrieval"] = dict(bytes=size(context), references=[
                x["id"] for x in context["experiments"]])
            if t.context_mode == "ENHANCED_CONTEXT":
                visible_parent = dict(parent, comparisons={}) if retrieval.enabled(s) else parent
                view = ResearchContext(t, self.root).build(visible_parent, context, structure,
                    self.budget.remaining(), r.get("repair_reason"))
                if self.workspace.sampling:
                    attempted = [old.get("change") for old in self.db.history()[:-1]
                                 if old.get("parent_commit")==r["parent_commit"]]
                    view["legal_changes"] = [c for c in view["legal_changes"] if c not in attempted]
                if "campaign" in s:
                    view["research_objective"] = s["campaign"]["research_objective"]
                    view["stagnation_review"] = s.get("review") if not self.comparison or self.comparison["memory"] else None
                    if retrieval.enabled(s) and retrieval.mode(s) == "off":
                        view["stagnation_review"] = None
                    while size(view) > t.context_bytes:
                        if view["retrieved_memory"]:
                            view["retrieved_memory"].popitem()
                        elif view["recent_experiments"]:
                            view["recent_experiments"].pop()
                        else:
                            raise ValueError("campaign context exceeds byte budget")
                    r["memory_retrieval"]["provided"] = [a["experiment_id"] for a in view["recent_experiments"]]
                if self.comparison:
                    from .ablation import prepare_view
                    prepare_view(self,r,view,structure)
                if sources.enabled(s):
                    literature.consult(self, r, view)
                if retrieval.enabled(s):
                    retrieval.delivery(r, view)
                folder = self.root / r["experiment_id"]
                folder.mkdir(exist_ok=True)
                path = folder / f"research_context_{r['provider_calls']}.json"
                write(path, dump(view))
                r.setdefault("research_contexts", []).append(dict(file=path.name, sha256=fingerprint(path),
                                                                  bytes=size(view)))
                return self._enhanced_plan(r, view)
            else:
                r.update(campaign.invoke(self,r,"plan",lambda: self.agent.propose(
                    t, parent, context, structure, self.budget.remaining(), r.get("repair_reason"))))
            self._candidate(r)
        elif phase == "CANDIDATE":
            if parent:
                if actions.enabled(s):
                    actions.verify(self,r,parent)
                if sources.enabled(s):
                    literature.verify(r, self.root)
                change = r["change"]
                if self.workspace.sampling:
                    self.check_inputs(parent)
                    require(not r.get("source") and not r["git_commit"] and s["active"]==r["iteration"]
                            and self.db.get(r["iteration"])["phase"]=="CANDIDATE", "second submission forbidden")
                    self.workspace.method(r,parent)
                elif self.workspace.generated:
                    self.check_inputs(parent)
                    require(r["parent_iteration"] == s["champion"], "parent integrity")
                    saved = self.db.get(r["iteration"])
                    require(not r["git_commit"] and not r.get("source")
                            and saved["phase"] == "CANDIDATE" and saved["iteration"] == s["active"]
                            and saved["proposal_sha256"] == r["proposal_sha256"],
                            "second submission forbidden")
                    self.workspace.check_change(r, parent)
                elif self.workspace.policy.level != "L0":
                    self.check_inputs(parent)
                    require(r["hypothesis_id"] == digest(r["structured_proposal"]), "hypothesis integrity")
                    if self.workspace.policy.level == "L2":
                        require(r.get("operation_results") or self.budget.remaining()["calls"] >= 2,
                                "patch and reflection budget exhausted")
                        patch = campaign.invoke(self,r,"repair_patch" if r["repairs"] else "generate_patch",
                            lambda: self.agent.generate_patch(parent, r, self.budget.remaining(), t.context_bytes))
                    else:
                        patch = registered_patch(parent, r)
                    r.update(patch=patch, patch_hash=digest(patch))
                    folder = self.root / r["experiment_id"] / f"patch-{r['provider_calls']}"
                    folder.mkdir(parents=True, exist_ok=True)
                    write(folder / "proposed.json", dump(patch))
                    original = (Path(parent["source"])/FILE).read_bytes()
                    (folder/"original.py").write_bytes(original)
                    r["artifact_paths"].append(str(folder))
                    content = PatchValidator(self.workspace.policy).apply(parent, r, patch)
                    (folder/"candidate.py").write_bytes(content)
                    write(folder/"applied.json", dump(patch))
                    if self.workspace.policy.level == "L2":
                        r["change"] = dict(change, value=hashlib.sha256(content).hexdigest())
                    r["novelty"] = novelty(r, self.db.history()[:-1])
                elif (not isinstance(change["file"], str) or change["variable"] not in
                        t.allowed_modifications.get(change["file"], [])):
                    raise V.GateError("G0", "allowed_modifications", V.PROTOCOL,
                                      "unauthorized file or assignment")
            else:
                require(self.workspace.manifest(Path(t.source_dir)) == s["original"], "source changed")
            r.update(self.workspace.snapshot(r, parent, r.get("change")))
            r["numeric_settings"] = {path: info["editable"] for path, info in
                                     self.adapter.structure(Path(r["source"])).items()}
            r["artifact_paths"].append(r["source"])
            self.transition(r, "VERIFICATION")
        elif phase == "VERIFICATION":
            if parent and actions.enabled(s):
                actions.verify(self,r,parent)
            if parent and sources.enabled(s):
                literature.verify(r, self.root)
            V.protocol(t, s, r, parent, self.workspace, self.budget.remaining())
            if self.runtime and parent:
                from .live_protocol import mechanism_review
                r["verification"]["G1"]["mechanism_review"] = mechanism_review(r, parent)
            duplicate_kind = "DUPLICATE_EXPERIMENT" if self.runtime else V.PERFORMANCE
            if parent and (self.workspace.generated or self.workspace.sampling) and novelty(r, self.db.history()[:-1])["status"] == "EXACT":
                raise V.GateError("G1", "duplicate", duplicate_kind, "duplicate on same Champion")
            if parent and feedback.blocked(t, r, self.db.history()[:-1]):
                raise V.GateError("G1", "repeated_direction", duplicate_kind,
                                  "same failed change on the same Champion and task")
            self.run_job(r, "verify")
        elif phase in ("TRAINING", "EVALUATION"):
            self.run_job(r, "train" if phase == "TRAINING" else "evaluate")
        elif phase == "CONFIRMATION":
            self.confirm(r)
        elif phase == "PROMOTION":
            if self.runtime and (not campaign.wall(s) or self.budget.remaining()["seconds"] < 0):
                raise V.GateError("G4", "campaign_budget", V.RESOURCE, "campaign budget exceeded")
            V.require_pass(r, "G0", "G1", "G2", "G3")
            if parent:
                V.require_pass(r, "G4")
            self.check_inputs(r)
            for trial in r["trials"]:
                self.adapter.load_weights(trial)
            if parent:
                self.check_inputs(parent)
            decision, reason = self.policy.decide(r, parent)
            r.update(promotion_status=decision, reason=reason)
            if decision != "REJECTED":
                s["champion"] = r["iteration"]
                if not parent:
                    s["baseline"] = r["experiment_id"]
                self.transition(r, "PROMOTED")
            else:
                self.transition(r, "REJECTED")
        elif phase in ("PROMOTED", "REJECTED", "FAILED"):
            previous = self.db.get(r["parent_iteration"]) if r["parent_iteration"] is not None else None
            if previous:
                r["comparisons"] = ExperimentComparator().report(r, self.db.history()[:-1])
            r["trajectory"] = feedback.trajectory(r, previous)
            self.transition(r, "REFLECTION")
        elif phase == "REFLECTION":
            from . import learned, research_trace
            review = self._cycle() and learned.boundary_abstention(r)
            if review:
                research_trace.check_calls(s, r)
                basis = learned.review_basis(self.memory, t, s, r["iteration"])
                require(r.setdefault("abstention_basis", basis) == basis, "abstention evidence drift")
                if basis in ("INCOMPATIBLE_PAIRED_EVIDENCE", "INDUCTION_CONTEXT_LIMIT"):
                    r["distillation_skip"] = basis
                    self.transition(r, "MEMORY_UPDATE")
                    return
            if not r["iteration"]:
                r["reflection"] = "Baseline recorded." if s["baseline"] else "Baseline failed."
            elif r.get("failure_type") in ("API_FAILURE","INVALID_RESPONSE"):
                r["reflection"] = (f"Fallback. {r['failure_type']} during {r['failed_stage']}. "
                                   "No candidate validation evidence or agent reflection.")
            elif r.get("failed_stage") == "PROPOSAL" and r.get("failure_type") == V.INFRA:
                r["reflection"] = "Fallback. Provider unavailable before proposal."
            elif (cached := self._cached_view(r, "reflect_enhanced")) is not None:
                self._enhanced_reflection(r, cached)
            else:
                try:
                    context = (actions.empty() if actions.enabled(s) else
                               self._recall(r, r["hypothesis"]) if retrieval.enabled(s) else
                               self.memory.retrieve(t, s, r["hypothesis"], exclude=r["experiment_id"]))
                    if t.context_mode == "ENHANCED_CONTEXT":
                        ref = self.db.get(r["parent_iteration"])
                        current = dict(r, comparisons={}, novelty=None) if retrieval.enabled(s) else r
                        if actions.diagnostic_mode(s):
                            # Observations are opt-in tools, including after a failed gate.
                            current = dict(current, diagnostics={})
                        view = ResearchContext(t, self.root).build(ref, context, {},
                            self.budget.remaining(), current=current)
                        if self.comparison:
                            from .ablation import prepare_view
                            prepare_view(self,r,view)
                        if self._may_learn(r):
                            view["may_learn"] = True
                        if "campaign" in s and isinstance(self.agent.provider, OpenAICompatible):
                            from .context import available_ids
                            options = sorted(available_ids(view),key=lambda k:("vs-" not in k, "gates" not in k,k))
                            view["evidence_index"] = {str(i):k for i,k in enumerate(options[:10],1)}
                            while size(view)>t.context_bytes and view["retrieved_memory"]:
                                view["retrieved_memory"].popitem()
                            require(size(view)<=t.context_bytes,"reflection context exceeds byte budget")
                        if retrieval.enabled(s) and not actions.enabled(s):
                            retrieval.delivery(r, view)
                        folder = self.root / r["experiment_id"]
                        folder.mkdir(exist_ok=True)
                        path = folder / f"reflection_context_{r['provider_calls']}.json"
                        write(path, dump(view))
                        if self.runtime:
                            r["reflection_context"] = dict(file=path.name, sha256=fingerprint(path))
                        self._enhanced_reflection(r, view)
                    else:
                        r["reflection"] = campaign.invoke(self,r,"reflect",lambda: self.agent.reflect(r, context))
                except ProviderUnavailable:
                    if review:
                        raise
                    if self.budget.remaining()["calls"] > 0:
                        raise
                    r["reflection"] = "Fallback. Provider unavailable and call budget exhausted."
                except (ValueError, RuntimeError, TypeError, KeyError, AttributeError) as exc:
                    if review:
                        raise
                    if "campaign" in s:
                        r["reflection_failure"] = "API_FAILURE" if str(exc).startswith("API_FAILURE") else "INVALID_RESPONSE"
                    r["reflection"] = f"Fallback. {r['promotion_status']} · {r['reason']}"
            self.transition(r, "MEMORY_UPDATE")
        elif phase == "MEMORY_UPDATE":
            if "skill_exposure" in r:
                r["skill_exposure"].update(candidate=r["git_commit"], decision=r["promotion_status"],
                                             metric=r["primary_metric"])
            if r.get("source_link"):
                r["source_result"] = dict(evidence_id=r["source_link"]["evidence_id"],
                    candidate=r["git_commit"], decision=r["promotion_status"], metric=r["primary_metric"],
                    gates={k: v["status"] for k, v in r["verification"].items()})
            if "campaign" in s:
                if not actions.enabled(s) or (r.get("structured_reflection", {}).get("request_skill")
                                              and (not self.runtime or self._may_learn(r))):
                    distillation.prepare(self, r)
                campaign.review(self, r)
                s["reason"] = s["reason"] or campaign.exhausted(s,self.db.history())
            reason = s["reason"] or self.budget.exhausted()
            if t.provider == "offline_reply" and s["iterations"] >= len(s["replies"]):
                reason = reason or "OFFLINE_REPLIES_COMPLETE"
            if not s["baseline"]:
                s.update(status="FAILED", reason=r["reason"])
            elif reason:
                s.update(status="COMPLETED", reason=reason)
            else:
                s.update(status="READY")
            s["active"] = None
            if "campaign" in s and s["status"] in ("COMPLETED","FAILED"):
                import time
                s["ended_at"] = time.time()
            self.transition(r, "COMPLETED")
        else:
            raise RuntimeError(f"unknown phase {phase}")

    def handle_error(self, r: Record, error: Exception) -> None:
        phase = r["phase"]
        if isinstance(error, ProviderUnavailable):
            needed = (3 if self.workspace.policy.level == "L2" else 2) if phase == "PROPOSAL" else (
                2 if phase == "CANDIDATE" else 1)
            if self.budget.remaining()["calls"] >= needed:
                self.state.update(status="PAUSED", provider_error=str(error))
                self.db.save(self.state, r, "provider_unavailable", diagnostic=str(error))
                raise error
        if phase not in ("PROPOSAL", "CANDIDATE", "VERIFICATION", "TRAINING",
                         "EVALUATION", "CONFIRMATION", "PROMOTION"):
            raise error
        gate = {"PROPOSAL": "G1", "CANDIDATE": "G1", "VERIFICATION": "G2",
                "CONFIRMATION": "G4", "PROMOTION": "G4"}.get(phase, "G4" if r["trials"] else "G3")
        if self.runtime and phase in ("TRAINING", "EVALUATION"):
            gate = "G3"
        reason = str(error)[:400] or type(error).__name__
        if not isinstance(error, V.GateError):
            kind = V.classify(gate, reason)
            if reason.startswith(("API_FAILURE", "INVALID_RESPONSE")):
                kind = reason.split()[0]
            if "budget exhausted" in reason:
                kind = V.RESOURCE
            if isinstance(error, (OSError, subprocess.SubprocessError, ProviderUnavailable)):
                kind = V.INFRA
            if any(word in reason for word in ("integrity", "source changed", "checkpoint changed",
                                                "spec changed", "incomparable", "forbidden")):
                gate, kind = "G0", V.PROTOCOL
            error = V.GateError(gate, phase.lower(), kind, reason)
        if r["job"] and error.kind != V.PROTOCOL:
            self.state.update(status="PAUSED", reason="unresolved job, resume to reconcile")
            self.db.save(self.state, r, "pending_receipt", diagnostic=reason)
            raise error
        if r["job"]:
            self.budget.settle(r, r["job"]["limit"])
            r["attempts"].append(dict(r["job"], status="INVALIDATED", estimated=True,
                                      seconds=r["job"]["limit"]))
            r["job"] = None
        report = r["verification"][error.gate]
        if error.key not in ("verification_batch", "confirmation_required") or (
                report["status"] != V.NV):
            V.check(r, error.gate, error.key, V.FAIL, reason)
        report["failure_type"] = error.kind
        if self.runtime and phase == "VERIFICATION" and error.gate in ("G1", "G2"):
            from .egress import probe_diagnostic
            report["diagnostic"] = probe_diagnostic(error.gate, error.key, error.kind)
        feedback.record_failure(self.task, r, self.db.history()[:-1], error)
        r.update(failure_type=error.kind, failed_stage=phase, reason=reason)
        if error.kind == V.PROTOCOL:
            self.state["reason"] = "protocol violation"
            r["security_event"] = dict(check=error.key, detail=reason)
        elif error.kind in (V.PERFORMANCE, "DUPLICATE_EXPERIMENT"):
            r.update(execution_status="SUCCESS" if r["trials"] else "SKIPPED",
                     promotion_status="REJECTED")
            self.transition(r, "REJECTED")
            return
        elif (error.kind in (V.EXECUTION, V.SEMANTIC) and r["iteration"]
              and (not actions.enabled(self.state) or self.workspace.policy.level=="L2"
                   and r.get("submission") and not r.get("git_commit"))
              and not (self.workspace.generated and r.get("proposal_sha256"))
              and not self.workspace.sampling
              and phase in ("PROPOSAL", "CANDIDATE", "VERIFICATION")
              and not self.state["reason"] and self.budget.remaining()["calls"] >= 2):
            if (r["repairs"] < self.task.max_repairs and (self.workspace.policy.level == "L0" or
                    (self.workspace.policy.level == "L2" and r.get("hypothesis_id")))):
                r.setdefault("repair_history", []).append({k: r.get(k) for k in (
                    "change", "hypothesis", "structured_proposal", "git_commit", "code_diff", "source",
                    "verification", "reason", "failure_type", "patch", "patch_hash", "hypothesis_id")})
                if self.workspace.policy.level == "L2":
                    r.pop("patch", None)
                    r.pop("patch_hash", None)
                    r["change"] = dict(r["structured_proposal"]["change"])
                r.update(repairs=r["repairs"] + 1, repair_reason=f"{error.kind}: {error.key}",
                         verification=V.reports(r["experiment_id"]))
                for field in ("failure_type", "failed_stage", "reason", "source", "manifest"):
                    r.pop(field, None)
                r.update(changed_files=[], git_commit=None, code_diff="")
                if phase == "PROPOSAL":
                    self.db.save(self.state, r, "retry", reason=reason)
                else:
                    self.transition(r, "PROPOSAL")
                return
            self.state["reason"] = "repair budget exhausted"
        if "budget" in reason or (error.kind == V.INFRA and "campaign" not in self.state):
            self.state["reason"] = self.state["reason"] or reason
        rejected = self.workspace.policy.level != "L0" and r["iteration"]
        r.update(execution_status="FAILED", promotion_status="REJECTED" if rejected else "FAILED")
        self.transition(r, "FAILED")


class Harness:
    def __init__(self, root: Path):
        self.root = root.resolve()
        self.pause_flag = self.root / "pause.request"
        self.lock = FileLock(self.root.parent / ".runner.lock", timeout=0)

    @classmethod
    def initialize(cls, base: Path, t: TaskSpec, *, study: Record | None = None,
                   config: campaign.CampaignSpec | None = None, replies: list | None = None) -> Harness:
        root = (base / t.campaign_id).resolve()
        v15 = (study or {}).get("comparison", {}).get("protocol") == "p7-v15"
        if _runtime(t, (study or {}).get("comparison")):
            require(config and config.stage == "BENCHMARK" and replies is None,
                    "DeepSeek requires a frozen benchmark without scripted replies")
        if t.mutation_mode == sampling.VERSION:
            from .p7_integrity import sampling_task
            require(config and (v15 or config.stage=="OFFLINE"), "sampling requires a P7 campaign")
            sampling_task(t, benchmark=(root, study, config, replies) if v15 else None)
        elif v15:
            from .v15 import authorize
            authorize(root, t, study, config, replies)
        if t.provider == "offline_reply":
            required = {"plan_enhanced", "reflect_enhanced"}
            optional = set()
            if config and config.literature and config.literature.get("mode") in ("live","snapshot","replay"):
                optional = {"source_query_enhanced", "source_read_enhanced"}
            if config and config.actions is not None:
                required = {"actions", "reflect_enhanced"}
                optional = {"learn_skill_enhanced"} if config.skill_mode=="LEARNED_V1" else set()
            require(config and (config.stage == "OFFLINE" or v15) and (config.skill_mode == "STATIC"
                    or config.actions is not None and config.skill_mode=="LEARNED_V1")
                    and t.context_mode == "ENHANCED_CONTEXT" and t.adapter == "torch"
                    and t.training_config.get("device") == "cpu" and (not study or v15)
                    and isinstance(replies, list) and 0 < len(replies) <= t.max_iterations
                    and all(isinstance(x, dict) and required <= set(x) <= required | optional
                            and size(x) <= 16384 for x in replies), "invalid offline replies")
        if t.mutation_mode == scoring.VERSION:
            require(t.provider == "offline_reply" or v15, "BPR generation requires offline replies")
        require(t.provider!="local_policy" or (study and study.get("comparison") and config
                and config.stage=="BENCHMARK"),"local policy requires a study")
        mode = (config.actions or {}).get("diagnostics") if config else None
        if mode is not None or (t.collect_diagnostics and t.protocol.get("ranking")=="full-unseen-train-catalog"):
            from .observations import validate_task
            validate_task(t, mode)
        workspace = Workspace(root, t)
        adapter_for(t, workspace).check()
        inputs = t.inputs()
        env = environment()
        contract = dump([inputs, asdict(t), env])
        state = dict(status="CREATED", champion=None, baseline=None, active=None, iterations=0, study=study,
                     calls=0, seconds=0.0, reason=None, inputs=inputs, environment=env,
                     train_bytes=Path(t.dataset_path).stat().st_size if t.adapter == "torch" else None,
                     original=workspace.manifest(Path(t.source_dir)),
                     protocol_hash=hashlib.sha256(contract.encode()).hexdigest())
        policy = MutationPolicy.parse(t)
        if t.provider == "offline_reply":
            state["replies"] = replies
        if policy.level == "L2":
            from . import sandbox
            state["isolation_proof"] = sandbox.check()
        root.mkdir(parents=True, exist_ok=False)
        if policy.level != "L0":
            write(root / "mutation_policy.json", dump(asdict(policy)))
        if t.collect_diagnostics and t.adapter == "torch" and mode != P7_VERSION:
            profile, groups = DatasetProfiler().profile(Path(t.dataset_path), t.protocol)
            require(profile["dataset_hash"] == inputs[t.dataset_path], "dataset changed")
            state["profile_files"] = {}
            for name, value in (("dataset_profile.json", profile), ("dataset_groups.json", groups)):
                write(root / name, dump(value))
                state["profile_files"][name] = fingerprint(root / name)
        db = Store(root, create=True)
        try:
            if (root.parent / "knowledge.sqlite3").exists():
                if config is None:
                    Memory(root.parent, db.db)
            if config is not None:
                campaign.initialize(root,db,t,state,config)
            if (root.parent / "knowledge.sqlite3").exists():
                require(not db.db.execute("SELECT 1 FROM mem.episodes WHERE campaign=?",
                                          (t.campaign_id,)).fetchone(), "campaign ID already archived")
            db.initialize(asdict(t), state)
            write(root / "task.resolved.json", dump(asdict(t)))
            write(root / "environment.json", dump(env))
        finally:
            db.db.close()
        return cls(root)

    def pause(self) -> None:
        require((self.root / "harness.sqlite3").is_file(), "unknown campaign")
        self.pause_flag.touch()
        try:
            with self.lock:
                db = Store(self.root)
                try:
                    _, s = db.load()
                    if s["status"] not in ("COMPLETED", "FAILED"):
                        s["status"] = "PAUSED"
                        if "campaign" in s:
                            s["interventions"].append(dict(action="pause",iteration=s["iterations"]))
                        db.save(s, None, "paused")
                finally:
                    db.db.close()
        except TimeoutError:
            pass  # runner polls the durable request at phase boundaries

    def run(self, command: str, count: int = 1, *, authorize_sources=False, source_transport=None) -> Record:
        require(command in ("baseline", "run", "resume") and type(count) is int and count > 0,
                "invalid run request")
        with self.lock:
            db = Store(self.root)
            try:
                manager = ExperimentManager(self.root, db)
                s = manager.state
                if s.get("campaign", {}).get("literature", {}).get("mode") == "live":
                    if authorize_sources is True:
                        manager.source_transport = source_http.https
                        manager.source_origin = "live"
                    elif source_transport is not None and source_transport is not source_http.https:
                        manager.source_transport = source_transport
                    if command != "baseline" and s["status"] not in ("COMPLETED", "FAILED"):
                        require(manager.source_transport is not None and not s.get("study"),
                                "live not authorized")
                if "campaign" in s:
                    if not manager.runtime:
                        campaign.check(manager)
                    if s["campaign"]["stage"]=="BENCHMARK" and (s["status"] not in ("COMPLETED","FAILED")
                            or s["study"]["comparison"].get("protocol")=="p7-v15"):
                        from .study_runner import load
                        from .skills import digest as study_digest
                        base=next((path for path in self.root.parents if (path/"batch.json").is_file()),None)
                        require(base and not (base/"sealed.json").exists(), "inactive study batch")
                        spec, _ = load(base)
                        require(study_digest(spec) == s["study"]["batch"], "inactive study batch")
                        if manager.runtime:
                            require(spec.get("runtime") == manager.runtime, "study runtime drift")
                    if manager.runtime:
                        try:
                            campaign.check(manager)
                        except campaign.Pause:
                            export(self.root, manager.task, s, db.history())
                            return s
                if s["status"] in ("COMPLETED", "FAILED"):
                    export(self.root, manager.task, s, db.history())
                    return s
                if (manager.task.provider == "openai_compatible" and
                        ((command == "run" and s["baseline"] and not manager.budget.exhausted())
                         or (command == "resume" and s["active"]))):
                    current = settings()
                    require(s.get("llm", current) == current,
                            "provider model, endpoint, prompt or pricing changed. Use a new campaign")
                    s.pop("provider_error", None)
                if command == "resume":
                    if "campaign" in s:
                        s["interventions"].append(dict(action="resume",iteration=s["active"]))
                    self.pause_flag.unlink(missing_ok=True)
                    if s["status"] == "PAUSED" and s["active"] is None:
                        s["status"] = "READY" if s["baseline"] else "CREATED"
                        db.save(s, None, "resumed")
                    count = int(s["active"] is not None)
                else:
                    require(s["active"] is None and s["status"] != "PAUSED", "use resume first")
                    require((command == "baseline") == (s["baseline"] is None),
                            "run baseline exactly once before candidates")
                    if command == "baseline":
                        count = 1
                require(s["environment"] == environment(), "environment or harness changed")
                for _ in range(count):
                    if s["active"] is None:
                        if "campaign" in s:
                            reason = campaign.exhausted(s, db.history(), reserve=command != "baseline")
                            if not reason and manager._cycle() and s["iterations"] >= 3:
                                from . import live_cycle
                                if not live_cycle.available(db.history()):
                                    if manager._study_due():
                                        # Even without R4, require the same published boundary as create().
                                        live_cycle.verify(self.root.parent, self.root, manager.task,
                                                          manager.comparison, spec, s)
                                    s.update(status="COMPLETED", reason="SEARCH_SPACE_EXHAUSTED",
                                             ended_at=time.time())
                                    db.save(s, None, "search_space_exhausted")
                                    export(self.root, manager.task, s, db.history())
                                    break
                            if reason:
                                s.update(status="COMPLETED",reason=reason)
                                db.save(s,None,"budget_stop")
                                export(self.root, manager.task, s, db.history())
                                break
                        if command != "baseline" and manager.budget.exhausted():
                            break
                        r = manager.create(command == "baseline")
                    else:
                        r = db.get(s["active"])
                        manager.check_reservation(r)
                        s.update(status="RUNNING" if s["active"] else "BASELINE")
                        if s["reason"] == "unresolved job, resume to reconcile":
                            s["reason"] = None
                        db.save(s, r, "resumed")
                    while r["phase"] != "COMPLETED":
                        if self.pause_flag.exists():
                            s["status"] = "PAUSED"
                            if "campaign" in s:
                                s["interventions"].append(dict(action="pause",iteration=s["iterations"]))
                            db.save(s, r, "paused")
                            return s
                        try:
                            manager.advance(r)
                        except campaign.Pause:
                            export(self.root, manager.task, s, db.history())
                            return s
                        except (OSError, ValueError, RuntimeError, KeyError, TypeError,
                                AttributeError, SyntaxError, subprocess.SubprocessError) as exc:
                            manager.handle_error(r, exc)
                    export(self.root, manager.task, s, db.history())
                    if s["status"] != "READY":
                        break
                return s
            finally:
                db.db.close()
