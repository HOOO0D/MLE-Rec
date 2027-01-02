"""Validate a frozen tool policy and derive the available menu."""
from __future__ import annotations

from .. import campaign, paper_evidence, sources
from ..decision.stages import STAGED, stage
from ..diagnostics import P7_VERSION
from ..memory import retrieval
from ..schemas import require
from .local import diagnostic_mode


def configure(spec, state, task, *, version):
    raw = spec["actions"]
    require(isinstance(raw, dict) and raw.get("version") == version and
            set(raw) <= {"version","steps","tools","skills","result_bytes","tokens","usd","diagnostics","window"}
            and ("diagnostics" not in raw or raw["diagnostics"]==P7_VERSION and task.collect_diagnostics)
            and task.context_mode == "ENHANCED_CONTEXT" and "retrieval" in spec,
            "actions require explicit retrieval and enhanced context")
    p = dict(steps=6, tools=4, skills=False, result_bytes=4096)
    if "diagnostics" in raw:
        p["result_bytes"] = 8192
    p.update(raw)
    require(type(p["steps"]) is int and 1 <= p["steps"] <= 12
            and type(p["tools"]) is int and 0 <= p["tools"] < p["steps"]
            and type(p["result_bytes"]) is int and 512 <= p["result_bytes"] <= 8192
            and type(p["skills"]) is bool, "invalid action limits")
    arm = (state.get("study") or {}).get("comparison")
    runtime = (arm or {}).get("runtime") or {}
    paper = (arm or {}).get("method_evidence") == paper_evidence.VERSION
    channel = spec.get("literature") or {}
    if task.provider == "deepseek" or paper or sources.is_paper(channel.get("snapshot")):
        require(task.provider == "deepseek" and runtime.get("version") == "p201-a"
                and runtime["unit"] in ("LIVE-B", "LIVE-C") and arm["protocol"] == "p7-v15"
                and p.get("diagnostics") == P7_VERSION and (p["steps"], p["tools"]) == (6, 4)
                and not {"tokens", "usd", "window"} & raw.keys(), "invalid live action scope")
        if runtime["unit"] == "LIVE-B":
            require(paper and channel["mode"] == "snapshot" and sources.is_paper(channel["snapshot"])
                    and channel["sources"] == [paper_evidence.SOURCE] and not p["skills"], "invalid paper channel")
            paper_evidence.approve(channel["snapshot"], channel["snapshot"]["sha256"], runtime["live"])
        else:
            require(not arm.get("method_evidence") and not channel, "no papers in LIVE-C")
    if "window" in p:
        require(p["window"] == campaign.WINDOW and task.provider == "openai_compatible" and
                arm and arm.get("protocol") == "p7-v15" and arm.get("method_evidence") and
                arm.get("window") == p["window"] and spec["skill_mode"] == "STATIC",
                "compact window requires a pinned Active method study")
        spec["max_api_calls"] = min(12, spec["max_api_calls"])
    if arm:
        require(not arm.get("references"), "transfer not enabled for action studies")
        p["skills"] = p["skills"] and arm["static"]
        if not arm["memory"]:
            spec["retrieval"].update(mode="off", grants={})
    if spec["retrieval"]["mode"] == "off":
        p["skills"] = False
        spec["retrieval"]["grants"] = {}
    require(spec["skill_mode"] == "STATIC" or spec["skill_mode"] == "LEARNED_V1" and p["skills"],
            "active mode forbids automatic distillation")
    require(spec.get("literature", {}).get("mode") != "local", "use explicit P11 evidence")
    if task.provider == "openai_compatible":
        for key, field in (("tokens","max_api_tokens_if_supported"),("usd","max_api_estimated_cost")):
            if key in p:
                require(type(p[key]) in (int,float) and 0 < p[key] < float("inf"),"invalid action cap")
                spec[field] = min(p[key], spec[field] or p[key])
        from ..llm import settings
        require(settings()["usd_per_million"], "active provider requires pricing")
        require(spec["max_api_tokens_if_supported"] and spec["max_api_estimated_cost"],
                "active provider requires token and cost caps")
    else:
        require(not {"tokens","usd"} & raw.keys(), "local providers have no billable tokens")
    spec.update(actions=p, invalid_retries=0, api_retries=0)


def budget(m, r):
    s = m.state
    spec = s["campaign"]
    p = spec["actions"]
    remaining = m.budget.remaining()
    remaining["seconds"] = min(remaining["seconds"],m.task.gpu_budget["experiment_seconds"]-r["gpu_seconds"])
    slots = remaining["calls"]
    if m.task.provider == "openai_compatible":
        used = campaign.accounting(m.db.history())
        if p.get("window") == campaign.WINDOW:
            slots = remaining["calls"] = min(slots, spec["max_api_calls"] - s["calls"])
        from ..llm import settings
        prices = settings()["usd_per_million"]
        inp = campaign.input_reservation(spec)
        remaining.update(tokens=spec["max_api_tokens_if_supported"]-used["tokens"],
                         usd=spec["max_api_estimated_cost"]-(used["estimated_usd"] or 0))
        cost = (inp*prices["input"]+2048*prices["output"])/1e6
        slots = min(slots, remaining["tokens"]//(inp+2048))
        if cost:
            slots = min(slots, int(remaining["usd"]//cost))
        if used["missing_cost"] or used["missing_tokens"]:
            slots = 0
    elif m.task.provider == "deepseek":
        from .. import live_budget
        slots = live_budget.slots(m, r, remaining)
    steps = r.get("actions", [])
    remaining.update(steps=p["steps"]-len(steps), tools=p["tools"]-len(steps),
                     result_bytes=p["result_bytes"], context_bytes=m.task.context_bytes,
                     decisions=min(slots-1-int(m.workspace.policy.level=="L2"),p["steps"]-len(steps)))
    if spec.get("literature",{}).get("mode") == "live":
        from ..source_http import MAX_BYTES
        remaining["http_requests"] = spec["literature"]["max_requests"]-s.get("source_meter",{}).get("requests",0)
        remaining["http_bytes"] = remaining["http_requests"]*MAX_BYTES
    return remaining


def menu(state, view, remaining):
    spec = state["campaign"]
    if stage(view) in ("acquire","assess"):
        return {stage(view): STAGED}
    tools = dict(submit="one structured proposal", abstain="{}")
    if remaining["decisions"] <= 1 or remaining["tools"] <= 0:
        return tools
    arm = (state.get("study") or {}).get("comparison") or {}
    paper = view.get("method_evidence") == paper_evidence.VERSION
    active = (arm.get("runtime") or {}).get("version") == "p201-a"
    if not active and not paper:
        tools["inspect"] = "component: one listed model file"
    tools["diagnose"] = "id: EV:champion"
    if retrieval.mode(state) != "off":
        tools["memory"] = "query: up to 512 characters"
        if spec["actions"]["skills"]:
            tools["skills"] = tools["memory"]
        if view["retrieved_memory"].get("experiments"):
            tools.update(history="id: returned experiment evidence ID",
                         compare="id: returned same-scope evidence ID, paired change vs its parent")
    if view.get("memory_condition"):
        if not view["history_directory"]:
            tools.pop("memory", None)
        elif arm["runtime"]["memory_condition"] == "M2":
            tools["recall"] = "round: earlier integer from history_directory"
    if diagnostic_mode(state):
        tools.update(diagnose="id: EV:champion or returned local experiment. Training and Search groups",
                     compare="id: same as diagnose. Paired Search change against its visible parent")
    if sources.enabled(state) and (not active or paper):
        if "untrusted_hits" not in view and remaining.get("http_requests",1)>0:
            tools["search"] = dict(source=spec["literature"]["sources"],limit="1..5",
                                   query="1..8 public words",words=sorted(sources.WORDS))
        elif view.get("untrusted_hits") and "read_status" not in view:
            if paper:
                if any(hit.get("line") for hit in view["untrusted_hits"]):
                    tools["read"] = "source_id of retained hit, kind body, start equal to its line, count 1"
            else:
                tools["read"] = "source_id, kind (metadata/abstract/body/code/documentation), start, count (1..3)"
    return tools
