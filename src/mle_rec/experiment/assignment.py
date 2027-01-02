"""Resolve one frozen cell into a task, treatment, campaign and optional offline replies."""
from dataclasses import replace

from .. import actions, method_evidence, sampling, scoring, sources
from ..memory import retrieval
from ..campaign import CampaignSpec
from ..diagnostics import P7_VERSION
from ..schemas import require
from ..skills import digest
from ..study_runner import read
from .design import CONFIG, PLAN, VERSION, arms


def resolve(spec,task,cell):
    if "runtime" in spec:
        from .. import live_protocol
        return live_protocol.resolve(spec,task,cell)
    require(not cell["group"].startswith("LIVE-") and task.provider!="deepseek", "missing runtime")
    g = spec["groups"][cell["group"]]
    cycle = "skill_cycle" in spec
    if cycle:
        from .. import paired_cycle
        require(spec["skill_cycle"] == paired_cycle.VERSION and spec["version"] == VERSION
                and spec["live"] is False and spec["provider"] == dict(model="scripted-development")
                and cell == paired_cycle.CELL and spec["cells"] == [cell]
                and spec["groups"] == {"Active":arms(read(PLAN))["Active"]}
                and task.dataset_name == "synthetic" and task.training_config["device"] == "cpu"
                and task.random_seeds == read(CONFIG)["seeds"] and task.max_iterations == 4
                and task.distill_interval == spec["study_boundary"] == spec["study_rounds"] == 3
                and spec["study_training_seeds"] == paired_cycle.SEEDS
                and spec["plan"]["validation"] == read(PLAN)["validation"]
                and spec.get("diagnostics") == P7_VERSION and "training_method" in spec
                and "method_evidence" not in spec and not any(spec[k] for k in
                        ("corpus","encoder","proof","validated","initial_memory","static")),
                "invalid bootstrap-v1 study")
    seed = cell["seed"]
    uniform = g["policy"]=="uniform"
    provider = "local_policy" if uniform else ("openai_compatible" if spec["live"] else "offline_reply")
    t = replace(task,campaign_id=cell["id"],provider=provider,
                mutation_mode=scoring.VERSION if g["space"]=="generated" else "NUMERIC_ONLY")
    skills = {"none":[],"manual":spec["static"],"validated":spec["validated"]}[g["skills"]]
    require(g["skills"]=="none" or skills,"empty skill treatment")
    mode = "LEARNED_V1" if g["evolve"] or cycle else "STATIC"
    arm = dict(g,protocol=VERSION,search_seed=seed,memory=g["retrieval"]!="off",
               static=bool(skills or g["evolve"]),distill=mode,
               sampling=dict(temperature=.5,remote_seed=seed,max_tokens=2048))
    if "decision" in spec:
        require(not cycle and spec["version"] == VERSION and spec["live"] is False
                and spec["provider"] == dict(model="scripted-development")
                and cell == dict(id="Active_17", group="Active", seed=17, variant=None) and spec["cells"] == [cell]
                and spec["groups"] == {"Active":arms(read(PLAN))["Active"]} and spec["plan"] == read(PLAN)
                and task.dataset_name == "synthetic" and task.training_config["device"] == "cpu"
                and task.random_seeds == read(CONFIG)["seeds"] and task.max_iterations == 2
                and spec.get("diagnostics") == P7_VERSION and "training_method" in spec
                and not any(spec[k] for k in ("encoder", "proof", "validated", "static", "initial_memory"))
                and ((spec["corpus"] is None and "method_evidence" not in spec) or
                     (spec["corpus"] and spec.get("method_evidence", {}).get("mode") == "snapshot")),
                "invalid P20 decision study")
        arm["decision"] = spec["decision"]
    if cycle:
        arm.update(skill_cycle=spec["skill_cycle"], static=True)
    literature = sources.policy(dict(version=sources.VERSION,mode="snapshot",snapshot=spec["corpus"]),
                                study=True) if g["snapshot"] else None
    tools = dict(version=actions.VERSION,steps=6,tools=4,skills=arm["static"]) if g["active"] else None
    if "diagnostics" in spec:
        require(spec["diagnostics"]==P7_VERSION and cell["group"]=="Active" and tools,
                "invalid diagnostic arm")
        arm.update(diagnostics=P7_VERSION)
        tools.update(diagnostics=P7_VERSION, result_bytes=8192)
        t = replace(t,collect_diagnostics=True)
    if "training_method" in spec:
        require(arm.get("diagnostics")==P7_VERSION and spec["training_method"]==
                dict(version=sampling.VERSION,source_sha256=sampling.source_hash()), "sampling version integrity")
        arm.update(training_method=sampling.VERSION)
        t = replace(t,mutation_mode=sampling.VERSION)
    if "method_evidence" in spec:
        approved = spec["method_evidence"]
        require(approved["version"]==method_evidence.VERSION and approved["mode"] in ("snapshot","replay")
                and arm.get("training_method")==sampling.VERSION and cell["group"]=="Active"
                and set(spec["groups"])=={"Active"} and not g["snapshot"],"method evidence not granted")
        src = method_evidence.approve(spec["corpus"],approved["pin"],spec["live"])
        arm["method_evidence"] = approved["version"]
        literature = sources.policy(dict(version=sources.VERSION,mode=approved["mode"],
            sources=[src],snapshot=spec["corpus"]),study=True)
    if "request_window" in spec:
        from ..campaign import WINDOW
        require(spec["request_window"] == WINDOW and provider == "openai_compatible" and
                spec["cells"] == [dict(id="Active_17", group="Active", seed=17, variant=None)] and
                cell == spec["cells"][0] and spec["plan"] == read(PLAN) and task.max_iterations == 2 and
                arm.get("method_evidence") == method_evidence.VERSION and 0 < spec["wall"] <= 1200,
                "request window scope drift")
        arm.update(window=WINDOW)
        tools.update(window=WINDOW, usd=1)
    config = CampaignSpec("Improve paired Search NDCG@10 under frozen confirmation gates.",spec["wall"],
            stage="BENCHMARK",skill_mode=mode,api_retries=0,invalid_retries=0,
            retrieval=retrieval.policy(dict(version=retrieval.VERSION,mode=g["retrieval"],model_dir=spec["model_dir"])),
            actions=tools,literature=literature,
            **(spec["plan"]["live_limits"] if provider=="openai_compatible" else {}))
    replies = None
    if provider == "offline_reply":
        from .simulation import replies_for
        replies = replies_for(t, arm, spec["corpus"])
    return t,dict(skills=skills,comparison=arm,batch=digest(spec)),config,replies
