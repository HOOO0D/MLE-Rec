"""P20.1 LIVE-C policy. P19 still owns the transactional paired-study engine.

No provider construction or activation from this module. Reconstruct assignments
from the frozen main contract, not the caller, a skill file, or a prior report.
"""
from contextlib import closing, contextmanager
from dataclasses import asdict, replace
from hashlib import sha256
from pathlib import Path

from . import ablation, actions, live_budget, paired_cycle as paired, research_trace, sampling
from .skills import contract as skill_contract
from .skills import evidence as skill_evidence
from .skills import induction as skill_induction
from . import study_runner as runner
from .diagnostics import P7_VERSION
from .memory import Memory, scope_of
from .memory.retrieval import Document
from .schemas import fingerprint, require
from .skills import SkillLibrary, digest
from .storage import Store
from .workspace import Workspace
from .memory import experience
from .skills import lifecycle
from .memory.history import (
    past, prior, _points, contrast, claim, negative_iterations, history_detail, previous,
    recall_record, packet_key, packet, recall, detail, prediction_audit, reflected,
)

VERSION = "p201-cycle-v1"
DESIGN = dict(version="live-c-paired-v2", induction="paired-search-mean-r1-r2",
              validation="paired-passes-v1", followup="stop-on-empty-parent-domain",
              reference="ordered-iteration-index-v1", action_format="live-c-refs-v2",
              feedback="paired-feedback-v2", induction_decision="explicit-choice-v2", abstention="history-review-v1")


def expanded_design(runtime=None):
    runtime = runtime or {}
    return dict(DESIGN, version="live-c-paired-v5" if runtime.get("lifecycle") else "live-c-paired-v4", target_binding="from-action-v1", designs=ablation.design_rules(), research_space=ablation.BPR_SPACE,
                choices=ablation.registry(), induction="prior-only-one-generation-v1",
                windows=list(lifecycle.windows(runtime)), forecast="paired-forecast-v2", reflection="component-assessment-v2")


def feedback(row, get, past_ids):
    record = contrast(row, get(row["parent_iteration"]))
    facts = []
    review = skill_induction.boundary_abstention(row)
    if not row.get("memory_condition") and lifecycle.due(row) and row["campaign_id"] == "LIVE-C_17" and (row["trials"] or review):
        for eid in past_ids:
            old = get(int(eid[-4:]))
            require(old["experiment_id"] == eid and old["phase"] == "COMPLETED" and
                    old["protocol_hash"] == row["protocol_hash"] and not old.get("hidden")
                    and not old.get("sealed"), "foreign boundary evidence")
            if row["iteration"] in lifecycle.windows(row)[1:] and review and (
                    not old["trials"] or old["promotion_status"] not in ("PROMOTED", "REJECTED")):
                continue
            facts.append(contrast(old, get(old["parent_iteration"])))
    result = dict(current=record, original=claim(row), prior=facts)
    if row.get("research_space") == ablation.BPR_SPACE:
        from .context import ASSESSMENT
        result["assessment"] = ASSESSMENT
        if facts:
            result["negative_iterations"] = negative_iterations(facts)
    if row.get("lifecycle") == lifecycle.VERSION:
        result["binding"] = experience.SCOPED if row.get("intent_protocol") else experience.PROTOCOL
    if "generation_used" in row:
        result["generation_used"] = row["generation_used"]
    if review:
        result["abstention_reason"] = row["plan"]
    return result


def grade(view, args, citations=None):
    """Offline labels only. No answer repair, no gate effect, no transmission."""
    from .egress import action_index
    index = action_index(actions.visible(view))
    by_round = {int(e["value"]["id"][-4:]): (key,e["value"])
                for key,e in view["action_evidence"].items()}
    findings = args["findings"]
    results = []
    for n in view["inquiry"]["request"]["parameters"]["rounds"]:
        key, val = by_round[n]
        matches = [f for f in findings if f["round"] == n]
        f = matches[0] if len(matches) == 1 else {}
        delta = val["paired_delta"]
        direction = "UNKNOWN" if delta is None else "UP" if delta > 0 else "DOWN" if delta < 0 else "FLAT"
        promotion = val["decision"] if val["decision"] in ("PROMOTED","REJECTED") else "UNKNOWN"
        checks = dict(unique=len(matches)==1, cited=citations is None or key in citations,
                      reference=index.get(str(f.get("ref"))) == key,
                      parent=f.get("parent")==int(val["detail"]["parent"][-4:]),
                      delta=("delta" in f and (f["delta"] is None if delta is None else
                             f["delta"] is not None and abs(f["delta"]-delta)<=1e-6)),
                      direction=f.get("direction")==direction, promotion=f.get("promotion")==promotion,
                      prediction=f.get("prediction")==val["prediction_status"])
        results.append(dict(experiment=val["id"], evidence_id=key, checks=checks, correct=all(checks.values())))
    return results


def _contract(t, initial, cfg, spec):
    arm = initial["comparison"]
    rt = spec["runtime"]
    design = DESIGN
    if rt.get("research_space"):
        design = expanded_design(rt)
        require(rt["research_space"] == ablation.BPR_SPACE and actions.staged(arm), "foreign research space")
    require(spec.get("cycle_design") == design and rt["version"] == "p201-a" and rt["unit"] == "LIVE-C" and arm["runtime"] == rt
            and spec["version"] == arm["protocol"] == "p7-v15" and arm["role"] == "main"
            and arm["search_seed"] == 17 and arm["static"] is arm["memory"] is arm["evolve"] is True
            and "skill_cycle" not in spec and "skill_cycle" not in arm and "decision" not in arm
            and spec["live"] is rt["live"] is (t.dataset_name != "synthetic")
            and spec["provider"] == rt["provider"] and t.provider == "deepseek"
            and initial == dict(comparison=arm, skills=[], batch=digest(spec))
            and not any(spec.get(k) for k in ("initial_memory", "static", "validated", "corpus", "method_evidence"))
            and cfg.stage == "BENCHMARK" and cfg.skill_mode == skill_contract.MODE and not cfg.literature
            and cfg.retrieval["mode"] == "legacy" and not cfg.retrieval.get("grants")
            and not cfg.api_retries and not cfg.invalid_retries and not t.max_repairs
            and cfg.actions["skills"] is True and cfg.actions["tools"] == 4 and cfg.actions["steps"] == 6
            and cfg.actions["diagnostics"] == P7_VERSION and t.collect_diagnostics
            and t.mutation_mode == arm["training_method"] == sampling.VERSION and t.training_config["device"] == "cpu"
            and t.max_iterations == 6 and t.distill_interval == spec["study_boundary"] == spec["study_rounds"] == 3
            and t.min_seed_wins == 2 and spec["study_training_seeds"] == paired.SEEDS
            and set(t.random_seeds).isdisjoint(paired.SEEDS) and rt["budget"] == live_budget.for_runtime(rt),
            "wrong LIVE-C assignment, sampler or held-out seeds")
    return rt


def _plan(t, initial, cfg, spec, frozen, rows):
    rt = _contract(t, initial, cfg, spec)
    plan = dict(cycle=VERSION, batch=initial["batch"], source=digest(rows[:lifecycle.cutoff(rows)+1]), arms={},
                runtime_sha256=digest(rt), synthetic=not rt["live"], provider=t.provider, model="deepseek-flash",
                qualification=("same frozen batch only; held-out training seeds, not independent tasks" if rt["live"]
                               else "synthetic simulation only; not a live qualification"))
    if frozen is None:
        return dict(plan, decision="NO_CANDIDATE", phase="NOT_STARTED",
                    reason="no eligible induction at the frozen boundary"), {}
    require(frozen["runtime_sha256"] == plan["runtime_sha256"] and frozen["synthetic"] is plan["synthetic"]
            and frozen["group"] == plan["batch"] and frozen["target"] in (
                [list(key) for key in ablation.targets()] if rt.get("research_space")
                else [[sampling.FILE, sampling.VARIABLE]]),
            "foreign or synthetic induction")
    uid = digest([plan["batch"], plan["source"], frozen])[:16]
    roles = rt["budget"]["roles"]
    limits = roles["A"]
    require(limits == roles["B"] and limits["rounds"] == 3, "asymmetric validation limits")
    allocation = {"A": [], "B": [SkillLibrary.advice(frozen)]}
    runs = {}
    # Preserve even the objective, retrieval, diagnostic and action settings.
    # Only campaign identity, held-out training seeds, role budgets and learning change.
    for name, advice in allocation.items():
        task = replace(t, campaign_id=f"v{uid}{name}", random_seeds=list(paired.SEEDS),
                       max_iterations=limits["rounds"], llm_call_budget=limits["calls"],
                       gpu_budget=dict(t.gpu_budget, campaign_seconds=limits["cpu_seconds"]))
        arm = dict(initial["comparison"], role=name, distill="STATIC", evolve=False)
        config = replace(cfg, skill_mode="STATIC", max_wall_seconds=limits["wall_seconds"],
                         max_api_tokens_if_supported=limits["tokens"])
        runs[name] = task, dict(initial, comparison=arm, skills=advice), config, None
    budgets = dict(iterations=limits["rounds"], calls=limits["calls"], seconds=limits["cpu_seconds"],
                   wall=limits["wall_seconds"], tokens=limits["tokens"], requests=limits["calls"])
    plan.update(study_id=uid, skill_id=frozen["skill_id"], version=frozen["version"], scope=frozen["scope"],
                created_at=frozen["updated_at"], candidate_sha256=digest(frozen), content_hash=frozen["content_hash"],
                task=t.task_name, task_fingerprint=digest(asdict(t)), protocol=digest(t.protocol),
                seeds=list(paired.SEEDS), held_out_seeds=True, evidence=frozen["supporting_experiments"] + frozen["counter_evidence"],
                budgets=budgets, total_budgets={k: 2*v for k, v in budgets.items()}, allocation=allocation,
                contracts={k: paired._contract(*v) for k, v in runs.items()}, rule="paired-passes-v1",
                quality_measure="structured hypothesis proxy", resource_measure="CPU worker and local tool seconds",
                decision="PENDING", phase="RESERVED")
    return plan, runs


def check_archive(db, t, state, rows, plan):
    """An arm has its own archive. Its only import is the frozen treatment view."""
    scope = scope_of(t, state)
    subject = dict(backbone=t.backbone_name, dataset=t.dataset_name, task=t.task_type)
    require(scope == plan["scope"] and "replies" not in state and not any(db.execute(
            f"SELECT 1 FROM mem.{table}").fetchone() for table in ("distillations", "skill_events", "external_sources")),
            "foreign validation memory")
    for row in rows:
        require(not row.get("skill_event") and not row.get("research_trace"), "validation cannot learn")
        if row["phase"] == "COMPLETED":
            saved = db.execute("SELECT * FROM mem.episodes WHERE id=?", (row["experiment_id"],)).fetchone()
            require(saved and saved[:-1] == Memory._episode_values(t, state, row, scope, subject),
                    "validation archive drift")


def visible_advice(row, advice):
    """Return only advice delivered before another decision, never a mere allocation."""
    steps = row.get("actions", [])
    visible = []
    for step in steps:
        if step.get("name") != "skills" or step["status"] not in ("OK", "EMPTY", "CLIPPED"):
            continue
        receipt = step["skills"]
        result = receipt["result"]
        plain = [{k:v for k,v in item.items() if k != "evidence_id"} for item in result]
        require(receipt["status"] == "OK" and receipt["sha256"] == digest(result) and
                (not result or plain == advice), "changed or unallocated skill receipt")
        if step["status"] == "CLIPPED" or step is steps[-1]:
            continue
        require(step["status"] == ("OK" if result else "EMPTY"), "invalid skill delivery")
        for item in result:
            if "evidence_id" in item:
                key = f"skill:{item['skill_id']}:{item['version']}"
                require(item["evidence_id"] == Document("skills", key, {}, "").evidence_id
                        and item["evidence_id"] in steps[-1]["visible"], "foreign skill evidence")
            if item not in visible:
                visible.append(item)
    return visible


def _wire(arm, call, context):
    """Recreate a public request digest without constructing a provider or transport."""
    from . import deepseek, egress
    rt, op = arm["runtime"], call["operation"]
    view = deepseek.public_view(op, context, rt["unit"], arm["role"], rt["live"], rt.get("research_space"),
                           rt.get("memory_condition"))
    cfg = rt["provider"]
    body = dict(model=cfg["model"], thinking=dict(type=cfg["thinking"]),
                temperature=cfg["sampling"]["temperature"], max_tokens=cfg["sampling"]["max_tokens"],
                response_format=dict(type=cfg["response_format"]), messages=[
                    dict(role="system", content=deepseek.instruction(op, view, rt.get("decision_probe_round"))),
                    dict(role="user", content=deepseek._encode(view))])
    if "cache_partition" in call:
        body["user_id"] = call["cache_partition"]
    data = deepseek._encode(body).encode("utf-8")
    require(len(data) == call["body_bytes"] and sha256(data).hexdigest() == call["body_sha256"],
            "public request receipt drift")
    return view


def check_history(ctx, row, rows, condition, hidden=False):
    i = row["iteration"]
    prefix = rows[1:i]
    require(row["memory_condition"] == condition == ctx["memory_condition"] and
            digest(ctx) == row["actions"][-1]["input"] and ctx["turn"] == i and
            ctx.get("history_disabled", False) is hidden and (not hidden or condition == "M0") and
            ctx["history_directory"] == ([] if hidden else [x["experiment_id"] for x in prefix]) and
            all(x["phase"] == "COMPLETED" and x["protocol_hash"] == row["protocol_hash"] and
                not x.get("hidden") and not x.get("sealed") for x in prefix) and
            ctx.get("previous") == (previous(prefix[-1]) if prefix and not hidden else None), "history prefix drift")
    for step in row["actions"]:
        if step.get("name") == "recall" and step["status"] == "OK":
            call = next(c for c in row["llm_calls"] if c["id"] == step["bill"]["id"])
            n = row["operation_results"][call["key"]]["parameters"]["round"]
            require(condition == "M2" and type(n) is int and 1 <= n < i, "foreign recall")
            old = rows[n]
            data = recall_record(old, rows[old["parent_iteration"]])
            evidence = ctx["action_evidence"]["EV:action:" + step["id"]]
            require(evidence == dict(tool="recall", status="OK", value=data) and
                    digest(data) == step["recall"]["sha256"], "recall binding drift")


def check_stages(arm, row, rows):
    from . import deepseek
    steps = row["actions"]
    i = row["iteration"]
    require(arm["runtime"]["unit"] == "LIVE-C" and arm["role"] == "main" and
            3 <= len(steps) <= 5 and steps[-1]["status"] in ("SUBMITTED","ABSTAINED") and
            row["parent_iteration"] < i and row["parent_commit"] == rows[row["parent_iteration"]]["git_commit"],
            "incomplete decision path")
    inquiry = dict(catalog=[r.get("change") for r in rows[1:i]])
    episodes = {}
    for pos, step in enumerate(steps):
        ctx = step["context"]
        call = row["llm_calls"][pos]
        result = row["operation_results"][call["key"]]
        phase = ("acquire","assess")[pos] if pos < 2 else "design"
        require(step["stage"] == actions.stage(ctx) == phase and ctx["step"] == pos+1
                and digest(ctx) == step["input"] and ctx["inquiry"] == inquiry and
                ctx["champion_summary"]["experiment_id"] == row["parent_experiment_id"] and
                ctx["history_directory"] == [r["experiment_id"] for r in rows[1:i]] and
                {k:e for k,e in ctx["action_evidence"].items() if e["tool"]=="episode"} == episodes,
                "decision state drift")
        public = _wire(arm, call, ctx)
        require(call["id"] == step["bill"]["id"] and digest(public["action_index"]) == call["action_index_sha256"],
                "decision receipt drift")
        deepseek._validate(actions.OP, public, result, ctx)
        if pos < 2:
            require(result["name"]==phase and step["status"]=="OK", "inquiry order drift")
            if not pos:
                inquiry["request"] = result
                for n in result["parameters"]["rounds"]:
                    old = rows[n]
                    require(n < i and old["phase"]=="COMPLETED" and old["protocol_hash"]==row["protocol_hash"]
                            and not old.get("hidden") and not old.get("sealed"), "foreign evidence")
                    episodes[packet_key(step, old)] = dict(tool="episode", status="OK",
                                                          value=packet(old,rows[old["parent_iteration"]]))
            else:
                inquiry["assessment"] = result
                require(row["fact_checks"] == grade(ctx,result["parameters"],result["evidence_ids"]), "fact audit drift")


def check_views(folder, state, row):
    arm = state["study"]["comparison"]
    root = folder/row["experiment_id"]
    entries = row.get("llm_calls", [])
    review = arm["role"] == "main" and arm["runtime"]["unit"] == "LIVE-C" and skill_induction.boundary_abstention(row)
    if actions.staged(arm):
        check_stages(arm, row, runner.history(folder))
        review = row["actions"][-1]["status"] == "ABSTAINED"
    if arm["runtime"].get("memory_condition"):
        review = bool(row.get("actions") and row["actions"][-1]["status"] == "ABSTAINED")
    if review or row.get("submission"):
        call = next((c for c in entries if c["id"] == row["actions"][-1]["bill"]["id"]), None)
        require(call and call["operation"] == actions.OP, "missing submit receipt")
        ctx = runner.read(root/"research_context_actions.json")
        view = _wire(arm, call, ctx)
        if arm["runtime"].get("memory_condition"):
            check_history(ctx, row, runner.history(folder), arm["runtime"]["memory_condition"],
                          arm["runtime"].get("history_disabled", False))
        if review:
            from . import deepseek
            require(digest(ctx) == row["actions"][-1]["input"] and
                    digest(view["change_index"]) == call.get("change_index_sha256"), "abstention input drift")
            answer = row["operation_results"][call["key"]]
            deepseek._validate(actions.OP, view, answer, ctx)
            require(answer["name"] == "abstain" and answer["purpose"] == row["plan"], "abstention reply drift")
        elif arm["runtime"]["unit"] == "LIVE-C":
            require(call.get("change_index_sha256") == digest(view["change_index"]) and
                    ablation.permitted(row["change"], view), "submitted change menu drift")
        fields = ("skill_id", "version", "procedure", "preconditions", "expected_outcome", "verification", "limitation")
        require(len(view["active_skills"]) == len(ctx["active_skills"]) and
                all(all(a[k] == b[k] for k in fields) for a,b in zip(view["active_skills"], ctx["active_skills"])),
                "undelivered treatment")
    if row.get("structured_reflection"):
        index = next((i for i,c in enumerate(entries) if c["operation"] == "reflect_enhanced"), None)
        path = root/f"reflection_context_{index}.json"
        require(index is not None and row["reflection_context"] == dict(file=path.name, sha256=fingerprint(path)),
                "changed reflection context")
        ctx = runner.read(path)
        if arm["runtime"]["unit"] == "LIVE-C":
            rows = runner.history(folder)
            expected = feedback(row, rows.__getitem__, [x["experiment_id"] for x in rows[1:row["iteration"]]
                                if not x.get("hidden") and not x.get("sealed")])
            require(ctx.get("feedback") == expected, "feedback drift")
        view = _wire(arm, entries[index], ctx)
        if arm["runtime"]["unit"] == "LIVE-C":
            result = row["structured_reflection"]
            if arm["runtime"].get("research_space"):
                from . import context
                from .agent import ResearchAgent
                reply = context.assessment_wire(result, view["evidence_index"])
                checked = ResearchAgent.check_reflection(view, reply)
                # Redacted defects replay as absent. Their original classifications are receipt-bound.
                require(checked.get("assessment_errors", {}).keys() == result.get("assessment_errors", {}).keys(),
                        "reflection component applicability drift")
                if "assessment_errors" in checked:
                    checked["assessment_errors"] = result["assessment_errors"]
                require(digest(checked) == digest(result), "reflection assessment drift")
                research_trace.check_assessment(entries[index], result, arm["role"])
            else:
                reply = dict(result)
                reply.pop("request_skill", None)
                reverse = {eid:int(i) for i,eid in view["evidence_index"].items()}
                reply["OBSERVED_FACT"] = [reverse[e] for e in reply["OBSERVED_FACT"]]
            require(digest(reply) == entries[index]["reply_sha256"], "reflection wire drift")
        require(view["outcome"]["experiment_id"] == row["experiment_id"] and
                set(row["structured_reflection"]["OBSERVED_FACT"]) <= set(view["evidence_index"].values()),
                "unbound reflection evidence")


@contextmanager
def _parent(base, folder, t, arm, spec, state, *, readonly):
    from .experiment.assignment import resolve
    root = base.parent.parent
    cell, = spec["cells"]
    require(cell["id"] == t.campaign_id and cell["seed"] == 17 and cell["group"] == "LIVE-C"
            and base == runner.directory(root, cell) and folder == base/t.campaign_id
            and folder.absolute() == folder.resolve() and (base/"knowledge.sqlite3").is_file()
            and (readonly or not any((p/"sealed.json").exists() for p in (root, base, folder))),
            "wrong or sealed LIVE-C root")
    batch, raw = runner.load(root)
    require(digest(batch) == digest(spec), "changed frozen LIVE-C batch")
    original, initial, cfg, replies = resolve(batch, raw, cell)
    _contract(original, initial, cfg, spec)
    store = Store(folder)
    with closing(store.db) as db:
        if readonly:
            db.execute("PRAGMA query_only=ON")
        saved, live = store.load()
        rows = store.history()
        at = lifecycle.cutoff(rows)
        lifecycle.verify_slots(rows, arm["runtime"])
        terminal = lifecycle.terminal(arm["runtime"], live["iterations"]) and at == live["iterations"]
        idle = dict(live, interventions=[*live["interventions"], dict(action="resume", iteration=None)])
        require(saved == t == original and initial == live["study"] and arm == initial["comparison"]
                and replies is None and "replies" not in live and live["active"] is None
                and (state is None or digest(state) in (digest(live), digest(idle)))
                and ((readonly and live["status"] in ("COMPLETED", "FAILED")) or
                     (live["status"] == ("COMPLETED" if terminal else "READY") and live["iterations"] == at))
                and live["inputs"] == spec["inputs"] and live["environment"] == spec["code"]["environment"]
                and live["original"] == Workspace(folder,t).manifest(Path(t.source_dir))
                and live["protocol_hash"] == digest([live["inputs"], asdict(t), live["environment"]])
                and len(rows) == live["iterations"] + 1 <= t.max_iterations + 1
                and not any(r.get("skills_used") for r in rows[:at+1])
                and (len(rows) > at+1 or not live["skill_snapshot"] and not live["used_studies"]),
                "wrong LIVE-C parent or premature exposure")
        memory = Memory(base, db)
        require(db.execute("SELECT count(*) FROM mem.episodes").fetchone()[0] == len(rows)
                and not db.execute("SELECT 1 FROM mem.external_sources").fetchone(), "foreign parent memory")
        research_trace.verify(db, t, live, rows)
        paired._configuration(folder, t, live, initial, cfg, replies)
        paired._meter(folder, t, live, rows, final=True)
        paired._integrity(folder, t, live, rows)
        require(not live_budget.summary(root)["blocked"], "unsettled or exceeded batch budget")
        for r in rows[1:at+1]:
            if not skill_induction.boundary_abstention(r):
                continue
            basis = skill_induction.review_basis(memory, t, live, r["iteration"])
            require(basis == r.get("abstention_basis"), "abstention history drift")
            if basis in ("INCOMPATIBLE_PAIRED_EVIDENCE", "INDUCTION_CONTEXT_LIMIT"):
                require(r.get("distillation_skip") == basis and not r.get("structured_reflection")
                        and not r.get("learned_output"), "ineligible abstention review")
            else:
                reflection = r.get("structured_reflection", {})
                require(reflection.get("skill_decision") or
                        "skill_decision" in reflection.get("assessment_errors", {}), "missing abstention decision")
        frozen = paired._candidate(memory, t, live, rows)
        if len(rows) > at and rows[at].get("learned_output") is not None:
            _wire(arm, rows[at]["llm_calls"][-1], skill_evidence.evidence(memory, t, live, at))
        plan, runs = _plan(t, initial, cfg, spec, frozen, rows)
        yield memory, frozen, plan, runs, rows


def authorize(folder, t, study, config, replies, spec, cell, original, initial):
    """Only experiment.authorization.authorize can turn this successful check into a seed grant."""
    require(spec["cells"] == [cell] and replies is None and t.provider == "deepseek", "invalid LIVE-C child")
    paired._authorize(_parent, folder, t, study, config, replies, spec, cell, original, initial)


def boundary(base, folder, t, arm, spec, state):
    with paired._reconcile(), _parent(base, folder, t, arm, spec, state, readonly=False) as parent:
        memory, frozen, plan, runs, _ = parent
        return paired._cycle(base, memory, frozen, plan, runs, readonly=False)


def verify(base, folder, t, arm, spec, state):
    """Read-only recovery check at round four and at closure; never send requests."""
    with paired._reconcile(), _parent(base, folder, t, arm, spec, state, readonly=True) as parent:
        memory, frozen, plan, runs, rows = parent
        if len(rows) <= lifecycle.cutoff(rows)+1 and state["status"] in ("COMPLETED", "FAILED") and not (base/"study_result.json").exists():
            require(not (state["status"] == "COMPLETED" and lifecycle.terminal(arm["runtime"], state["iterations"])),
                    "unpublished terminal review")
            require(not (base/"studies").exists() and not (base/"study_reservation.json").exists()
                    and paired._record(memory.db, plan) is None, "unpublished LIVE-C study")
            return dict(plan, decision="INCONCLUSIVE", phase="NOT_STARTED", reason="stopped before boundary")
        outcome = paired._cycle(base, memory, frozen, plan, runs, readonly=True)
        verify_followup(state, rows, outcome)
        return outcome


def available(rows):
    """Use the same parent and exclusion rule as the active sampler proposal view."""
    parent = next(r for r in reversed(rows) if r["promotion_status"] in ("BASELINE", "PROMOTED"))
    attempted = [r.get("change") for r in rows if r.get("parent_commit") == parent["git_commit"]]
    options = (ablation.bpr_options(parent["method"], parent["numeric_settings"], parent["sampling_contrast"],
                                      parent.get("training_config"))
               if parent.get("research_space") == ablation.BPR_SPACE else sampling.options(parent["method"]))
    remaining = [c for c in options if c not in attempted]
    # Count numbered choices plus design families, never pretend to enumerate continuous values.
    if parent.get("research_space") == ablation.BPR_SPACE:
        remaining.extend(dict(design_family=k) for k in sampling.DESIGNS)
    return remaining


def opportunities(rows, checkpoints, outcome):
    # The post-activation denominator counts real choices, never unused round slots.
    remaining = len(available(rows)) if rows and rows[0]["promotion_status"] == "BASELINE" else None
    if outcome["decision"] != "VALIDATED":
        status = "NOT_VALIDATED"
    elif not checkpoints:
        status = "NO_OPPORTUNITY" if remaining == 0 else "NOT_OBSERVED"
    else:
        status = "OBSERVED"
    return dict(status=status, remaining_contrasts=remaining, rounds=len(checkpoints),
                multiple_choices=sum(c["choices"] > 1 for c in checkpoints),
                delivered=sum(bool(c["visible"]) for c in checkpoints),
                declared=sum(bool(c["claimed"]) for c in checkpoints),
                measured=sum(c["measured"] for c in checkpoints),
                declared_and_measured=sum(bool(c["claimed"]) and c["measured"] for c in checkpoints))


def verify_followup(state, rows, outcome):
    """Distinguish authorization, actual delivery, and claimed adoption, even on abstentions."""
    rt = state["study"]["comparison"]["runtime"]
    require(outcome["cycle"] == VERSION and outcome["runtime_sha256"] == digest(rt)
            and outcome["synthetic"] is (not rt["live"]) and outcome["batch"] == state["study"]["batch"],
            "foreign follow-up outcome")
    start = lifecycle.cutoff(rows) + 1
    active = outcome["decision"] == "VALIDATED" and len(rows) > start
    advice = [dict(outcome["allocation"]["B"][0], confidence=.75)] if active else []
    require(state["skill_snapshot"] == advice and state["used_studies"] == ([outcome["study_id"]] if active else []),
            "incorrect LIVE-C follow-up snapshot")
    checkpoints = []
    for i, row in enumerate(rows[start:], start):
        choices = available(rows[:i])
        change = row.get("change")
        valid = change in choices
        if ablation.generated(change):
            valid = (dict(design_family=change["variable"]) in choices and
                     all(ablation.canonical(old["change"]) != ablation.canonical(change)
                         for old in rows[:i] if old.get("parent_commit") == row["parent_commit"]
                         and ablation.generated(old.get("change"))))
        require(choices and (not row.get("submission") or valid),
                "unavailable follow-up contrast")
        visible = visible_advice(row, advice)
        trace = research_trace._skills(row, runtime=True)
        require(trace == row["research_trace"]["skills"] and not trace["requested"] and not trace["candidates"]
                and (trace["visible"] or []) == [[s["skill_id"], s["version"]] for s in visible]
                and (row.get("submission") or not row["trials"] and not row.get("git_commit")),
                "follow-up visibility drift")
        checkpoints.append(dict(iteration=row["iteration"], allocated=active, visible=trace["visible"],
                                claimed=trace["claimed"], submitted=bool(row.get("submission")),
                                choices=len(choices), measured=bool(row["trials"]) and
                                row["execution_status"] == "SUCCESS" and
                                [t["seed"] for t in row["trials"]] == row["random_seeds"]))
    return checkpoints
