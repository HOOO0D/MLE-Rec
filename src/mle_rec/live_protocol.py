"""P20.1-A: a closed runtime assignment inside P7-v15, not another search loop."""
from dataclasses import asdict, replace
from datetime import datetime
from pathlib import Path
import re

from . import actions, sampling, scoring, sources
from .memory import retrieval
from .ablation import NUMERIC, BPR_SPACE, registry
from .campaign import CampaignSpec
from .diagnostics import P7_VERSION
from .embedding import BGE, DEFAULT
from .schemas import TaskSpec, fingerprint, require
from .skills import digest
from .study_runner import read

VERSION = "p201-a"
GATE_VERSION = "full-paired-v2"
UNITS = ("LIVE-A", "LIVE-B", "LIVE-C")


def isolated_environment():
    # P7 templates predate this provider. Reject a mixed environment by name
    # before the legacy TaskSpec secret check could read its value.
    import os
    require(all(k != "MLE_REC_API_KEY" for k in os.environ), "remove legacy credentials before using p201-a")


def _design(path, unit, live, commitment, code, corpus, pin, price_date=None, price_calendar=None, research_space=None,
            condition=None):
    from . import deepseek, live_budget
    from .experiment import design
    require(unit in UNITS and type(live) is bool, "invalid P20.1 unit or transport")
    isolated_environment()
    require(path.suffix.lower() in (".json", ".yaml", ".yml") and path.resolve() == path.absolute()
            and isinstance(commitment, dict) and set(commitment) == {"labels_sha256"}
            and re.fullmatch("[0-9a-f]{64}", commitment["labels_sha256"]), "invalid public task or commitment")
    # The original template's provider is only a P7 input anchor. Never construct that provider.
    task = design.validate_task(path, commitment, not live, runtime_live=live)
    plan = read(design.PLAN)
    validation = plan["validation"]
    active, learn = unit != "LIVE-A", unit == "LIVE-C" and not condition
    require(condition is None or (condition in ("M0","M1","M2") and unit == "LIVE-C"
            and research_space == BPR_SPACE), "invalid memory protocol")
    group = dict(design.arms(plan)["Active" if active else "Generated"], evolve=learn)
    require(group == dict(policy="agent", space="fixed" if active else "generated", retrieval="legacy",
                          snapshot=False, skills="none", evolve=learn, active=active), "unexpected P7 arm")
    runtime = dict(version=VERSION, gate_protocol=GATE_VERSION, unit=unit, live=live,
                   provider=deepseek.profile(), budget=live_budget.design(unit, research_space, condition))
    if condition:
        runtime.update(memory_condition=condition)
        group.update(retrieval="off" if condition=="M0" else "legacy")
    if research_space is not None:
        require(unit == "LIVE-C" and research_space == BPR_SPACE, "unknown LIVE-C research space")
        runtime["research_space"] = BPR_SPACE
        if learn:
            runtime["decision_protocol"] = actions.STAGED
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
            and limits["rounds"] == (6 if unit == "LIVE-C" else 5) and (not live or task.max_iterations >= limits["rounds"]),
            "invalid training or validation design")
    task = replace(task, max_iterations=limits["rounds"], distill_interval=3)
    cell = dict(id=unit+"_17", group=unit, seed=17, variant=None)
    spec = dict(version=design.VERSION, runtime=runtime, plan=plan, template=path.name, task=asdict(task),
                template_sha256=fingerprint(path),
                inputs=task.inputs(), groups={unit:group}, cells=[cell], provider=runtime["provider"], live=live,
                wall=limits["wall_seconds"], commitment=commitment, code=code, static=[], validated=[], proof=None,
                corpus=corpus, encoder=None, model_dir=DEFAULT, fixed=NUMERIC[scoring.MODEL],
                generated=scoring.contract(scoring.DOT), initial_memory=[], study_training_seeds=validation["seeds"],
                study_rounds=validation["rounds"], study_boundary=3)
    if condition:
        from .ablation import design_rules
        spec["memory_design"] = dict(version="p23-local-v1", condition=condition, k=3, recent="previous",
            related=condition!="M0", exact=condition=="M2", skills=False, choices=registry(), designs=design_rules())
    if learn:
        from .live_cycle import DESIGN, expanded_design
        spec["cycle_design"] = (expanded_design()
                                if research_space else DESIGN)
    if active:
        spec.update(diagnostics=P7_VERSION, training_method=dict(version=sampling.VERSION, source_sha256=sampling.source_hash()))
    if unit == "LIVE-B":
        from . import paper_evidence
        require(corpus and pin, "LIVE-B requires a pinned paper snapshot")
        spec["method_evidence"] = dict(version=paper_evidence.VERSION, pin=pin, mode="snapshot")
    else:
        require(corpus is None and pin is None, "only LIVE-B may use papers")
    return spec


def freeze_batch(args):
    from .experiment.freeze import candidate, persist
    live, simulate = getattr(args, "live", False), getattr(args, "simulate", False)
    unit = getattr(args, "unit", None)
    require(args.protocol == VERSION and unit in UNITS and type(live) is type(simulate) is bool and live != simulate,
            "p201-a requires one unit and exactly one of --live or --simulate")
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
    spec = _design(args.task, unit, live, read(args.commitment), candidate(),
                   read(source) if source else None, pin, price_date, getattr(args, "price_calendar", None),
                   getattr(args, "research_space", None), getattr(args,"memory_condition",None))
    if getattr(args, "experiment_config", None) is not None:
        from .experiment.config import attach
        attach(spec, args.experiment_config)
    # Moving or cloning a batch must not grant another execution with the same approval.
    spec["root_sha256"] = digest(str(args.root.resolve()))
    resolve(spec, TaskSpec(**spec["task"]), spec["cells"][0])
    return persist(args.root, spec)


def resolve(spec, task, cell):
    """Rebuild the entire allowlist, even if a caller rehashed a modified batch."""
    runtime = spec["runtime"]
    name = spec.get("template")
    require(isinstance(runtime, dict) and isinstance(name, str) and Path(name).name == name,
            "invalid P20.1 template")
    unit = runtime.get("unit")
    expected = _design(Path(task.dataset_path).parent/name, unit, spec["live"], spec["commitment"], spec["code"],
                       spec["corpus"], spec.get("method_evidence", {}).get("pin"), runtime.get("price_date"),
                       runtime.get("price_calendar"), runtime.get("research_space"),runtime.get("memory_condition"))
    if "experiment" in spec:
        from .experiment.config import attach
        attach(expected, spec["experiment"])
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
               memory=runtime.get("memory_condition") != "M0", static=learn, distill=mode, sampling=runtime["provider"]["sampling"])
    tools = literature = None
    if active:
        arm.update(diagnostics=P7_VERSION, training_method=sampling.VERSION)
        tools = dict(version=actions.VERSION, steps=6, tools=4, skills=learn, diagnostics=P7_VERSION, result_bytes=8192)
    if unit == "LIVE-B":
        from . import paper_evidence
        src = paper_evidence.approve(spec["corpus"], spec["method_evidence"]["pin"], spec["live"])
        arm["method_evidence"] = paper_evidence.VERSION
        literature = sources.policy(dict(version=sources.VERSION, mode="snapshot", sources=[src], snapshot=spec["corpus"]),
                                    study=True)
    cfg = CampaignSpec("Improve paired Search NDCG@10 under frozen confirmation gates.", limit["wall_seconds"],
                       stage="BENCHMARK", skill_mode=mode, api_retries=0, invalid_retries=0,
                       max_api_tokens_if_supported=limit["tokens"], actions=tools, literature=literature,
                       retrieval=retrieval.policy(dict(version=retrieval.VERSION, mode=g["retrieval"])))
    return t, dict(skills=[], comparison=arm, batch=digest(spec)), cfg, None


def check_date(price_date):
    from . import live_budget
    require(price_date == datetime.now(live_budget.BJ).date().isoformat() and price_date >= live_budget.CHECKED,
            "verify today's Beijing rates and freeze the current pricing version")


def controls(spec, authorize_live, simulate, approve_batch, price_date):
    from . import deepseek
    live = spec["live"]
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
    if arm["runtime"].get("memory_condition"):
        from . import live_cycle
        for row in rows[1:]:
            live_cycle.check_views(folder, state, row)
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


def _measurements(task, trials, gate):
    from . import verification as V
    from .schemas import number
    if [row["seed"] for row in trials] != task.random_seeds:
        raise V.GateError(gate, "seed_pairing", V.PROTOCOL, "missing or reordered seeds")
    for row in trials:
        for key in (task.primary_metric, *task.secondary_metrics):
            value = row["metrics"].get(key)
            if not number(value) or not 0 <= value <= 1:
                raise V.GateError(gate, "validation", V.TRAINING, "invalid evaluation metric")


def complete_search(task, row, parent):
    """G3 is an evidence gate. The first seed has no special voting rights."""
    from . import verification as V
    from .policy import PromotionPolicy
    from statistics import fmean
    trials = row["trials"]
    _measurements(task, trials, "G3")
    PromotionPolicy(task).check_resources(row)
    if parent is not None:
        _measurements(task, parent["trials"], "G3")
    row["primary_metric"] = fmean(t["metrics"][task.primary_metric] for t in trials)
    row["secondary_metrics"] = {m: fmean(t["metrics"][m] for t in trials) for m in task.secondary_metrics}
    V.check(row, "G3", "validation", V.PASS, {str(t["seed"]): t["metrics"] for t in trials})
    V.check(row, "G3", "training_diagnostics", V.PASS, dict(seconds=row["training_time"],
            parameters=row["parameters"], peak_gpu_memory_mb=row["peak_gpu_memory"],
            checkpoints=[t["checkpoint_hash"] for t in trials]))
    for t in trials:
        seed = str(t["seed"])
        epochs = row.get("diagnostics", {}).get(seed, {}).get("training_diagnostics", {}).get("epochs")
        valid = epochs and all(e["epoch"] == i and isinstance(e.get("training_loss"), (int, float))
                               and e["nonfinite_loss_count"] == 0 for i, e in enumerate(epochs, 1))
        V.check(row, "G3", "epoch_loss_curve_" + seed, V.PASS if valid else V.NV,
                "epoch log available" if valid else "no complete trusted trace")
    V.finish(row, "G3")


def search_eligibility(task, row, parent):
    """Repeatable before each split job, including recovery. Never mark a pending run successful."""
    from . import verification as V
    from .policy import PromotionPolicy
    V.require_pass(row, "G0", "G1", "G2", "G3")
    _measurements(task, row["trials"], "G4")
    if parent is not None:
        _measurements(task, parent["trials"], "G4")
    copy = dict(row, execution_status="SUCCESS")
    decision, reason = PromotionPolicy(task).decide(copy, parent)
    if parent is not None:
        row.update(delta=copy["delta"], seed_wins=copy["seed_wins"])
        if decision != "PROMOTED":
            raise V.GateError("G4", "paired_search", V.PERFORMANCE, reason)
        V.check(row, "G4", "paired_search", V.PASS, dict(mean=row["delta"], wins=row["seed_wins"]))
    else:
        V.check(row, "G4", "reference_trials", V.PASS, task.random_seeds)
    if not task.confirmation_path:
        raise V.GateError("G4", "confirmation_required", V.PROTOCOL, "missing independent split")
    return decision


def full_confirmation(task, row, parent, decision):
    from statistics import fmean
    from . import verification as V
    require(search_eligibility(task, row, parent) == decision, "Search decision integrity")
    _measurements(task, row["confirmation"], "G4")
    row["confirmation_scope"] = "separate confirmation validation"
    V.check(row, "G4", "resource_review", V.PASS, {k: row[k] for k in
            ("parameters", "training_time", "peak_gpu_memory", "gpu_seconds")})
    deltas = []
    if parent is not None:
        _measurements(task, parent["confirmation"], "G4")
        deltas = V.paired(task, row["confirmation"], parent["confirmation"])
        mean = fmean(deltas)
        if mean <= 0 or mean < task.min_delta or sum(x > 0 for x in deltas) < task.min_seed_wins:
            raise V.GateError("G4", "confirmation_split", V.PERFORMANCE, "independent criteria not met")
    V.check(row, "G4", "confirmation_split", V.PASS, dict(deltas=deltas, scope=row["confirmation_scope"]))
    V.check(row, "G4", "sample_disjointness", V.NV, "distinct file hash cannot prove sample disjointness")
    V.finish(row, "G4")


def mechanism_review(row, parent):
    """Only compare literal intervention claims. This never tests causality or effect size."""
    h = (row.get("structured_proposal") or {}).get("hypothesis", {})
    change = row.get("change") or {}
    name = change.get("variable")
    unknown = dict(status="NOT_VERIFIABLE", basis="NO_DIRECT_MATCH")
    if not isinstance(h, dict):
        return unknown
    if name in ("DIM", "INIT_STD"):
        before = parent.get("numeric_settings", {}).get(scoring.MODEL, {}).get(name)
        after = row.get("numeric_settings", {}).get(scoring.MODEL, {}).get(name)
        claim = str(h.get("proposed_intervention", "")).strip()
        value = r"([0-9]+(?:\.[0-9]+)?)"
        match = re.fullmatch(r"(increase|decrease|reduce)\s+(?:BPR-MF )?(?:embedding dimension )?" + name +
                             r"(?:\s+from\s+" + value + r")?(?:\s+to\s+" + value + r")?"
                             r"(?: while keeping [^.]+(?:\.[0-9]+[^.]*)*)?\.?", claim, re.I)
        if not match or before is None or after is None or before == after:
            return unknown
        try:
            aligned = ((match[1].lower() == "increase") == (after > before) and
                       (not match[2] or float(match[2]) == before) and
                       (not match[3] or float(match[3]) == after))
        except ValueError:
            return unknown
        basis = "NUMERIC_INTERVENTION"
    elif name == "score" and parent.get("score_spec", sampling.score_spec(parent.get("method", {}))) == scoring.DOT:
        claim = str(h.get("suspected_mechanism", "")).strip().lower()
        # No inference from ambiguous prose or from a nonlinear combination of terms.
        match = re.match(r"^(?:the (?:asymmetric )?(?:squared[- ])?(?:interaction |distance |difference )?term )?"
                         r"(penaliz(?:e|es|ing)|reward(?:s|ing)?) (?:large )?"
                         r"(?:user[- ]item (?:embedding )?)?(?:mismatches|(?:squared )?distances?)\b", claim)
        if not match:
            return unknown
        tree = row.get("score_spec", sampling.score_spec(row.get("method", {})))["tree"][1]
        dot = scoring.DOT["tree"][1]
        if tree[0] not in ("add", "sub") or tree[1] != dot:
            return unknown
        sign = 1 if tree[0] == "add" else -1
        term = tree[2]
        if term[0] == "scale":
            sign *= term[1]
            term = term[2]
        if not any(term in (["square", d], ["mul", d, d])
                   for d in (["sub", "u", "i"], ["sub", "i", "u"])):
            return unknown
        aligned = match[1].startswith("penaliz") == (sign < 0)
        basis = "SQUARED_DISTANCE_SIGN"
    else:
        return unknown
    return dict(status="CONSISTENT" if aligned else "INCONSISTENT", basis=basis)


def audit_rejection(task, row, parent, prior):
    """Recompute rejected votes from recorded measurements. Never mutate the archived row."""
    from copy import deepcopy
    from . import verification as V
    from .novelty import novelty
    kind = row.get("failure_type")
    if kind not in ("DUPLICATE_EXPERIMENT", V.PERFORMANCE):
        return
    require(parent and row["promotion_status"] == "REJECTED", "invalid rejection")
    if kind == "DUPLICATE_EXPERIMENT":
        V.require_pass(row, "G0")
        require(row["execution_status"] == "SKIPPED" and not row["trials"] and not row["confirmation"]
                and not row["attempts"] and row["verification"]["G1"]["status"] == V.FAIL
                and novelty(row, prior)["status"] == "EXACT", "unsubstantiated duplicate")
        return
    V.require_pass(row, "G0", "G1", "G2", "G3")
    require(row["execution_status"] == "SUCCESS" and row["verification"]["G4"]["status"] == V.FAIL,
            "invalid performance rejection")
    copy = deepcopy(row)
    copy["verification"]["G4"] = V.reports(row["experiment_id"])["G4"]
    complete_search(task, copy, parent)
    try:
        full_confirmation(task, copy, parent, "PROMOTED")
    except V.GateError as error:
        require(error.kind == V.PERFORMANCE and error.key in row["verification"]["G4"]["failed_checks"]
                and (error.key == "confirmation_split" or not row["confirmation"] and
                     not any(a["stage"] == "confirm" for a in row["attempts"]))
                and all(copy[k] == row[k] for k in ("delta", "seed_wins", "primary_metric", "secondary_metrics")),
                "incorrect rejection evidence")
        return
    raise ValueError("rejection contradicts paired evidence")
