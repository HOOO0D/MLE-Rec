"""Harness-only budget reservations and Search/Confirm scheduling."""
from .. import actions, campaign, sampling, verification as V
from ..agent import OpenAICompatible
from ..schemas import Record, require


def charge_call(manager, r: Record, operation: str, *, settings) -> None:
    require(manager.budget.remaining()["calls"] > 0, "provider budget exhausted")
    provider = manager.agent.provider
    runtime = None
    if manager.task.provider == "deepseek":
        from .. import deepseek, live_budget
        require(isinstance(provider, deepseek.DeepSeek), "unexpected provider")
        runtime = manager.state["study"]["comparison"]["runtime"]
        receipt = provider.reserve(operation)
        live_budget.reserve(manager, r, receipt)
        r.setdefault("llm_calls", []).append(receipt)
        manager.state.setdefault("llm", runtime["provider"])
    elif isinstance(provider, OpenAICompatible):
        receipt = provider.reserve(operation)
        if (manager.state.get("campaign", {}).get("actions") or {}).get("window") == campaign.WINDOW:
            receipt.update(window=campaign.WINDOW, reserved_input=campaign.INPUT_LIMIT, reserved_output=2048)
        r.setdefault("llm_calls", []).append(receipt)
        manager.state.setdefault("llm", settings())
    manager.state["calls"] += 1
    r["provider_calls"] += 1
    if runtime:
        receipt.update(id=manager.state["calls"], key=campaign.call_key(r, operation))
    elif "campaign" in manager.state:
        if not isinstance(provider, OpenAICompatible):
            r.setdefault("llm_calls", []).append(dict(model=manager.task.provider, operation=operation,
                status="PENDING", input_tokens=None, output_tokens=None, estimated_usd=None, latency_ms=None))
        r["llm_calls"][-1].update(id=manager.state["calls"], prompt_version=campaign.VERSION,
            key=campaign.call_key(r,operation))
        if manager.task.provider == "offline_reply" or (actions.enabled(manager.state)
                and manager.task.provider in ("mock","local_policy")):
            r["llm_calls"][-1].update(input_tokens=0, output_tokens=0, estimated_usd=0,
                                       prompt_version=manager.task.mutation_mode)
        if operation == "learn_skill_enhanced":
            r["llm_calls"][-1]["prompt_version"] = "LEARNED_V1"
        if operation == actions.OP:
            r["llm_calls"][-1]["prompt_version"] = actions.VERSION
        if manager.workspace.sampling and operation in (actions.OP,"plan_enhanced"):
            r["llm_calls"][-1]["prompt_version"] = sampling.VERSION+"/"+operation
        provider.campaign_timeout = max(.01, min(45, campaign.wall(manager.state)))
    manager.db.save(manager.state, r, "provider_call", number=manager.state["calls"])
    if runtime:
        provider.campaign_timeout = min(runtime["budget"]["request_seconds"], campaign.wall(manager.state))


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
