"""Bounded, single-lineage research runs. SQLite owns all decisions and call reservations."""
from __future__ import annotations

from collections import Counter
from dataclasses import asdict, dataclass
import json
import time

from .agent import ProviderUnavailable
from .llm import settings
from .memory import Memory, scope_of
from .mutation import VARIANTS
from .schemas import TaskSpec, Record, dump, number, require, write
from .skills import digest

VERSION = "p6.4-v6"


@dataclass(frozen=True)
class FidelityObservation:
    fidelity_level: str = "FULL_VALIDATION"
    proxy_metric: str | None = None
    proxy_cost: float | None = None
    proxy_prediction: float | None = None
    full_evaluation_result: float | None = None
    calibration_status: str = "DISABLED"


@dataclass(frozen=True)
class CampaignSpec:
    research_objective: str
    max_wall_seconds: int
    stage: str = "OFFLINE"
    max_api_tokens_if_supported: int | None = None
    max_api_estimated_cost: float | None = None
    max_consecutive_failures: int = 3
    stagnation_patience: int = 3
    max_uninformative: int = 3
    max_invalid: int = 2
    api_retries: int = 1
    invalid_retries: int = 1
    skill_mode: str = "RULE_DISTILL"
    activation_boundaries: tuple[int, ...] = ()
    study_budget: int = 0
    predecessor: str | None = None
    retrieval: Record | None = None
    literature: Record | None = None
    actions: Record | None = None

    def resolve(self, task: TaskSpec, state: Record, snapshot: list) -> Record:
        require(self.stage in ("OFFLINE", "PREFLIGHT", "PILOT", "FULL", "BENCHMARK"), "invalid stage")
        require(self.research_objective.strip() and self.skill_mode in
                ("STATIC", "RULE_DISTILL", "LLM_DISTILL", "VALIDATED_EVOLUTION", "LEARNED_V1"), "invalid campaign")
        if self.skill_mode == "LEARNED_V1":
            require(task.context_mode == "ENHANCED_CONTEXT" and
                    (state.get("study") or {}).get("comparison", {}).get("memory", True),
                    "learned skills require visible evidence")
        for limit in (self.max_wall_seconds, self.max_consecutive_failures, self.max_uninformative,
                      self.max_invalid, self.stagnation_patience):
            require(type(limit) is int and limit > 0, "positive campaign limits required")
        for limit in (self.invalid_retries, self.api_retries, self.study_budget):
            require(type(limit) is int and 0 <= limit <= 100, "invalid retry/study budget")
        for limit in (self.max_api_tokens_if_supported, self.max_api_estimated_cost):
            require(limit is None or number(limit) and limit > 0, "invalid API limits")
        if self.skill_mode == "VALIDATED_EVOLUTION":
            require(self.study_budget and self.activation_boundaries and
                    all(1 < i <= task.max_iterations for i in self.activation_boundaries),
                    "independent study budget and boundaries required")
        else:
            require(not self.activation_boundaries and not self.study_budget, "frozen skills required")
        if self.stage!="BENCHMARK":
            require((self.stage == "OFFLINE") == (task.provider in ("mock", "offline_reply")), "provider/stage mismatch")
        provider = settings() if task.provider=="openai_compatible" else dict(model=task.provider)
        if task.provider == "deepseek":
            from .live_budget import design
            arm = (state.get("study") or {}).get("comparison") or {}
            runtime = arm.get("runtime") or {}
            require(self.stage == "BENCHMARK" and arm.get("protocol") == "p7-v15" and
                    runtime.get("version") == "p201-a" and runtime["budget"] == design(
                         runtime["unit"], runtime.get("research_space"), runtime.get("memory_condition")) and
                    self.api_retries == self.invalid_retries == 0, "frozen DeepSeek budget required")
            limit = runtime["budget"]["roles"][arm["role"]]
            require(task.max_iterations == limit["rounds"] and task.llm_call_budget == limit["calls"] and
                    task.gpu_budget["campaign_seconds"] == limit["cpu_seconds"] and
                    self.max_wall_seconds == limit["wall_seconds"] and self.max_api_estimated_cost is None and
                    self.max_api_tokens_if_supported in (None, limit["tokens"]), "unexpected DeepSeek limits")
            provider = runtime["provider"]
        require(self.max_api_estimated_cost is None or provider.get("usd_per_million"),
                "local cost cap requires explicit provider prices")
        return dict(**asdict(self), campaign_id=task.campaign_id, backbone=task.backbone_name,
            dataset=task.dataset_name, initial_commit="baseline:git_commit",
            initial_checkpoint="baseline:trials", initial_source=digest(state["original"]),
            provider_fingerprint=digest(provider), prompt_version=VERSION,
            mutation_policy=task.mutation_policy or dict(level="L0"),
            diagnostic_policy=dict(collect=task.collect_diagnostics, context=task.context_mode),
            memory_policy=dict(bytes=task.memory_context_bytes, prompt_bytes=task.context_bytes),
            skill_policy=dict(mode=self.skill_mode, active_snapshot=snapshot),
            verification_policy=dict(gates=["G0","G1","G2","G3","G4"], proxy="DISABLED"),
            promotion_policy=dict(primary=task.primary_metric, direction=task.metric_direction,
                                  min_delta=task.min_delta, wins=task.min_seed_wins),
            evaluation_protocol=task.protocol, random_seeds=task.random_seeds,
            max_iterations=task.max_iterations, max_api_calls=task.llm_call_budget,
            max_gpu_seconds=task.gpu_budget["campaign_seconds"], max_repair_attempts=task.max_repairs,
            skill_distill_interval=task.distill_interval, task_fingerprint=state["protocol_hash"],
            accounting=("receipt-based CNY estimates; no provider account cap" if task.provider == "deepseek"
                        else "local estimates, no provider account cap"), evaluation="validation only")


def initialize(root, db, task, state, config):
    if config.retrieval is not None:
        from .retrieval import policy
        policy(config.retrieval)
        require(task.context_mode == "ENHANCED_CONTEXT", "retrieval requires enhanced context")
        require(config.skill_mode not in ("LLM_DISTILL", "LEARNED_V1") or config.retrieval["mode"] != "off",
                "off retrieval cannot send archived evidence to distillation")
    if config.stage=="BENCHMARK":
        require((state.get("study") or {}).get("comparison") and task.context_mode=="ENHANCED_CONTEXT"
                and task.mutation_policy.get("level","L0") in ("L0","L1"),"expected frozen finite study")
    elif config.stage != "OFFLINE":
        require(task.adapter=="torch" and task.mutation_policy.get("level")=="L2"
                and state.get("isolation_proof",{}).get("blocked") and task.collect_diagnostics
                and task.protocol["split"]=="validation" and len(task.random_seeds)>=2,
                "autonomous research prerequisites missing")
        expected = {"PREFLIGHT":1,"PILOT":5}
        require(task.max_iterations==expected.get(config.stage,task.max_iterations)
                and (config.stage!="FULL" or 10<=task.max_iterations<=20),"invalid stage length")
        if config.stage != "PREFLIGHT":
            from .storage import Store
            require(config.predecessor and config.predecessor.isidentifier(), "required previous campaign")
            previous = Store(root.parent/config.predecessor)
            try:
                old, prior = previous.load()
                history = previous.history()
                stage = "PREFLIGHT" if config.stage=="PILOT" else "PILOT"
                require(prior["campaign"]["stage"]==stage and prior["status"]=="COMPLETED"
                        and old.protocol==task.protocol and old.training_config==task.training_config
                        and prior["environment"]==state["environment"] and prior["original"]==state["original"]
                        and prior["inputs"]==state["inputs"] and prior["campaign"]["provider_fingerprint"]==digest(settings())
                        and old.mutation_policy==task.mutation_policy and old.random_seeds==task.random_seeds
                        and old.primary_metric==task.primary_metric and old.min_delta==task.min_delta
                        and old.min_seed_wins==task.min_seed_wins and len(history)==expected[stage]+1,
                        "incomplete or incompatible upstream acceptance")
                for r in history[1:]:
                    require(r["phase"]=="COMPLETED" and r["trials"] and r.get("structured_reflection")
                            and r.get("diagnostics") and r.get("new_memory_items")
                            and r.get("failure_type") in (None,"PERFORMANCE_FAILURE")
                            and {"plan_architecture","generate_patch","reflect_enhanced"} <=
                                {c["operation"] for c in r["llm_calls"] if c["status"]=="OK"}
                            and {"train","verify","evaluate"} <= {x["stage"] for x in r["isolation"] if x["blocked"]},
                            "upstream autonomous loop not accepted")
                if stage=="PILOT":
                    require(history[-1].get("skill_event") and any(e["action"]=="resume"
                            for e in prior["interventions"]), "pilot distillation/recovery missing")
            finally:
                previous.db.close()
    memory = Memory(root.parent, db.db)
    snapshot = [memory.skills.advice(x) for x in memory.skills.list(scope_of(task, state), "ACTIVE")]
    if config.stage=="BENCHMARK":
        snapshot=state["study"]["skills"]
    spec = config.resolve(task, state, snapshot)
    if config.literature is None:
        spec.pop("literature")
    else:
        from .sources import policy
        spec["literature"] = policy(config.literature, study=bool(state.get("study")))
        if spec["literature"]["mode"] not in ("off", "local"):
            require(task.context_mode == "ENHANCED_CONTEXT", "source tools require enhanced context")
    if config.retrieval is None:
        spec.pop("retrieval")
    else:
        from .embedding import BGE
        from .retrieval import policy
        spec["retrieval"] = policy(config.retrieval)
        spec["memory_policy"]["encoder_sha256"] = BGE.fingerprint
    if task.provider == "offline_reply":
        spec.update(replies_sha256=digest(state["replies"]), mutation_mode=task.mutation_mode)
    if config.actions is None:
        spec.pop("actions")
    else:
        from .actions import configure
        configure(spec, state, task)
        if not spec["actions"]["skills"]:
            snapshot = []
            spec["skill_policy"]["active_snapshot"] = []
    if config.stage=="BENCHMARK":
        from .ablation import PROMPT
        spec.update(comparison_hash=digest(state["study"]),prompt_version=PROMPT)
        if state["study"]["comparison"].get("protocol")=="p7-v15":
            spec.update(prompt_version="p7-v15/"+task.mutation_mode,mutation_mode=task.mutation_mode)
    state.update(campaign=spec, campaign_hash=digest(spec), skill_snapshot=snapshot,
                 started_at=time.time(), counters={}, interventions=[], used_studies=[])
    write(root/"campaign_spec.json", dump(spec))


def check(manager):
    s = manager.state
    spec = s["campaign"]
    if manager.task.provider == "offline_reply":
        require(spec["replies_sha256"] == digest(s["replies"]), "offline replies changed")
    require(digest(spec) == s["campaign_hash"] == digest(json.loads(
        (manager.root/"campaign_spec.json").read_text(encoding="utf-8"))), "campaign spec changed")
    if spec["stage"]=="BENCHMARK":
        require(spec["comparison_hash"]==digest(s["study"]), "study policy changed")
    if manager.task.provider == "openai_compatible":
        require(digest(settings()) == spec["provider_fingerprint"], "provider fingerprint changed")
    if manager.task.provider == "deepseek":
        from . import live_budget
        require(spec["stage"] == "BENCHMARK" and
                digest(s["study"]["comparison"]["runtime"]["provider"]) == spec["provider_fingerprint"],
                "changed DeepSeek provider")
        live_budget.check(manager)


def wall(state):
    deadline = state["started_at"] + state["campaign"]["max_wall_seconds"]
    return max(0, min(deadline, state.get("main_deadline", deadline)) - time.time())


def accounting(rows):
    calls = [c for r in rows for c in r.get("llm_calls", [])]
    if calls and calls[0].get("currency") == "CNY":
        from .live_budget import totals
        bill = totals(calls)
        return dict(calls=len(calls), tokens=bill["known_tokens"], currency="CNY", cny=bill, estimated_usd=None,
                    missing_tokens=bill["reserved_calls"], missing_cost=bill["reserved_calls"])
    return dict(calls=len(calls), tokens=sum((c.get("input_tokens") or 0) +
                (c.get("output_tokens") or 0) for c in calls),
                estimated_usd=(None if any(c.get("estimated_usd") is None for c in calls) else
                               sum(c["estimated_usd"] for c in calls)),
                missing_tokens=sum(None in (c.get("input_tokens"), c.get("output_tokens")) for c in calls),
                missing_cost=sum(c.get("estimated_usd") is None for c in calls))


# The compact profile bounds the entire serialized request, not a truncated view.
# The gateway must also enforce the exact token and price limits independently.
WINDOW = "compact-v1"
BODY_LIMIT = 12000
INPUT_LIMIT = BODY_LIMIT + 1024


def input_reservation(spec):
    if (spec.get("actions") or {}).get("window") == WINDOW:
        return INPUT_LIMIT
    return spec["memory_policy"]["prompt_bytes"] + 8192


def exhausted(s, rows, *, reserve=False):
    spec = s["campaign"]
    if not wall(s):
        return "MAX_WALL_SECONDS"
    arm = (s.get("study") or {}).get("comparison") or {}
    if (arm.get("runtime") or {}).get("version") == "p201-a":
        from . import live_budget
        return live_budget.exhausted(s, rows, reserve)
    if s["calls"] >= spec["max_api_calls"]:
        return "MAX_API_CALLS"
    usage = accounting(rows)
    # Input bytes plus instruction/framing allowance and 2048 completion tokens.
    inp = input_reservation(spec)
    cap = spec["max_api_tokens_if_supported"]
    if cap and (usage["missing_tokens"] or usage["tokens"] + (inp+2048 if reserve else 1) > cap):
        return "TOKEN_BUDGET_OR_UNKNOWN_USAGE"
    cap = spec["max_api_estimated_cost"]
    if cap:
        rates = settings()["usd_per_million"]
        estimate = (inp*rates["input"] + 2048*rates["output"])/1e6
        if usage["missing_cost"] or usage["estimated_usd"] >= cap or (
                reserve and usage["estimated_usd"] + estimate > cap):
            return "COST_BUDGET_OR_UNKNOWN_USAGE"


class Pause(Exception):
    pass


def call_key(row, op):
    key = f"{row['phase']}/{row['repairs']}/{op}"
    if row.get("parent_method_sha256"):
        key += "/"+row["parent_method_sha256"]+"/"+row["parent_commit"]
    return key + "/" + row["actions"][-1]["id"] if op == "research_action_enhanced" else key


def invoke(manager, row, op, action):
    s = manager.state
    if manager.task.provider == "deepseek":
        from . import live_budget
        require(s.get("campaign", {}).get("stage") == "BENCHMARK", "DeepSeek requires a frozen study")
        return live_budget.invoke(manager, row, op, action)
    if "campaign" not in s:
        manager.charge_call(row, op)
        return action()
    spec, db = s["campaign"], manager.db
    if manager.task.provider=="local_policy" and spec.get("actions"):
        manager.agent.provider.draw=row["iteration"]-1
    if manager.task.provider=="local_policy" and op != "learn_skill_enhanced" and not spec.get("actions"):
        manager.agent.provider.draw=row["iteration"]-1
        row.setdefault("local_operations",[]).append(op)
        return action()
    key = call_key(row, op)
    cached = row.get("operation_results", {})
    if key in cached:
        return cached[key]
    entries = row.setdefault("llm_calls", [])
    previous = [c for c in entries if c.get("key") == key]
    if previous and spec.get("actions") and previous[-1]["status"] in (
            "PENDING", "UNKNOWN_AFTER_INTERRUPT", "NETWORK_ERROR"):
        from .actions import pause
        previous[-1]["status"] = "UNKNOWN_AFTER_INTERRUPT"
        pause(manager, row)
    if previous and previous[-1]["status"] == "PENDING":
        previous[-1]["status"] = "UNKNOWN_AFTER_INTERRUPT"
        db.save(s, row, "unresolved_api_reservation")
        # No automatic duplicate submission when the remote outcome is unknown.
        raise RuntimeError("API_FAILURE unknown remote outcome")
    if previous and previous[-1]["status"] == "UNKNOWN_AFTER_INTERRUPT":
        raise RuntimeError("API_FAILURE unknown remote outcome")
    if previous and previous[-1]["status"] in ("INVALID_RESPONSE", "NETWORK_ERROR", "HTTP_ERROR"):
        last = previous[-1]
        code = last.get("http_status")
        invalid = last["status"]=="INVALID_RESPONSE"
        if code not in (401,403) and len(previous)>spec["invalid_retries" if invalid else "api_retries"]:
            raise RuntimeError(("INVALID_RESPONSE" if invalid else "API_FAILURE")+" retries exhausted")
    while True:
        reason = exhausted(s, db.history(), reserve=True)
        if reason:
            s["reason"] = reason
            raise RuntimeError("campaign budget exhausted")
        manager.charge_call(row, op)
        call = entries[-1]
        try:
            value = action()
            if call.get("window") == WINDOW and (
                    call.get("input_tokens") is None or call.get("output_tokens") is None or
                    call.get("estimated_usd") is None or call["input_tokens"] > INPUT_LIMIT or
                    call["output_tokens"] > 2048 or call.get("reported_model") != call["model"]):
                from .actions import pause
                call["status"] = "UNKNOWN_AFTER_INTERRUPT"
                pause(manager, row)
        except ProviderUnavailable as exc:
            code = call.get("http_status")
            call["classification"] = "API_FAILURE"
            if call["status"] == "PENDING":
                call["status"] = "NETWORK_ERROR"
            if spec.get("actions") and code is None:
                from .actions import pause
                pause(manager, row)
            if code in (401, 403):
                s.update(status="PAUSED", provider_error="API_FAILURE authentication")
                db.save(s, row, "authentication_pause")
                raise Pause from exc
            transient = code is None or code in (408,429) or code >= 500
            if not transient or len(previous) >= spec["api_retries"]:
                raise RuntimeError("API_FAILURE retries exhausted") from exc
        except (ValueError, RuntimeError, KeyError, TypeError, AttributeError) as exc:
            if "forbidden" in str(exc) or "secret" in str(exc):
                raise
            if call.get("window") == WINDOW and call.get("sent") is False:
                s["reason"] = "REQUEST_WINDOW_EXCEEDED"
                raise RuntimeError("compact request blocked before transport") from exc
            call.update(classification="INVALID_RESPONSE", status="INVALID_RESPONSE")
            if len(previous) >= spec["invalid_retries"]:
                raise RuntimeError("INVALID_RESPONSE retries exhausted") from exc
        else:
            if call["status"] == "PENDING":
                call["status"] = "LOCAL"
            row.setdefault("operation_results", {})[key] = value
            db.save(s, row, "operation_result", operation=op)
            return value
        db.save(s, row, "operation_retry", operation=op)
        previous.append(call)


def boundary(manager, iteration):
    s = manager.state
    spec = s["campaign"]
    benchmark = (spec["stage"]=="BENCHMARK" and spec["skill_mode"]!="STATIC"
                 and iteration==spec["skill_distill_interval"]+1)
    if (s.get("study") or {}).get("comparison", {}).get("runtime", {}).get("research_space"):
        from .learned import cutoff
        benchmark = (spec["stage"] == "BENCHMARK" and spec["skill_mode"] == "LEARNED_V1"
                     and iteration == cutoff(manager.db.history()) + 1)
    if not benchmark and iteration not in spec["activation_boundaries"]:
        return
    library = manager.memory.skills
    scope = scope_of(manager.task, s)
    old = {a["skill_id"]: a for a in s["skill_snapshot"]}
    for skill in library.list(scope, "ACTIVE"):
        if skill.get("strategy") == "LEARNED_V1" and skill["group"] != (s.get("study") or {}).get("batch"):
            continue
        studies = skill["validation_ids"]
        if not studies or len(s["used_studies"]) >= (1 if benchmark else spec["study_budget"]):
            continue
        if old.get(skill["skill_id"], {}).get("version", 0) >= skill["version"]:
            continue
        report = manager.db.db.execute("SELECT report FROM mem.studies WHERE id=? AND skill=? AND version=?",
                (studies[-1],skill["skill_id"],skill["version"])).fetchone()
        if report and json.loads(report[0])["decision"] == "VALIDATED":
            if manager.task.provider == "deepseek":
                arm = s["study"]["comparison"]
                runtime = arm["runtime"]
                require(arm["role"] == "main" and runtime["unit"] == "LIVE-C" and benchmark and
                        skill.get("strategy") == "LEARNED_V1" and skill.get("runtime_sha256") == digest(runtime)
                        and skill["synthetic"] is (not runtime["live"]) and skill["iteration"] == iteration - 1 and
                        skill["campaign"] == manager.task.campaign_id, "unauthorized skill snapshot")
                library._runtime_study(skill, json.loads(report[0]), "PUBLISHED")
            old[skill["skill_id"]] = library.advice(skill)
            s["used_studies"].append(studies[-1])
    s["skill_snapshot"] = list(old.values())


def review(manager, row):
    s = manager.state
    spec, counters = s["campaign"], s["counters"]
    if row["iteration"] == 0:
        if s["baseline"]:
            s["initial"] = dict(initial_commit=row["git_commit"],
                initial_checkpoint=[trial["checkpoint_hash"] for trial in row["trials"]])
        return
    kind = row.get("failure_type")
    counters["stagnant"] = 0 if row["promotion_status"] == "PROMOTED" else counters.get("stagnant",0)+1
    for name, flag, limit in (
        ("infrastructure", kind in ("API_FAILURE","INFRASTRUCTURE_FAILURE"), spec["max_consecutive_failures"]),
        ("invalid", kind == "INVALID_RESPONSE", spec["max_invalid"]),
        ("failures", bool(kind and kind not in ("PERFORMANCE_FAILURE", "DUPLICATE_EXPERIMENT")), spec["max_consecutive_failures"]),
        ("uninformative", not row["trials"], spec["max_uninformative"])):
        counters[name] = counters.get(name,0)+1 if flag else 0
        if counters[name] >= limit:
            s["reason"] = s["reason"] or "CONSECUTIVE_" + name.upper()
    rows = manager.db.history()[1:-1] + [row]
    if counters["stagnant"] >= spec["stagnation_patience"]:
        window = rows[-spec["stagnation_patience"]:]
        counts = Counter(r.get("change",{}).get("variable") for r in window)
        policy = manager.workspace.policy
        s["review"] = dict(component_counts={str(k):v for k,v in counts.items()},
            alternative_authorized_components=[k for k in policy.components if k not in counts],
            exact_repeats=sum(r.get("novelty",{}).get("status")=="EXACT" for r in window),
            recent_failures=[r.get("failure_type") for r in window],
            unmeasured_calls=sum(r["provider_calls"] for r in window if not r["trials"]),
            diagnostics=[dict(id=r["experiment_id"], delta=r.get("delta"),
                observed_seeds=list(r.get("diagnostics",{}))) for r in window])
        if policy.level == "L1":
            seen = {(r["change"]["variable"],r["change"]["value"]) for r in rows
                    if r.get("change") and r["parent_iteration"] == s["champion"] and r["trials"]}
            if all((k,v) in seen for k in policy.components for v in VARIANTS[k]):
                s["reason"] = "SEARCH_SPACE_EXHAUSTED"
    else:
        s.pop("review", None)
    row["termination_counters"] = dict(counters)
