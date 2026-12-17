"""Serial, checkpointed campaign controller. No agent-controlled transitions."""
from __future__ import annotations

import hashlib
import json
import platform
import subprocess
import sys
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
from .diagnostics import DatasetProfiler
from .novelty import novelty
from .mutation import FILE, MutationPolicy, PatchValidator, digest, registered_patch
from .llm import settings
from .memory import Memory, size
from .policy import BudgetManager, PromotionPolicy
from .reporting import export
from .schemas import Record, TaskSpec, dump, fingerprint, require, write
from .storage import EDGES, Store
from .workspace import Workspace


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


class ExperimentManager:
    def __init__(self, root: Path, db: Store):
        self.root, self.db = root, db
        self.task, self.state = db.load()
        self.memory = db.memory = Memory(root.parent, db.db)
        t = self.task
        self.workspace = Workspace(root, t)
        self.adapter = adapter_for(t, self.workspace)
        self.budget = BudgetManager(t, self.state)
        self.policy = PromotionPolicy(t)
        self.evaluator = EvaluationAdapter(t)
        self.agent = ResearchAgent(MockProvider() if t.provider == "mock" else OpenAICompatible())
        self.comparison=(self.state.get("study") or {}).get("comparison")
        if t.provider=="local_policy":
            from .ablation import LocalPolicy
            require(self.comparison,"local policy requires a comparison arm")
            self.agent=ResearchAgent(LocalPolicy(self.comparison))
        elif self.comparison:
            self.agent.provider.sampling=self.comparison["sampling"]

    def champion(self) -> Record | None:
        index = self.state["champion"]
        return self.db.get(index) if index is not None else None

    def create(self, baseline: bool) -> Record:
        s, t = self.state, self.task
        parent = self.champion()
        require(s["active"] is None and baseline == (parent is None), "invalid experiment start")
        if not baseline:
            s["iterations"] += 1
            if "campaign" in s:
                campaign.boundary(self, s["iterations"])
        i = s["iterations"]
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
        self.db.save(s, r, "created")
        return r

    def transition(self, r: Record, phase: str) -> None:
        previous = r["phase"]
        r.pop("operation_results", None)
        require(phase in EDGES[previous], f"illegal transition {previous} -> {phase}")
        r["phase"] = phase
        self.db.save(self.state, r, "transition", previous=previous)

    def charge_call(self, r: Record, operation: str) -> None:
        require(self.budget.remaining()["calls"] > 0, "provider budget exhausted")
        provider = self.agent.provider
        if isinstance(provider, OpenAICompatible):
            # Persist the reservation before the network call. The next state
            # transition commits the updated receipt even for a rejected reply.
            receipt = provider.reserve(operation)
            r.setdefault("llm_calls", []).append(receipt)
            self.state.setdefault("llm", settings())
        self.state["calls"] += 1
        r["provider_calls"] += 1
        if "campaign" in self.state:
            if not isinstance(provider, OpenAICompatible):
                r.setdefault("llm_calls", []).append(dict(model="mock", operation=operation,
                    status="PENDING", input_tokens=None, output_tokens=None, estimated_usd=None, latency_ms=None))
            r["llm_calls"][-1].update(id=self.state["calls"], prompt_version=campaign.VERSION,
                key=f"{r['phase']}/{r['repairs']}/{operation}")
            provider.campaign_timeout = max(.01, min(45, campaign.wall(self.state)))
        self.db.save(self.state, r, "provider_call", number=self.state["calls"])

    def check_inputs(self, r: Record) -> None:
        try:
            require(self.task.inputs() == self.state["inputs"], "fixed inputs changed")
            for name, sha in self.state.get("profile_files", {}).items():
                require(fingerprint(self.root / name) == sha, "dataset profile changed")
            if r.get("source"):
                self.workspace.verify(Path(r["source"]), r["manifest"])
        except (ValueError, OSError) as exc:
            raise V.GateError("G0", "integrity", V.PROTOCOL, str(exc)) from exc

    def run_job(self, r: Record, stage: str) -> None:
        gate = "G2" if stage == "verify" else ("G4" if r["trials"] else "G3")
        if gate == "G2":
            V.require_pass(r, "G0")
        else:
            V.require_pass(r, "G0", "G1", "G2")
            if gate == "G4":
                V.require_pass(r, "G3")
        self.check_inputs(r)
        if not r["job"]:
            if stage in ("evaluate", "confirm"):
                ref = r["trials"][len(r["confirmation"])] if stage == "confirm" else r
                self.adapter.load_weights(ref)
            path = self.root / r["experiment_id"] / (stage + "-" + uuid4().hex)
            r["job"] = self.budget.reserve(r, stage, str(path))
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
            if error.exists():
                info = json.loads(error.read_text(encoding="utf-8"))
                detail += f" {info['type']}: {info['message']}"
            raise V.GateError(gate, stage, V.classify(gate, detail), detail)
        self.check_inputs(r)
        output = json.loads((directory / "output.json").read_text(encoding="utf-8"))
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
            if gate == "G3":
                V.preliminary(self.task, r, self.champion())
            self.transition(r, "CONFIRMATION")

    def confirm(self, r: Record) -> None:
        V.require_pass(r, "G0", "G1", "G2", "G3")
        t = self.task
        remaining = len(t.random_seeds) - len(r["trials"])
        split_jobs = len(t.random_seeds) - len(r["confirmation"]) if t.confirmation_path else 0
        available = min(self.budget.remaining()["seconds"],
                        t.gpu_budget["experiment_seconds"] - r["gpu_seconds"])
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
            V.confirmation(t, r, parent, decision)
            self.transition(r, "PROMOTION")

    def advance(self, r: Record) -> None:
        s, t, phase = self.state, self.task, r["phase"]
        parent = self.champion()
        if phase == "CREATED":
            self.transition(r, "PROPOSAL" if parent else "CANDIDATE")
        elif phase == "PROPOSAL":
            self.check_inputs(parent)
            if self.workspace.policy.level == "L2" and r.get("hypothesis_id"):
                self.transition(r, "CANDIDATE")
                return
            structure = self.adapter.structure(Path(parent["source"]))
            query = r.get("hypothesis") or parent["hypothesis"] + " " + t.task_name
            context = self.memory.retrieve(t, s, query)
            r["skills_used"] = [[x["skill_id"], x["version"]] for x in context["skills"]]
            r["memory_retrieval"] = dict(bytes=size(context), references=[
                x["id"] for x in context["experiments"]])
            if t.context_mode == "ENHANCED_CONTEXT":
                view = ResearchContext(t, self.root).build(parent, context, structure,
                    self.budget.remaining(), r.get("repair_reason"))
                if "campaign" in s:
                    view["research_objective"] = s["campaign"]["research_objective"]
                    view["stagnation_review"] = s.get("review") if not self.comparison or self.comparison["memory"] else None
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
                folder = self.root / r["experiment_id"]
                folder.mkdir(exist_ok=True)
                path = folder / f"research_context_{r['provider_calls']}.json"
                write(path, dump(view))
                r.setdefault("research_contexts", []).append(dict(file=path.name, sha256=fingerprint(path),
                                                                  bytes=size(view)))
                op = "plan_architecture" if self.workspace.policy.level != "L0" else "plan_enhanced"
                r.update(campaign.invoke(self,r,op,lambda: self.agent.propose_structured(t, view)))
                if r["proposal_status"] != "PROPOSED":
                    for name in ("change", "novelty", "numeric_settings"):
                        r.pop(name, None)
                    r.update(execution_status="SKIPPED", promotion_status="SKIPPED",
                             reason=r["plan"], hypothesis="", modification_summary="",
                             reflection="No training evidence collected.")
                    self.transition(r, "MEMORY_UPDATE")
                    return
            else:
                r.update(campaign.invoke(self,r,"plan",lambda: self.agent.propose(
                    t, parent, context, structure, self.budget.remaining(), r.get("repair_reason"))))
            r["novelty"] = novelty(r, self.db.history()[:-1])
            if self.workspace.policy.level != "L0":
                r["hypothesis_id"] = digest(r["structured_proposal"])
            self.transition(r, "CANDIDATE")
        elif phase == "CANDIDATE":
            if parent:
                change = r["change"]
                if self.workspace.policy.level != "L0":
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
            V.protocol(t, s, r, parent, self.workspace, self.budget.remaining())
            if parent and feedback.blocked(t, r, self.db.history()[:-1]):
                raise V.GateError("G1", "repeated_direction", V.PERFORMANCE,
                                  "same failed change on the same Champion and task")
            self.run_job(r, "verify")
        elif phase in ("TRAINING", "EVALUATION"):
            self.run_job(r, "train" if phase == "TRAINING" else "evaluate")
        elif phase == "CONFIRMATION":
            self.confirm(r)
        elif phase == "PROMOTION":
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
            if not r["iteration"]:
                r["reflection"] = "Baseline recorded." if s["baseline"] else "Baseline failed."
            elif r.get("failure_type") in ("API_FAILURE","INVALID_RESPONSE"):
                r["reflection"] = (f"Fallback. {r['failure_type']} during {r['failed_stage']}. "
                                   "No candidate validation evidence or agent reflection.")
            elif r.get("failed_stage") == "PROPOSAL" and r.get("failure_type") == V.INFRA:
                r["reflection"] = "Fallback. Provider unavailable before proposal."
            else:
                try:
                    context = self.memory.retrieve(t, s, r["hypothesis"], exclude=r["experiment_id"])
                    if t.context_mode == "ENHANCED_CONTEXT":
                        ref = self.db.get(r["parent_iteration"])
                        view = ResearchContext(t, self.root).build(ref, context, {},
                            self.budget.remaining(), current=r)
                        if self.comparison:
                            from .ablation import prepare_view
                            prepare_view(self,r,view)
                        if "campaign" in s and isinstance(self.agent.provider, OpenAICompatible):
                            from .context import available_ids
                            options = sorted(available_ids(view),key=lambda k:("vs-" not in k, "gates" not in k,k))
                            view["evidence_index"] = {str(i):k for i,k in enumerate(options[:10],1)}
                            while size(view)>t.context_bytes and view["retrieved_memory"]:
                                view["retrieved_memory"].popitem()
                            require(size(view)<=t.context_bytes,"reflection context exceeds byte budget")
                        folder = self.root / r["experiment_id"]
                        folder.mkdir(exist_ok=True)
                        write(folder / f"reflection_context_{r['provider_calls']}.json", dump(view))
                        r["structured_reflection"] = campaign.invoke(self,r,"reflect_enhanced",
                            lambda: self.agent.reflect_structured(view))
                        r["reflection"] = dump(r["structured_reflection"])
                    else:
                        r["reflection"] = campaign.invoke(self,r,"reflect",lambda: self.agent.reflect(r, context))
                except ProviderUnavailable:
                    if self.budget.remaining()["calls"] > 0:
                        raise
                    r["reflection"] = "Fallback. Provider unavailable and call budget exhausted."
                except (ValueError, RuntimeError, TypeError, KeyError, AttributeError) as exc:
                    if "campaign" in s:
                        r["reflection_failure"] = "API_FAILURE" if str(exc).startswith("API_FAILURE") else "INVALID_RESPONSE"
                    r["reflection"] = f"Fallback. {r['promotion_status']} · {r['reason']}"
            self.transition(r, "MEMORY_UPDATE")
        elif phase == "MEMORY_UPDATE":
            if "campaign" in s:
                distillation.prepare(self, r)
                campaign.review(self, r)
                s["reason"] = s["reason"] or campaign.exhausted(s,self.db.history())
            reason = s["reason"] or self.budget.exhausted()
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
        feedback.record_failure(self.task, r, self.db.history()[:-1], error)
        r.update(failure_type=error.kind, failed_stage=phase, reason=reason)
        if error.kind == V.PROTOCOL:
            self.state["reason"] = "protocol violation"
            r["security_event"] = dict(check=error.key, detail=reason)
        elif error.kind == V.PERFORMANCE:
            r.update(execution_status="SUCCESS" if r["trials"] else "SKIPPED",
                     promotion_status="REJECTED")
            self.transition(r, "REJECTED")
            return
        elif (error.kind in (V.EXECUTION, V.SEMANTIC) and r["iteration"]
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
                   config: campaign.CampaignSpec | None = None) -> Harness:
        root = (base / t.campaign_id).resolve()
        require(t.provider!="local_policy" or (study and study.get("comparison") and config
                and config.stage=="BENCHMARK"),"local policy requires a study")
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
        if policy.level == "L2":
            from . import sandbox
            state["isolation_proof"] = sandbox.check()
        root.mkdir(parents=True, exist_ok=False)
        if policy.level != "L0":
            write(root / "mutation_policy.json", dump(asdict(policy)))
        if t.collect_diagnostics and t.adapter == "torch":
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

    def run(self, command: str, count: int = 1) -> Record:
        require(command in ("baseline", "run", "resume") and type(count) is int and count > 0,
                "invalid run request")
        with self.lock:
            db = Store(self.root)
            try:
                manager = ExperimentManager(self.root, db)
                s = manager.state
                if "campaign" in s:
                    campaign.check(manager)
                    if s["campaign"]["stage"]=="BENCHMARK" and s["status"] not in ("COMPLETED","FAILED"):
                        from .study_runner import load
                        from .skills import digest as study_digest
                        base=next((path for path in self.root.parents if (path/"batch.json").is_file()),None)
                        require(base and not (base/"sealed.json").exists() and
                                study_digest(load(base)[0])==s["study"]["batch"],"inactive study batch")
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
