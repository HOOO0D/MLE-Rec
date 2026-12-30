"""Budgeted research views. All measurements and reference IDs originate in the Harness."""
import re
from dataclasses import dataclass
from pathlib import Path
import json

from .schemas import Record, TaskSpec, dump, number, require
from .mutation import MutationPolicy, FILE, VARIANTS
from . import paper_evidence, sampling, scoring
from .diagnostics import P7_VERSION

H_TEXT = ("observation", "suspected_mechanism", "target_component", "proposed_intervention", "uncertainty")
H_LIST = ("evidence_ids", "alternative_explanations", "predicted_outcomes", "falsification_conditions", "assumptions")
P_TEXT = ("primary_metric", "success_criteria", "failure_criteria", "estimated_cost")
P_LIST = ("controlled_variables", "diagnostic_targets", "secondary_metrics")
REFLECTION = ("OBSERVED_FACT", "INTERPRETATION", "HYPOTHESIS", "INCONCLUSIVE")


def shape(text, arrays):
    return {**{k: "string" for k in text}, **{k: ["string"] for k in arrays}}


PROPOSAL = dict(status="PROPOSED", hypothesis=shape(H_TEXT, H_LIST),
                experiment_plan=shape(P_TEXT, P_LIST),
                change=dict(file="string", variable="string", value=1),
                novelty_check=shape(("difference_from_prior_attempts", "justification"),
                                    ("related_experiment_ids",)))
PLAN_SCHEMA = 'Return exactly one JSON object. Schema (replace placeholders): ' + json.dumps(PROPOSAL)
PLAN_RULES = (
    'State a testable mechanism, concrete predictions, alternative and rejection condition. '
    'Use only AVAILABLE evidence_ids from this context. EV:champion always denotes the supplied '
    'champion validation metrics. Never invent measurements. Match task metric names exactly. '
    'Use [] for unrelated experiment IDs. Justify any repeated direction with a concrete difference. '
    'If no defensible edit, return only {"status":"NO_OP","reason":"..."} or '
    '{"status":"INSUFFICIENT_EVIDENCE","reason":"..."}.'
)
PLAN_PROMPT = (PLAN_SCHEMA +
    '. Select one changed numeric literal only from editable, preserving integer types and constraints. ' +
    PLAN_RULES)
SCORE_PROMPT = (PLAN_SCHEMA +
    '. Follow score_contract for one change. Set target_component to change.variable. ' + PLAN_RULES)
REFLECT_PROMPT = (
    'Return only JSON with OBSERVED_FACT (array of available evidence IDs only), INTERPRETATION, '
    'HYPOTHESIS and INCONCLUSIVE (each a string). Discuss paired changes and uncertainty. '
    'Correlation does not establish causation. Do not infer convergence from a short trace.'
)
ARCH_PROMPT = (
    "Return only a compact JSON object, no markdown. Use one short sentence per field and "
    "one entry per nonempty list. Replace placeholders in this schema: " +
    json.dumps(dict(PROPOSAL, change=dict(file=FILE, variable="component", value="string"))) +
    ". Set change.file to components.py and both change.variable and hypothesis.target_component "
    "to the same exact authorized component name. "
    "Set change.value to a registered variant name for L1, or a short mechanism description for L2. "
    "Use AVAILABLE evidence IDs, exact task metric names, and [] if there are no related experiments. "
    "Propose a single testable local change using pointwise tensor arithmetic and no new parameters. "
    "For abstention return only status NO_OP or INSUFFICIENT_EVIDENCE and reason."
)
PATCH_PROMPT = (
    'Return exactly JSON {"replacement_source":"def ...","expected_behavior":["..."],"risk_assessment":"..."}. '
    "The Harness binds these fields to patch_template. Preserve the signature verbatim. "
    "Use a single Python function with exactly one return expression, all arguments, numeric constants "
    "of absolute value <=32, + - * / and listed one-argument pointwise calls. No imports, comments, "
    "indexing, control flow, additional functions or new parameters. Never pass a second argument "
    "or keywords, including activation slopes. Preserve tensor shape and dtype. "
    "Implement only the stated hypothesis. If repairing, retain the original mechanism and scope."
)


def length(value):
    return len(dump(value).encode("utf-8"))


def basic_context(task, champion, memory, structure, remaining, repair=None):
    return dict(task={k: getattr(task, k) for k in (
        "task_name", "task_type", "backbone_name", "dataset_name", "primary_metric",
        "secondary_metrics", "metric_direction", "min_delta", "min_seed_wins")},
        champion={k: champion.get(k) for k in ("experiment_id", "primary_metric", "secondary_metrics")},
        **memory, budget=remaining, structure=structure, previous_problem=repair)


def evidence(row, key, value, artifact, method, scope, seed=None, status=None):
    eid = row["experiment_id"]
    return dict(evidence_id=f"EV:{eid}:{seed if seed is not None else 'all'}:{key}",
                source_artifact=artifact, experiment_id=eid, seed=seed,
                measurement_scope=scope, measurement_method=method, value=value,
                availability_status=status or ("AVAILABLE" if value is not None else "UNAVAILABLE"))


def measurements(row: Record, profile: dict | None):
    eid = row["experiment_id"]
    if profile:
        values = {k: v for k, v in profile["values"].items() if not k.endswith("_distribution")}
        values["dataset_hash"] = profile["dataset_hash"]
    else:
        values = None
    yield "dataset_profile", evidence(row, "data", values, "dataset_profile.json",
        profile["methods"] if profile else "no dataset profile", "training + manifest counts")
    yield "verification", evidence(row, "gates",
        {g: dict(status=v["status"], failed_checks=v["failed_checks"]) for g, v in row["verification"].items()},
        f"{eid}/verification.json", "Harness G0-G4", "experiment")
    yield "training_diagnostics", evidence(row, "within-epoch-validation", None, None,
        "No periodic evaluation scheduled", "training", status="NOT_APPLICABLE")
    for seed in row["random_seeds"]:
        d = row.get("diagnostics", {}).get(str(seed), {})
        for key, method in (
                ("training_diagnostics", "weighted epoch loss, last 8 epochs, cumulative peak MiB"),
                ("gradient_statistics", "mean of FP32 samples after backward before step, every 50 steps from 1"),
                ("embedding_statistics", "final weights, sample <=512 rows per table, population std"),
                ("evaluation_diagnostics", "validation only, fixed candidates, margin vs mean negative")):
            value = d.get(key)
            if key == "evaluation_diagnostics" and value and value.get("version") == P7_VERSION:
                method = "Search full unseen top 10, user means by activity, target recall by popularity"
            if key == "training_diagnostics" and value:
                value = dict(value, epochs=value["epochs"][-8:])
            artifact = d.get("eval_artifact" if key == "evaluation_diagnostics" else "train_artifact")
            yield key, evidence(row, key, value, artifact, method, "one trial", seed)
    for ref, comp in row.get("comparisons", {}).items():
        compact = {k: v for k, v in comp.items() if k not in (
            "gradient_statistics_delta", "embedding_statistics_delta", "group_metric_delta")}
        for field, metric in (("gradient_statistics_delta", "global_gradient_l2_norm"),
                              ("embedding_statistics_delta", "norm_mean"),
                              ("group_metric_delta", "NDCG@10")):
            if field in comp:
                compact[field] = {seed: (values.get(metric) if metric in values else
                    {k: v[metric] for k, v in values.items() if isinstance(v, dict) and metric in v})
                    for seed, values in comp[field].items() if values}
        yield "experiment_comparison", evidence(row, "vs-"+ref, compact, f"{eid}/comparison.json",
            "experiment minus reference on paired seeds only", "same campaign",
            status="NOT_COMPARABLE" if comp["status"] == "NOT_COMPARABLE" else "AVAILABLE")


@dataclass
class ResearchContext:
    task: TaskSpec
    root: Path

    def build(self, champion, memory, structure, remaining, repair=None, *, current=None):
        basic = basic_context(self.task, champion, memory, structure, remaining, repair)
        if self.task.context_mode == "BASIC_CONTEXT" and current is None:
            require(length(basic) <= self.task.context_bytes, "basic context exceeds byte budget")
            return basic
        row = current or champion
        profile = self.root / "dataset_profile.json"
        data = json.loads(profile.read_text(encoding="utf-8")) if self.task.collect_diagnostics and profile.exists() else None
        ctx = dict(task_specification=dict(basic["task"], random_seeds=self.task.random_seeds),
                   champion_summary=basic["champion"], backbone_structure=structure,
                   remaining_budget=remaining, previous_problem=repair, active_skills=memory["skills"],
                   recent_experiments=[], retrieved_memory={}, dataset_profile=[], training_diagnostics=[],
                   gradient_statistics=[], embedding_statistics=[], evaluation_diagnostics=[],
                   experiment_comparison=[], verification=[])
        if current:
            ctx["outcome"] = {k: current.get(k) for k in (
                "experiment_id", "promotion_status", "failure_type", "change", "hypothesis", "novelty")}
            ctx["outcome"]["scores_by_seed"] = {str(t["seed"]): t["metrics"] for t in current["trials"]}
        cap = self.task.context_bytes
        policy = MutationPolicy.parse(self.task)
        if self.task.mutation_mode == sampling.VERSION and current is None:
            from . import ablation
            if champion.get("research_space") == ablation.BPR_SPACE:
                ctx["training_contract"] = ablation.bpr_contract(champion, self.task.training_config)
                ctx["legal_changes"] = ablation.bpr_options(champion["method"], champion["numeric_settings"],
                                                           champion["sampling_contrast"], self.task.training_config)
            else:
                ctx["training_contract"] = sampling.contract(champion)
                ctx["legal_changes"] = sampling.options(champion["method"]) if champion["sampling_contrast"] else []
                ctx["backbone_structure"] = {k:dict(editable={},fixed=v["editable"]) for k,v in structure.items()}
        if self.task.mutation_mode == scoring.VERSION and current is None:
            ctx["score_contract"] = scoring.contract(champion["score_spec"])
            ctx["score_contract"]["dimension"] = structure[scoring.MODEL]["editable"]["DIM"]
            ctx["score_contract"]["batch_size"] = self.task.training_config["batch_size"]
            ctx["score_contract"]["items"] = self.task.training_config["n_items"]
        if policy.level != "L0":
            ctx["mutation_policy"] = dict(level=policy.level, components={
                k: list(VARIANTS[k]) if policy.level == "L1" else "local function"
                for k in policy.components})
        if length(ctx) > cap:
            ctx["backbone_structure"] = {f: {"editable": v["editable"]} for f, v in structure.items()}
        require(length(ctx) <= cap, "mandatory context exceeds byte budget")
        def add(seq, value):
            seq.append(value)
            if length(ctx) > cap:
                seq.pop()
        for key, ev in measurements(row, data):
            add(ctx[key], ev)
        if current is not None:
            ctx["experiment_comparison"].sort(key=lambda ev:
                ev["value"].get("reference") != champion["experiment_id"])
        for old in reversed(memory["recent"]):
            add(ctx["recent_experiments"], {k: old.get(k) for k in (
                "experiment_id", "hypothesis", "modification_summary", "promotion_status", "failure_type")})
        for k in ("failures", "experiments", "semantic", "external"):
            if not memory[k]:
                continue
            ctx["retrieved_memory"][k] = []
            for item in memory[k]:
                add(ctx["retrieved_memory"][k], item)
            if not ctx["retrieved_memory"][k]:
                del ctx["retrieved_memory"][k]
        require(length(ctx) <= cap, "context overflow")
        return ctx


def search_citations(ctx):
    """Bind only the paired records in this LIVE-A view, never arbitrary input strings."""
    if "search_scope" not in ctx:
        return {}
    scope = ctx["search_scope"]
    parent = ctx["champion_summary"]["experiment_id"]
    turn = scope["turn"]
    tag = scope["tag"]
    require(type(turn) is int and 1 <= turn <= 5 and type(tag) is str and
            re.fullmatch("[0-9a-f]{20}", tag) and re.fullmatch("LIVE-A_17-000[0-4]", parent)
            and int(parent[-1]) < turn and "training_contract" not in ctx, "foreign Search scope")
    mapping = {}
    for current, item in [(False, item) for item in ctx["recent_experiments"]] + (
            [(True, ctx["outcome"])] if "outcome" in ctx else []):
        if "search_check" not in item and "search_result" not in item:
            require("evidence_id" not in item, "unbound Search evidence")
            continue
        eid = item["experiment_id"]
        require(re.fullmatch("LIVE-A_17-000[1-5]", eid) and
                not any(item.get(k) for k in ("hidden", "sealed")) and
                (int(eid[-1]) == turn if current else int(parent[-1]) < int(eid[-1]) < turn)
                and ("search_result" not in item or item["search_result"]["parent"] == parent),
                "out-of-scope Search evidence")
        kind = "outcome" if current else "recent"
        expected = f"EV:{kind}:{eid}:{tag}"
        require(item.get("evidence_id") == expected and expected not in mapping, "invalid Search evidence")
        mapping[expected] = eid
    return mapping


def available_ids(ctx):
    result = {"EV:champion"} if ctx.get("champion_summary", ctx.get("champion", {})).get(
        "primary_metric") is not None else set()
    for key in ("dataset_profile", "training_diagnostics", "gradient_statistics", "embedding_statistics",
                "evaluation_diagnostics", "experiment_comparison", "verification"):
        result.update(ev["evidence_id"] for ev in ctx.get(key, []) if ev["availability_status"] == "AVAILABLE")
    for seq in [ctx.get("active_skills", []), *ctx.get("retrieved_memory", {}).values()]:
        result.update(item["evidence_id"] for item in seq if isinstance(item, dict)
                      and item.get("evidence_id", "").startswith("EV:memory:"))
    if ctx.get("previous"):
        result.add("EV:previous")
    result.update(ctx.get("action_evidence", {}))
    result.update(search_citations(ctx))
    if "feedback" in ctx:
        facts = ctx["feedback"]
        for record in [facts["current"], *facts["prior"]]:
            if record.get("measured"):
                result.add("EV:" + record["experiment"] + ":all:search")
    return result


def citations(ctx, result, ids, *, external=()):
    require(isinstance(ids, list) and ids and all(isinstance(i, str) for i in ids),
            "evidence IDs required")
    mentioned = set(re.findall(r"EV:[A-Za-z0-9_:-]+", dump(result)))
    require((set(ids) | mentioned) <= available_ids(ctx) | set(external), "unknown or unavailable evidence ID")


def check_fields(obj, text, arrays):
    require(isinstance(obj, dict) and set(obj) == set(text) | set(arrays), "invalid structured fields")
    for k in text:
        require(isinstance(obj[k], str) and obj[k].strip(), "empty " + k)
    for k in arrays:
        require(isinstance(obj[k], list) and all(isinstance(x, str) and x.strip() for x in obj[k])
                and (obj[k] or k in ("secondary_metrics", "related_experiment_ids")), "invalid " + k)


def delivered_episodes(ctx):
    if "inquiry" not in ctx:
        return set()
    directory = ctx.get("history_directory", [])
    wanted = ctx["inquiry"].get("request", {}).get("parameters", {}).get("rounds", [])
    selected = {directory[n-1] for n in wanted if type(n) is int and 1 <= n <= len(directory)}
    return {v["value"]["id"] for v in ctx.get("action_evidence", {}).values()
            if v.get("tool") == "episode" and v.get("status") == "OK" and
            (v.get("value") or {}).get("id") in selected}


def proposal(t, ctx, result):
    require(isinstance(result, dict), "invalid proposal")
    if t.mutation_mode in (scoring.VERSION, sampling.VERSION):
        require(length(result) <= 8192, "proposal too large")
    status = result.get("status")
    if status in ("NO_OP", "INSUFFICIENT_EVIDENCE"):
        check_fields(result, ("status", "reason"), ())
        require(not re.search("EV:", result["reason"]), "uncited evidence in abstention")
        return dict(proposal_status=status, structured_proposal=result, plan=result["reason"])
    require(status == "PROPOSED" and set(result) == set(PROPOSAL), "invalid proposal status")
    h, p, n, change = (result[k] for k in ("hypothesis", "experiment_plan", "novelty_check", "change"))
    require(isinstance(h, dict), "invalid hypothesis")
    claim = "external_claim" in h
    adoption = "adopted_skills" in h
    extra = ()
    if ctx.get("method_evidence") == paper_evidence.VERSION:
        require(t.mutation_mode == sampling.VERSION and t.provider == "deepseek" and claim and not adoption,
                "paper evidence requires a cited live sampler proposal")
        extra = paper_evidence.EXTRA
    fields = h
    if ctx.get("intent_protocol"):
        from .decision import intent
        require(ctx["intent_protocol"] == intent.VERSION and isinstance(change, dict)
                and set(change) == {"file", "variable", "value"}, "invalid intervention declaration")
        fields = dict(h, proposed_intervention=dump(intent.declaration(h, change)))
    check_fields(fields, H_TEXT + extra + (("external_claim",) if claim else ()),
                 H_LIST + (("adopted_skills",) if adoption else ()))
    if adoption:
        visible = {f"{a['skill_id']}@{a['version']}" for a in ctx.get("active_skills", [])
                   if a.get("strategy") == "LEARNED_V1"}
        claims = h["adopted_skills"]
        require(set(claims) <= visible and len(set(claims)) == len(claims), "unknown learned skill")
    check_fields(p, P_TEXT, P_LIST)
    check_fields(n, ("difference_from_prior_attempts", "justification"), ("related_experiment_ids",))
    past = ctx.get("recent_experiments", ctx.get("recent", []))
    known = {r["experiment_id"] for r in past}
    if ctx.get("previous"):
        known.add(ctx["previous"]["id"])
    known.update(ev["value"]["id"] for ev in ctx.get("action_evidence",{}).values()
                 if ev.get("tool") == "recall" and ev.get("value"))
    # A P24 directory lists possibilities. Only an actually delivered episode confers a reference.
    known.update(delivered_episodes(ctx))
    known.update(r["id"] for r in ctx.get("retrieved_memory", ctx).get("experiments", []))
    known.add(ctx.get("champion_summary", ctx.get("champion", {})).get("experiment_id"))
    require(set(n["related_experiment_ids"]) <= known, "unknown prior experiment")
    external = [e for e in h["evidence_ids"] if e.startswith("EV:external:")]
    if external or claim:
        require(getattr(t, "provider", None) != "deepseek" or ctx.get("method_evidence") == paper_evidence.VERSION,
                "unauthorized paper citation")
        require(claim and len(h["external_claim"]) <= 400 and len(external) == 1
                and "EV:champion" in h["evidence_ids"]
                and external == [x["evidence_id"] for x in ctx.get("external_evidence", [])
                                 if x["status"] == "AVAILABLE"], "forbidden external citation")
    citations(ctx, result, h["evidence_ids"], external=external)
    if "method_evidence" in ctx:
        from .method_evidence import validate
        validate(ctx,result)
    require(p["primary_metric"] == t.primary_metric and p["secondary_metrics"] == t.secondary_metrics,
            "metric mismatch")
    require(isinstance(change, dict) and set(change) == {"file", "variable", "value"}
            and all(isinstance(change[k], str) for k in ("file", "variable")), "invalid edit")
    file, variable = change["file"], change["variable"]
    policy = MutationPolicy.parse(t)
    if t.mutation_mode == sampling.VERSION:
        from . import ablation
        contract = ctx["training_contract"]
        if contract.get("research_space") == ablation.BPR_SPACE:
            require(t.provider == "deepseek" and "method_evidence" not in ctx and h["target_component"] == variable,
                    "inconsistent BPR target")
            ablation.transition(change, contract["parent"], contract["settings"], contract["contrast"], t.training_config)
            require(ablation.permitted(change, ctx), "unavailable BPR change")
        else:
            require(h["target_component"] == sampling.VARIABLE, "inconsistent sampling target")
            change = sampling.change_for(change, contract["parent"])
            require(change in ctx["legal_changes"], "unavailable sampling change")
    elif t.mutation_mode == scoring.VERSION:
        require(h["target_component"] == variable, "inconsistent BPR target")
        change = scoring.change_for(change, ctx["backbone_structure"][scoring.MODEL]["editable"],
                                    ctx["score_contract"]["parent"], t.training_config)
    elif policy.level == "L0":
        require(number(change["value"]), "invalid numeric edit")
        require(variable in t.allowed_modifications.get(file, []), "forbidden edit")
        old = ctx.get("backbone_structure", ctx.get("structure"))[file]["editable"][variable]
        require(change["value"] != old and (type(old) is not int or type(change["value"]) is int),
                "unchanged or ill-typed edit")
    else:
        require(file == FILE and variable in policy.components and h["target_component"] == variable
                and isinstance(change["value"], str)
                and 0 < len(change["value"]) <= 512, "forbidden component")
        if policy.level == "L1":
            require(change["value"] in VARIANTS[variable], "forbidden variant")
    return dict(proposal_status=status, structured_proposal=result, change=change,
                hypothesis=h["observation"] + " " + h["suspected_mechanism"],
                modification_summary=fields["proposed_intervention"], plan=dump(p))


VERDICTS = ("SUPPORTED", "CONTRADICTED", "INSUFFICIENT_EVIDENCE")


# Closed labels only. Do not propagate submitted field names, values or free text.
_JUDGMENT_ERRORS = ("missing", "null", "type", "extra", "label_missing", "label_null",
                    "label_type", "label_case", "label_enum", "reason_missing",
                    "reason_null", "reason_type", "reason_length", "reason_reference",
                    "invalid_rounds", "unbound_reason")
JUDGMENT_CODES = {
    field + " " + defect: field.upper() + "_" + defect.upper()
    for field in ("negative_evidence", "skill_decision") for defect in _JUDGMENT_ERRORS
}


def _judgment(value, field, label, allowed):
    from .egress import _text
    require(value is not None, field + " null")
    require(type(value) is dict, field + " type")
    require(label in value, field + " label_missing")
    require("reason" in value, field + " reason_missing")
    require(len(value) == 2, field + " extra")
    choice = value[label]
    require(choice is not None, field + " label_null")
    require(type(choice) is str, field + " label_type")
    if choice not in allowed:
        require(not (choice.isascii() and choice.upper() in allowed), field + " label_case")
        raise ValueError(field + " label_enum")
    reason = value["reason"]
    require(reason is not None, field + " reason_null")
    require(type(reason) is str, field + " reason_type")
    _text(reason)
    require(8 <= len(reason.strip()) <= 360, field + " reason_length")
    require("EV:" not in reason, field + " reason_reference")
    return value


ASSESSMENT = "component-assessment-v2"
_VERDICT_CODES = {
    "missing prediction verdict": "PREDICTION_VERDICT_MISSING",
    "null prediction verdict": "PREDICTION_VERDICT_NULL",
    "wrong prediction verdict type": "PREDICTION_VERDICT_TYPE",
    "wrong prediction verdict case": "PREDICTION_VERDICT_CASE",
    "invalid prediction verdict enum": "PREDICTION_VERDICT_ENUM",
}
_FIELDS = {
    "prediction_verdict": ("prediction_verdict",),
    "negative_evidence": ("negative_scope", "negative_reason"),
    "skill_decision": ("induction_choice", "induction_reason"),
}


def _part(field, values):
    if field == "prediction_verdict":
        require(field in values, "missing prediction verdict")
        verdict = values[field]
        require(verdict is not None, "null prediction verdict")
        require(type(verdict) is str, "wrong prediction verdict type")
        if verdict not in VERDICTS:
            require(not (verdict.isascii() and verdict.upper() in VERDICTS), "wrong prediction verdict case")
            raise ValueError("invalid prediction verdict enum")
        return verdict
    require(values, field + " missing")
    obj = {key.split("_", 1)[1]: value for key, value in values.items()}
    if field == "skill_decision":
        return skill_decision(obj)
    return _judgment(obj, field, "scope", ("REUSABLE", "LOCAL_ONLY", "INSUFFICIENT_EVIDENCE"))


def assessment_fields(ctx, reply):
    """Consume only applicable fields. Unexpected keys remain for strict core validation."""
    from .knowledge import experience
    fb = ctx["feedback"]
    needed = dict(prediction_verdict=fb.get("original") is not None,
                  negative_evidence=bool(fb.get("negative_iterations")),
                  skill_decision=bool(ctx.get("may_learn")))
    result, errors = {}, {}
    for name, required in needed.items():
        if not required:
            continue
        values = {k: reply.pop(k) for k in _FIELDS[name] if k in reply}
        explicit = name == "negative_evidence" and fb.get("binding") in (experience.PROTOCOL, experience.SCOPED)
        rounds = reply.pop("negative_rounds", None) if explicit else None
        try:
            part = _part(name, values)
            if explicit:
                if fb["binding"] == experience.SCOPED:
                    experience.limitation(part["reason"])
                part["rounds"] = experience.select(rounds, fb["negative_iterations"], part["reason"])
            result[name] = part
        except ValueError as exc:
            # Security failures, unrecognized exceptions and bad citations must propagate.
            code = (_VERDICT_CODES if name == "prediction_verdict" else JUDGMENT_CODES).get(str(exc))
            if not code or code.endswith("_REFERENCE"):
                raise
            errors[name] = code
    if errors:
        result["assessment_errors"] = errors
    return result


def component_audit(result):
    """Bind accepted components separately. Rejected values are never retained."""
    from .skills import digest
    errors = result.get("assessment_errors", {})
    require(type(errors) is dict and ("assessment_errors" not in result or errors)
            and errors.keys() <= _FIELDS.keys() and not errors.keys() & result.keys(),
            "invalid component errors")
    parts = {"reflection": dict(status="VALID", sha256=digest({k: result[k] for k in REFLECTION}))}
    for name in _FIELDS:
        if name in errors:
            code = errors[name]
            allowed = _VERDICT_CODES.values() if name == "prediction_verdict" else JUDGMENT_CODES.values()
            require(code in allowed and code.startswith(name.upper() + "_") and not code.endswith("_REFERENCE"),
                    "invalid component code")
            parts[name] = dict(status="INVALID", code=code)
        elif name in result:
            parts[name] = dict(status="VALID", sha256=digest(result[name]))
        else:
            parts[name] = dict(status="NOT_APPLICABLE")
    return dict(version=ASSESSMENT, status="PARTIAL" if errors else "COMPLETE", parts=parts)


def assessment_wire(result, indices):
    """Recover only accepted wire fields; no rejected content is reconstructed."""
    reverse = {eid:int(i) for i,eid in indices.items()}
    wire = {k: result[k] for k in REFLECTION}
    wire["OBSERVED_FACT"] = [reverse[e] for e in result["OBSERVED_FACT"]]
    for field, keys in _FIELDS.items():
        if field not in result:
            continue
        if field == "prediction_verdict":
            wire[field] = result[field]
        else:
            wire.update({k:result[field][k.split("_", 1)[1]] for k in keys})
    if "rounds" in result.get("negative_evidence", {}):
        wire["negative_rounds"] = result["negative_evidence"]["rounds"]
    return wire


def skill_decision(value):
    return _judgment(value, "skill_decision", "choice",
                     ("REQUEST_INDUCTION", "DECLINE_INDUCTION", "INSUFFICIENT_EVIDENCE"))


def reflection(ctx, result):
    check_fields(result, REFLECTION[1:], REFLECTION[:1])
    citations(ctx, result, result["OBSERVED_FACT"])
    return result
