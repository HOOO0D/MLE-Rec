"""Closed P20.1 assignments inside P7-v15. Public rehearsal never grants a live transport."""
from dataclasses import asdict, replace
from datetime import datetime
from pathlib import Path
import re

from . import actions, retrieval, sampling, scoring, sources
from .ablation import NUMERIC
from .campaign import CampaignSpec
from .diagnostics import P7_VERSION
from .embedding import BGE, DEFAULT
from .schemas import TaskSpec, fingerprint, require
from .skills import digest
from .study_runner import read

VERSION = "p201-a"
REHEARSAL = "p201-b"
UNITS = ("LIVE-A", "LIVE-B", "LIVE-C")


def is_rehearsal(runtime):
    """Validate the extra B fields even at provider and checkpoint boundaries."""
    if "rehearsal" not in runtime:
        require("paper_origin" not in runtime, "unexpected rehearsal paper origin")
        return False
    require(runtime["rehearsal"] == REHEARSAL and runtime.get("version") == VERSION
            and runtime.get("live") is False and runtime.get("unit") in UNITS
            and not {"price_date", "price_calendar"} & runtime.keys()
            and "paper_origin" in runtime and (runtime["paper_origin"] in ("fixture", "live")
                if runtime["unit"] == "LIVE-B" else runtime["paper_origin"] is None),
            "invalid p201-b simulation assignment")
    return True


def matches_dataset(runtime, name):
    if is_rehearsal(runtime):
        return name == "MovieLens-100K"
    return runtime["live"] is (name != "synthetic")


def approve_papers(runtime, corpus, pin):
    """Check snapshot origin and permissions, never authorize fetching or sending."""
    from . import paper_evidence
    if is_rehearsal(runtime):
        require(runtime["unit"] == "LIVE-B", "only LIVE-B may use papers")
        if runtime["paper_origin"] == "live":
            return paper_evidence.approve(corpus, pin, True, offline_only=True)
    return paper_evidence.approve(corpus, pin, runtime["live"])


def isolated_environment():
    # P7 templates predate this provider. Reject a mixed environment by name
    # before the legacy TaskSpec secret check could read its value.
    import os
    require(all(k != "MLE_REC_API_KEY" for k in os.environ), "remove legacy credentials before using p201-a")


def _design(path, unit, live, commitment, code, corpus, pin, price_date=None, price_calendar=None, *, rehearsal=None):
    from . import deepseek, live_budget, v15
    require(unit in UNITS and type(live) is bool, "invalid P20.1 unit or transport")
    require(rehearsal is None or rehearsal == REHEARSAL and not live, "p201-b requires --simulate")
    isolated_environment()
    require(path.suffix.lower() in (".json", ".yaml", ".yml") and path.resolve() == path.absolute()
            and isinstance(commitment, dict) and set(commitment) == {"labels_sha256"}
            and re.fullmatch("[0-9a-f]{64}", commitment["labels_sha256"]), "invalid public task or commitment")
    # The original template's provider is only a P7 input anchor. Never construct that provider.
    public = live or rehearsal == REHEARSAL
    task = v15.validate_task(path, commitment, not public, runtime_live=public)
    plan = read(v15.PLAN)
    validation = plan["validation"]
    active, learn = unit != "LIVE-A", unit == "LIVE-C"
    group = dict(v15.arms(plan)["Active" if active else "Generated"], evolve=learn)
    require(group == dict(policy="agent", space="fixed" if active else "generated", retrieval="legacy",
                          snapshot=False, skills="none", evolve=learn, active=active), "unexpected P7 arm")
    runtime = dict(version=VERSION, unit=unit, live=live, provider=deepseek.profile(), budget=live_budget.design(unit))
    if live:
        # Historical audit must still work after midnight. Execution checks today's date again.
        from datetime import date
        require(isinstance(price_date, str) and date.fromisoformat(price_date).isoformat() == price_date
                and price_date >= live_budget.CHECKED, "missing frozen price review")
        require(price_calendar in ("regular", "cn-holiday"), "check China holiday status before freeze")
        runtime.update(price_date=price_date, price_calendar=price_calendar)
    else:
        require(price_date is None and price_calendar is None, "simulation cannot authorize prices")
    limits = runtime["budget"]["roles"]["main"]
    require(validation["seeds"] == [1042,1043] and validation["rounds"] == 3 and validation["limit"] == 1
            and set(validation["seeds"]).isdisjoint(task.random_seeds)
            and limits["rounds"] == (6 if learn else 5) and (not public or task.max_iterations >= limits["rounds"]),
            "invalid training or validation design")
    task = replace(task, max_iterations=limits["rounds"], distill_interval=3)
    cell = dict(id=unit+"_17", group=unit, seed=17, variant=None)
    spec = dict(version=v15.VERSION, runtime=runtime, plan=plan, template=path.name, task=asdict(task),
                template_sha256=fingerprint(path),
                inputs=task.inputs(), groups={unit:group}, cells=[cell], provider=runtime["provider"], live=live,
                wall=limits["wall_seconds"], commitment=commitment, code=code, static=[], validated=[], proof=None,
                corpus=corpus, encoder=None, model_dir=DEFAULT, fixed=NUMERIC[scoring.MODEL],
                generated=scoring.contract(scoring.DOT), initial_memory=[], study_training_seeds=validation["seeds"],
                study_rounds=validation["rounds"], study_boundary=3)
    if active:
        spec.update(diagnostics=P7_VERSION, training_method=dict(version=sampling.VERSION, source_sha256=sampling.source_hash()))
    if unit == "LIVE-B":
        from . import paper_evidence
        require(corpus and pin, "LIVE-B requires a pinned paper snapshot")
        spec["method_evidence"] = dict(version=paper_evidence.VERSION, pin=pin, mode="snapshot")
    else:
        require(corpus is None and pin is None, "only LIVE-B may use papers")
    if rehearsal == REHEARSAL:
        origin = paper_evidence.open_corpus(corpus)["origin"] if unit == "LIVE-B" else None
        runtime.update(rehearsal=REHEARSAL, paper_origin=origin)
    return spec


def freeze_batch(args):
    from . import v15
    live, simulate = getattr(args, "live", False), getattr(args, "simulate", False)
    unit = getattr(args, "unit", None)
    require(args.protocol in (VERSION, REHEARSAL) and unit in UNITS and type(live) is type(simulate) is bool
            and live != simulate, "P20.1 requires one unit and exactly one of --live or --simulate")
    rehearsal = REHEARSAL if args.protocol == REHEARSAL else None
    require(not rehearsal or simulate, "p201-b requires --simulate")
    require(not getattr(args, "scripted", False) and not getattr(args, "strict_replay", False)
            and all(getattr(args, k, None) is None for k in ("groups", "seeds", "rounds", "wall", "env_file",
                "vault", "snapshot", "variants", "skill_sha256", "encoder", "diagnostics", "training_method",
                "skill_cycle", "request_window", "decision_policy", "manual_intent", "method_evidence")),
            "p201-a does not accept legacy overrides, scripts or credential files")
    require(args.commitment and args.commitment.name == "commitment.json"
            and args.commitment.resolve() == args.commitment.absolute() and args.root.resolve() == args.root.absolute()
            and not args.root.resolve().is_relative_to(args.task.resolve().parent),
            "public commitment and separate batch root required")
    source, pin = getattr(args, "corpus", None), getattr(args, "corpus_sha256", None)
    if unit == "LIVE-B":
        require(source and pin and source.suffix.lower() == ".json" and source.resolve() == source.absolute()
                and source.stat().st_size <= 70000,
                "LIVE-B requires --corpus and --corpus-sha256")
    else:
        require(source is None and pin is None, "only LIVE-B may use papers")
    price_date = getattr(args, "price_date", None)
    if live:
        check_date(price_date)
    spec = _design(args.task, unit, live, read(args.commitment), v15.candidate(),
                   read(source) if source else None, pin, price_date, getattr(args, "price_calendar", None),
                   rehearsal=rehearsal)
    # Moving or cloning a batch must not grant another execution with the same approval.
    spec["root_sha256"] = digest(str(args.root.resolve()))
    resolve(spec, TaskSpec(**spec["task"]), spec["cells"][0])
    return v15.persist(args.root, spec)


def resolve(spec, task, cell):
    """Rebuild the entire allowlist, even if a caller rehashed a modified batch."""
    runtime = spec["runtime"]
    name = spec.get("template")
    require(isinstance(runtime, dict) and isinstance(name, str) and Path(name).name == name,
            "invalid P20.1 template")
    unit = runtime.get("unit")
    expected = _design(Path(task.dataset_path).parent/name, unit, spec["live"], spec["commitment"], spec["code"],
                       spec["corpus"], spec.get("method_evidence", {}).get("pin"), runtime.get("price_date"),
                       runtime.get("price_calendar"), rehearsal=REHEARSAL if is_rehearsal(runtime) else None)
    expected["root_sha256"] = spec["root_sha256"]
    require(digest(expected) == digest(spec) and digest(asdict(task)) == digest(spec["task"])
            and digest([cell]) == digest(spec["cells"]), "P20.1 assignment drift")
    g = spec["groups"][unit]
    active, learn = g["active"], g["evolve"]
    mode = "LEARNED_V1" if learn else "STATIC"
    limit = runtime["budget"]["roles"]["main"]
    t = replace(task, campaign_id=cell["id"], provider="deepseek", context_bytes=65536,
                gpu_budget=dict(task.gpu_budget, campaign_seconds=limit["cpu_seconds"]),
                llm_call_budget=limit["calls"], max_repairs=0 if active else 1,
                mutation_mode=sampling.VERSION if active else scoring.VERSION, collect_diagnostics=active)
    arm = dict(g, protocol=spec["version"], runtime=runtime, role="main", search_seed=17,
               memory=True, static=learn, distill=mode, sampling=runtime["provider"]["sampling"])
    tools = literature = None
    if active:
        arm.update(diagnostics=P7_VERSION, training_method=sampling.VERSION)
        tools = dict(version=actions.VERSION, steps=6, tools=4, skills=learn, diagnostics=P7_VERSION, result_bytes=8192)
    if unit == "LIVE-B":
        from . import paper_evidence
        src = approve_papers(runtime, spec["corpus"], spec["method_evidence"]["pin"])
        arm["method_evidence"] = paper_evidence.VERSION
        literature = sources.policy(dict(version=sources.VERSION, mode="snapshot", sources=[src], snapshot=spec["corpus"]),
                                    study=True)
    cfg = CampaignSpec("Improve paired Search NDCG@10 under frozen confirmation gates.", limit["wall_seconds"],
                       stage="BENCHMARK", skill_mode=mode, api_retries=0, invalid_retries=0,
                       max_api_tokens_if_supported=limit["tokens"], actions=tools, literature=literature,
                       retrieval=retrieval.policy(dict(version=retrieval.VERSION, mode="legacy")))
    return t, dict(skills=[], comparison=arm, batch=digest(spec)), cfg, None


def check_date(price_date):
    from . import live_budget
    require(price_date == datetime.now(live_budget.BJ).date().isoformat() and price_date >= live_budget.CHECKED,
            "verify today's Beijing rates and freeze the current pricing version")


def controls(spec, authorize_live, simulate, approve_batch, price_date):
    from . import deepseek
    live = spec["live"]
    if is_rehearsal(spec["runtime"]):
        require(simulate is True and live is False, "p201-b requires --simulate")
    require(type(live) is bool and authorize_live is live and spec["runtime"]["live"] is live
            and (simulate is None or simulate is (not live))
            and spec["provider"] == spec["runtime"]["provider"] == deepseek.profile(),
            "explicit matching P20.1 transport required")
    if live:
        require(approve_batch == digest(spec), "independent --approve-batch SHA-256 required")
        check_date(price_date)
        require(price_date == spec["runtime"].get("price_date"), "changed Beijing price review date")
    else:
        require(approve_batch is None and price_date is None, "simulation cannot authorize live requests")
        require(callable(deepseek._transport.get()), "inject a synthetic callback using deepseek.simulated")


def check_root(root, folder):
    require(root.resolve() == root.absolute() and folder.resolve() == folder.absolute()
            and all(p.resolve() == p.absolute() for p in (folder/"harness.sqlite3", folder.parent/"knowledge.sqlite3"))
            and not any((p/"batch.json").exists() for p in (folder, folder.parent, root/"arms"))
            and all(p == folder.parent for p in (root/"arms").glob("*")), "foreign P20.1 campaign root")


def _check_campaign(folder, task, study, cfg, state):
    # Reconstruct the campaign, not just the hashes supplied by the checkpoint.
    from .workspace import Workspace
    expected = cfg.resolve(task, state, [])
    if cfg.literature is None:
        expected.pop("literature")
    else:
        expected["literature"] = sources.policy(cfg.literature, study=True)
    expected["memory_policy"]["encoder_sha256"] = BGE.fingerprint
    if cfg.actions is None:
        expected.pop("actions")
    else:
        actions.configure(expected, state, task)
    expected.update(mutation_mode=task.mutation_mode, prompt_version="p7-v15/"+task.mutation_mode,
                    comparison_hash=digest(study))
    profile = study["comparison"]["runtime"]["provider"]
    require(state["study"] == study and "replies" not in state and state["inputs"] == task.inputs()
            and state.get("llm", profile) == profile and expected["provider_fingerprint"] == digest(profile)
            and state["original"] == Workspace(folder, task).manifest(Path(task.source_dir))
            and read(folder/"environment.json") == state["environment"]
            and state["protocol_hash"] == digest([state["inputs"], asdict(task), state["environment"]])
            and read(folder/"task.resolved.json") == asdict(task)
            and digest(expected) == state["campaign_hash"] == digest(state["campaign"]) == digest(read(folder/"campaign_spec.json")),
            "P20.1 campaign drift")


def _archive(folder, task, state, rows):
    """Do not resume against another batch's knowledge, even with the same cell ID."""
    from contextlib import closing
    import sqlite3
    from .memory import Memory, scope_of
    scope = scope_of(task, state)
    subject = dict(backbone=task.backbone_name, dataset=task.dataset_name, task=task.task_type)
    path = folder.parent/"knowledge.sqlite3"
    require(path.is_file(), "missing runtime memory")
    with closing(sqlite3.connect(path.resolve().as_uri()+"?mode=ro", uri=True)) as db:
        saved = db.execute("SELECT * FROM episodes ORDER BY iteration").fetchall()
        require([r[:-1] for r in saved] == [Memory._episode_values(task, state, r, scope, subject)
                for r in rows if r["phase"] == "COMPLETED"], "foreign runtime memory")
        if state["campaign"]["skill_mode"] == "STATIC":
            require(not state["skill_snapshot"] and not state["used_studies"] and not any(
                db.execute(f"SELECT 1 FROM {table}").fetchone() for table in
                ("distillations", "skills", "skill_events", "studies")), "foreign runtime skills")


def check_resume(folder, task, study, cfg):
    from .storage import Store
    store = Store(folder)
    try:
        actual, state = store.load()
        require(actual == task, "P20.1 task drift")
        _check_campaign(folder, task, study, cfg, state)
        _archive(folder, task, state, store.history())
    finally:
        store.db.close()


def _generated(row):
    """LIVE-A has no action trace; bind the final proposal and reflection to their caches."""
    from .campaign import call_key
    cache = row.get("operation_results", {})
    plan = call_key(dict(row, phase="PROPOSAL"), "plan_enhanced")
    reflect = call_key(dict(row, phase="REFLECTION"), "reflect_enhanced")
    allowed = {plan, reflect}
    if row["repairs"] == 1:
        allowed.add(call_key(dict(row, phase="PROPOSAL", repairs=0), "plan_enhanced"))
    require(not row.get("actions") and row["repairs"] in (0, 1) and cache.keys() <= allowed
            and (row["iteration"] or not cache) and (not row["trials"] or not row["iteration"] or plan in cache)
            and (cache.get(plan) or {}).get("structured_proposal") == row.get("structured_proposal")
            and (cache.get(plan) or {}).get("change") == row.get("change")
            and cache.get(reflect) == row.get("structured_reflection"), "unbound LIVE-A decision")


def closure(folder, task, study, cfg, spec, cell, state, rows):
    from . import live_budget
    base, arm = folder.parent, study["comparison"]
    _check_campaign(folder, task, study, cfg, state)
    _archive(folder, task, state, rows)
    bill = live_budget.summary(base.parent.parent)
    require(not bill["blocked"] and bill["roles"]["main"]["calls"] == state["calls"]
            and all(c["live"] is spec["live"] and c.get("reported_model")
                    and all(c.get(k) == value for k, value in spec["provider"].items())
                    for c in bill["receipts"]), "unsettled or foreign P20.1 provider receipts")
    result = dict(runtime=digest(spec["runtime"]), receipts=digest(bill["receipts"]))
    if arm["active"]:
        from . import research_trace
        result["research_trace"] = digest(research_trace.report(base, cell, rows))
    else:
        for row in rows:
            _generated(row)
    if arm["evolve"]:
        from . import live_cycle
        outcome = live_cycle.verify(base, folder, task, arm, spec, state)
        live_cycle.verify_followup(state, rows, outcome)
        result["live_cycle"] = digest(outcome)
    else:
        require(not state["skill_snapshot"] and not state["used_studies"] and set(bill["roles"]) == {"main"}
                and not any((base/name).exists() for name in ("studies", "study_result.json", "study_reservation.json"))
                and not any(r.get("skills_used") or r.get("skill_event") for r in rows), "unexpected skill treatment")
    return result
