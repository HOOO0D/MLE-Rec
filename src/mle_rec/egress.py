"""Positive projections of P7 research views. Never serialize a raw Harness subtree."""
import json
import re
import unicodedata

from . import ablation, context, sampling, scoring
from .diagnostics import P7_VERSION
from .schemas import number, require
from .skills import digest

METRICS = ("NDCG@10", "Recall@10", "Hit@10")
GATES = ("G0", "G1", "G2", "G3")
DECISIONS = ("BASELINE", "PROMOTED", "REJECTED", "FAILED", "SKIPPED")
FAILURES = (None, "PROTOCOL_FAILURE", "SEMANTIC_FAILURE", "EXECUTION_FAILURE", "TRAINING_FAILURE",
            "PERFORMANCE_FAILURE", "DUPLICATE_EXPERIMENT", "RESOURCE_FAILURE", "INFRASTRUCTURE_FAILURE")
STATUS = ("OK", "CLIPPED", "EMPTY", "UNAVAILABLE")
# Public scientific prose is not an arbitrary string transport. This is additional
# defense for the small set of text leaves, not the schema or provenance boundary.
_PRIVATE = re.compile(
    r"[\x00-\x1f\\`]|://|(?:^|[^\w])/(?!\s)|[a-z]:/|\.{2}/|"
    r"(?:^|[^a-z])(?:sk-|bearer\b|authorization|api[_ -]?key|credential|password|secret|"
    r"access[_ -]?token|auth[_ -]?token|private[_ -]?key|reasoning[_ -]?content|chain.of.thought|"
    r"auth\s*[:=]|token\s*[:=]|cookie\s*[:=]|(?:test|confirm(?:ation)?)\s*[:=])|"
    r"<\s*/?\s*(?:think|reason|analysis)|\b(?:def|class|import)\s+\w|\b(?:exec|eval|print|open)\s*\(|"
    r"\b(?:user[_ -]?id|item[_ -]?id|raw[_ -]?data|(?:test|confirm(?:ation)?)[_ -]?"
    r"(?:set|split|path|labels|results?|scores?|metrics?|ndcg))\b", re.I)


def _text(value):
    require(type(value) is str and len(value) <= 4096 and value.isprintable()
            and not _PRIVATE.search(unicodedata.normalize("NFKC", value)), "nonpublic text")
    return value


def check_public_reply(value):
    if type(value) is str:
        _text(value)
    elif type(value) is dict:
        for k, v in value.items():
            _text(k)
            check_public_reply(v)
    elif type(value) is list:
        for v in value:
            check_public_reply(v)


def _one(value, options):
    require(any(type(value) is type(x) and value == x for x in options), "unknown public value")
    return value


def _match(value, pattern):
    require(type(value) is str and re.fullmatch(pattern, value), "invalid public identifier")
    return value


def _num(value):
    require(number(value), "expected finite number")
    return value


def _numbers(data, names):
    require(type(data) is dict, "expected named measurements")
    return {k: None if data[k] is None else _num(data[k]) for k in names if k in data}


def _metrics(data):
    result = _numbers(data, METRICS)
    require(len(result) == 3 and None not in result.values(), "missing Search metrics")
    return result


def _settings(raw):
    result = _numbers(raw[scoring.MODEL], ("DIM", "INIT_STD"))
    require(type(result["DIM"]) is int and 1 <= result["DIM"] <= 256 and 0 < result["INIT_STD"] <= 1,
            "invalid BPR settings")
    return {scoring.MODEL: result}


def _change(raw, unit, space=None):
    if not raw:
        return None
    if space == ablation.BPR_SPACE:
        if ablation.generated(raw):
            return ablation.canonical(raw)
        return ablation.registry()[ablation.choice_id(raw)-1]
    if unit != "LIVE-A":
        return dict(file=_one(raw["file"], [sampling.FILE]), variable=_one(raw["variable"], [sampling.VARIABLE]),
                    value=_one(_num(raw["value"]), sampling.DOMAIN))
    if raw["file"] == scoring.FILE:
        return dict(file=scoring.FILE, variable=_one(raw["variable"], ["score"]),
                    value=scoring.normalize(raw["value"])[0])
    return dict(file=_one(raw["file"], [scoring.MODEL]), variable=_one(raw["variable"], ("DIM", "INIT_STD")),
                value=_num(raw["value"]))


def _gates(raw):
    result = {}
    for name in GATES:
        if name in raw:
            entry = raw[name]
            status = entry["status"] if type(entry) is dict else entry
            result[name] = _one(status, ("PASS", "FAIL", "NOT_VERIFIABLE"))
    return result


def _groups(raw):
    result = {}
    for group in ("head", "tail", "active", "less_active"):
        if group not in raw:
            continue
        row = raw[group]
        result[group] = _numbers(row, ("users", "targets", "train_users", "coverage", "share", "recall"))
        if row.get("metrics") is not None:
            result[group]["metrics"] = _metrics(row["metrics"])
        result[group]["missing"] = _one(row.get("missing"), (None, "empty", "fewer than two users"))
    return result


def _diagnosis(row):
    result = _numbers(row, ("epochs", "total_updates", "gradient_l2_mean", "gradient_samples",
                            "activity_cut", "head_items"))
    result["status"] = _one(row["status"], ("NO_COMPLETED_TRAINING", "NOT_COLLECTED",
                                            "NO_SEARCH_RESULT", "AVAILABLE"))
    result["last_epochs"] = [_numbers(e, ("epoch", "loss", "updates")) for e in row.get("last_epochs", [])]
    if result["status"] == "AVAILABLE":
        result.update(search=_metrics(row["search"]), groups=_groups(row["groups"]))
        if "sampling" in row:
            s = row["sampling"]
            result["sampling"] = dict(_numbers(s, ("draws", "mean_train_frequency")),
                                      method=sampling.normalize(s["method"]))
    return result


def _measurement(kind, value):
    if value is None:
        return None
    if kind == "verification":
        return {k: dict(status=v) for k, v in _gates(value).items()}
    if kind == "dataset_profile":
        return _numbers(value, ("number_of_users", "number_of_items", "number_of_interactions", "sparsity",
                                "interaction_density", "mean_interactions_per_user", "sequence_length_median",
                                "sequence_length_p90", "head_item_ratio", "tail_item_ratio", "interaction_concentration"))
    if kind == "training_diagnostics":
        return dict(epochs=[_numbers(x, ("epoch", "training_loss", "optimizer_steps", "learning_rate",
                                        "nonfinite_loss_count")) for x in value["epochs"]])
    if kind == "gradient_statistics":
        return _numbers(value, ("global_gradient_l2_norm", "samples", "mean_absolute_gradient",
                                "max_absolute_gradient", "nonzero_gradient_ratio", "missing_gradient_count"))
    if kind == "embedding_statistics":
        return {name: _numbers(value[name], ("embedding_dimension", "sampled_embedding_count", "norm_mean",
                "norm_std", "near_zero_vector_ratio", "sampled_pairwise_cosine_similarity"))
                for name in ("user_embedding", "item_embedding") if name in value}
    require(kind == "evaluation_diagnostics" and value["version"] == P7_VERSION, "not P7 Search")
    return dict(_numbers(value, ("activity_cut", "head_items")), groups=_groups(value["groups"]))


ACTION_FORMAT = "live-c-refs-v2"


def change_index(legal, space=None):
    """Stable numbers from the frozen domain. Never renumber a filtered menu."""
    result = {}
    for change in legal:
        if space == ablation.BPR_SPACE:
            key = str(ablation.choice_id(change))
            require(key not in result, "duplicate BPR choice")
            result[key] = ablation.registry()[int(key)-1]
            continue
        value = change["value"]
        require(type(value) in (float, int) and value in sampling.DOMAIN and
                change == dict(file=sampling.FILE, variable=sampling.VARIABLE, value=value),
                "invalid sampler menu")
        key = str(1 + sampling.DOMAIN.index(value))
        require(key not in result, "duplicate sampler choice")
        result[key] = dict(change)
    return result


def action_index(visible):
    """No new authority: number only IDs visible on this exact action step."""
    ids = sorted(visible, key=lambda x: (x != "EV:champion", x))
    require(ids and ids[0] == "EV:champion" and len(ids) == len(set(ids)), "unbound action index")
    return {str(n): eid for n, eid in enumerate(ids, 1)}


class _Scope:
    def __init__(self, unit, role, owner, live, space=None):
        require(space is None or unit == "LIVE-C" and space == ablation.BPR_SPACE, "foreign research space")
        self.space = space
        require(unit in ("LIVE-A", "LIVE-B", "LIVE-C") and type(live) is bool, "wrong unit")
        if role == "main":
            require(owner == unit + "_17", "foreign cell")
            self.seeds = [42, 43, 44]
        else:
            require(unit == "LIVE-C" and role in ("A", "B"), "not a validation arm")
            _match(owner, r"v[0-9a-f]{16}" + role)
            self.seeds = [1042, 1043]
        self.condition = None
        self.unit, self.role, self.owner = unit, role, owner
        self.dataset = "MovieLens-100K" if live else "synthetic"
        self.rounds = 3 if role != "main" else 6 if unit == "LIVE-C" else 5

    def experiment(self, value):
        return _match(value, re.escape(self.owner) + rf"-000[0-{self.rounds}]")

    def seeded(self, raw, project):
        require(type(raw) is dict, "expected seed map")
        return {key: project(raw[key]) for key in map(str, self.seeds) if key in raw}

    def prose(self, value):
        text = _text(value)
        for cell in re.findall(r"LIVE-[ABC]_\d+|v[0-9a-f]{16}[AB]", text, re.I):
            require(cell == self.owner, "foreign prose")
        return text

    def recent(self, row):
        require(not any(row.get(flag) for flag in ("hidden", "sealed")), "unavailable episode")
        return dict(experiment_id=self.experiment(row["experiment_id"]),
                    hypothesis=self.prose(row["hypothesis"] or ""),
                    modification_summary=self.prose(row["modification_summary"] or ""),
                    promotion_status=_one(row["promotion_status"], DECISIONS),
                    failure_type=_one(row.get("failure_type"), FAILURES))

    def original_claim(self, raw):
        if raw is None:
            return None
        result = dict(suspected_mechanism=self.prose(raw["suspected_mechanism"]))
        for k in ("predicted_outcomes", "falsification_conditions"):
            require(type(raw[k]) is list and raw[k], "missing scientific claim")
            result[k] = [self.prose(text) for text in raw[k]]
        return result

    def history_detail(self, raw, entry):
        require(self.unit == "LIVE-C" and self.experiment(raw["parent"]) < entry["id"]
                and raw["decision"] == entry["decision"], "misbound history")
        result = dict(original=self.original_claim(raw["original"]), parent=raw["parent"],
                      change=_change(raw["change"], self.unit, self.space), failure=_one(raw["failure"], FAILURES),
                      scores=_checked_scores(raw["scores"], list(map(str, self.seeds))))
        for k in ("interpretation", "alternative", "unresolved"):
            result[k] = self.prose(raw[k]) if raw[k] is not None else None
        return result

    def contrast(self, record, task):
        from statistics import fmean
        eid, parent = (self.experiment(record[k]) for k in ("experiment", "parent"))
        require(parent < eid, "future Search parent")
        seeds = list(map(str, self.seeds))
        metrics = ("frequency", "gradient_l2", "head_recall", "tail_recall")

        def points(raw):
            require(type(raw) is dict and set(raw) <= set(seeds), "foreign feedback seed")
            checked = _checked_scores({s:v["scores"] for s,v in raw.items()}, seeds)
            data = {}
            for seed, scores in checked.items():
                item = raw[seed]
                activity = {k:_metrics(item["activity"][k]) for k in ("active", "less_active")
                            if k in item["activity"]}
                data[seed] = dict(_numbers(item, metrics), scores=scores, activity=activity)
            return data

        ref, measured = points(record["parent_by_seed"]), points(record["measured"])
        require(len(ref) == len(seeds), "missing comparison parent")
        complete = len(measured) == len(seeds)
        deltas = {s:{k:m["scores"][k] - ref[s]["scores"][k] for k in METRICS}
                  for s,m in measured.items()}
        result = dict(experiment=eid, parent=parent, change=_change(record["change"], self.unit, self.space),
                      decision=_one(record["decision"], DECISIONS), failure=_one(record["failure"], FAILURES),
                      parent_by_seed=ref, measured=measured, paired_delta=deltas, complete=complete,
                      search_threshold_met=None, mean_delta=None, wins=None)
        # Recompute coverage from projected Search fields only. A zero is a measurement.
        coverage = {key: [] for key in (*metrics, "active", "less_active")}
        for seed, point in measured.items():
            parent_point = ref[seed]
            for key in metrics:
                if point.get(key) is not None and parent_point.get(key) is not None:
                    coverage[key].append(seed)
            for key in point["activity"].keys() & parent_point["activity"].keys():
                coverage[key].append(seed)
        result["paired_diagnostics"] = coverage
        if measured:
            result["evidence_id"] = "EV:" + eid + ":all:search"
        if complete:
            mean = {k:fmean(m[k] for m in deltas.values()) for k in METRICS}
            wins = sum(m[METRICS[0]] > 0 for m in deltas.values())
            result.update(mean_delta=mean, wins=wins, search_threshold_met=(
                mean[METRICS[0]] >= task["min_delta"] and wins >= task["min_seed_wins"]))
        return result

    def feedback(self, ctx, view):
        from statistics import fmean
        raw, current = ctx["feedback"], view["outcome"]
        parent = view["champion_summary"]
        task = view["task_specification"]
        item = self.contrast(raw["current"], task)
        require(self.unit == "LIVE-C" and item["experiment"] == current["experiment_id"]
                and item["parent"] == parent["experiment_id"] and item["change"] == current["change"]
                and item["decision"] == current["promotion_status"] and item["failure"] == current["failure_type"]
                and current["scores_by_seed"] == {s:v["scores"] for s,v in item["measured"].items()},
                "misbound reflection outcome")
        means = {METRICS[0]:parent["primary_metric"], **parent["secondary_metrics"]}
        require(all(fmean(v["scores"][k] for v in item["parent_by_seed"].values()) == means[k]
                    for k in METRICS), "misbound parent scores")
        review = "abstention_reason" in raw
        i = int(item["experiment"][-4:])
        from .memory import experience
        from .skills import lifecycle
        explicit = "binding" in raw
        if explicit:
            require(raw["binding"] in (experience.PROTOCOL, experience.SCOPED) and self.space and self.role == "main"
                    and not self.condition, "foreign assessment protocol")
        slots = lifecycle.EXTENDED if explicit else lifecycle.DEFAULT
        late = not self.condition and self.space and self.role == "main" and i in slots[1:]
        if late:
            require(type(raw.get("generation_used")) is bool, "unbound generation slot")
        main_boundary = not self.condition and self.role == "main" and (i == 3 or bool(late and not raw["generation_used"]))
        if review:
            reason = self.prose(raw["abstention_reason"])
            require(main_boundary and 8 <= len(reason.strip()) <= 200 and "EV:" not in reason
                    and item["decision"] == "SKIPPED" and item["failure"] is None and not item["measured"]
                    and item["change"] is None and raw["original"] is None and not current["hypothesis"],
                    "invalid abstention feedback")
        boundary = main_boundary and (review or bool(item["measured"]))
        require(ctx.get("may_learn", False) is boundary, "wrong induction boundary")
        expected = [f"{self.owner}-{j:04d}" for j in range(1, i)] if boundary else []
        prior = [self.contrast(r, task) for r in raw["prior"]]
        if late and review:
            ids = {p["experiment"] for p in prior}
            require(len(ids) >= 2, "missing paired history")
            expected = [eid for eid in expected if eid in ids]
        require([v["experiment"] for v in prior] == expected, "foreign induction observations")
        view["feedback"] = dict(current=item, original=self.original_claim(raw["original"]), prior=prior,
                                visible_gates=list(GATES), frequency="mean training frequency of sampled negatives",
                                groups="Head is top 20% by train frequency. Active exceeds median train length.")
        if self.space:
            from .live_cycle import negative_iterations, prediction_audit
            feedback = view["feedback"]
            feedback["assessment"] = context.ASSESSMENT
            if explicit:
                feedback["binding"] = raw["binding"]
            if boundary:
                feedback["negative_iterations"] = negative_iterations(prior)
            if feedback["original"] is not None:
                audit = prediction_audit(item, feedback["original"])
                # Do not hand the model its answer. Deliver the rule and measurements.
                feedback["prediction_audit"] = {k:v for k,v in audit.items() if k != "verdict"}
        if review:
            require(all(p["complete"] and p["change"] and p["decision"] in ("PROMOTED", "REJECTED")
                        for p in prior), "incomplete abstention evidence")
            view["feedback"]["abstention_reason"] = reason
            view["feedback"]["visible_gates"] = []
            view["verification"] = []

    def memory(self, channel, row):
        ident = row["id"]
        require(not any(row.get(flag) for flag in ("hidden", "sealed")), "unavailable episode")
        result = dict(evidence_id=_one(row["evidence_id"], ["EV:memory:" + digest(ident)[:20]]))
        if channel == "experiments":
            result.update(_numbers(row, ("validation_delta",)), id=self.experiment(ident),
                          applicability=_one(row["applicability"], ["SAME_SCOPE"]),
                          decision=_one(row["decision"], DECISIONS), hypothesis=self.prose(row["hypothesis"]),
                          modification=self.prose(row["modification"]))
        elif channel == "failures":
            eid = self.experiment(row["episode"])
            _match(ident, "failure:" + re.escape(eid) + r":[01]")
            result.update(episode=eid, kind=_one(row["kind"], FAILURES),
                          modification=_change(row["modification"], self.unit, self.space))
        elif channel == "semantic":
            _match(ident, r"semantic:[0-9a-f]{64}")
            statement = row["statement"]
            # Memory.distill also writes a structured DATASET_PROFILE. Its local file
            # size and checksum are not evidence authorized for model consumption.
            if isinstance(statement, str) and statement.startswith("{"):
                require(len(statement) <= 480, "oversize dataset profile")
                profile = json.loads(statement)
                require(type(profile) is dict and set(profile) == {"dataset", "task", "train_bytes", "train_sha256"}
                        and profile["dataset"] == self.dataset and profile["task"] == "next_rating_basket"
                        and type(profile["train_bytes"]) is int and profile["train_bytes"] > 0,
                        "invalid dataset profile")
                _match(profile["train_sha256"], r"[0-9a-f]{64}")
                statement = self.dataset + " (next_rating_basket)"
            result.update(statement=self.prose(statement), evidence=[self.experiment(i) for i in row["evidence"]])
        return result

    def skill(self, raw, remaining):
        # C starts empty. Validation B gets an explicit treatment, whereas the
        # main arm must retrieve the activated version after the round-3 boundary.
        require(self.unit == "LIVE-C" and self.role != "A" and raw.get("strategy") == "LEARNED_V1"
                and raw["category"] == "LEARNED" and raw["trust"] == "UNTRUSTED_ADVICE"
                and (self.role == "B" or 0 <= remaining < 3 and "evidence_id" in raw)
                and not any(raw.get(flag) for flag in ("hidden", "sealed")), "foreign skill")
        _match(raw["content_hash"], r"[0-9a-f]{64}")
        _one(raw["confidence"], [.25 if self.role == "B" else .75])
        sid = _match(raw["skill_id"], r"learned-[a-f0-9]{24}")
        require(type(raw["preconditions"]) is list and len(raw["preconditions"]) == 1, "invalid skill trigger")
        result = dict(skill_id=sid, version=_one(raw["version"], [1]), strategy="LEARNED_V1", category="LEARNED",
                      trust="UNTRUSTED_ADVICE", preconditions=[self.prose(x) for x in raw["preconditions"]])
        for field in ("procedure", "expected_outcome", "limitation", "verification"):
            result[field] = self.prose(raw[field])
        if "evidence_id" in raw:
            result["evidence_id"] = _one(raw["evidence_id"], ["EV:memory:" + digest(f"skill:{sid}:1")[:20]])
        return result

    def measurements(self, ctx, view, eid):
        for kind in ("dataset_profile", "verification", "training_diagnostics", "gradient_statistics",
                     "embedding_statistics", "evaluation_diagnostics"):
            view[kind] = []
            for item in ctx.get(kind, []):
                if item["availability_status"] != "AVAILABLE":
                    continue
                seed = _one(item["seed"], [None] if kind in ("dataset_profile", "verification") else self.seeds)
                tag = {"dataset_profile": "data", "verification": "gates"}.get(kind, kind)
                ref = f"EV:{eid}:{seed if seed is not None else 'all'}:{tag}"
                require(item["experiment_id"] == eid and item["evidence_id"] == ref, "misbound measurement")
                value = _measurement(kind, item["value"])
                if value:
                    view[kind].append(dict(experiment_id=eid, evidence_id=ref, availability_status="AVAILABLE",
                                           seed=seed, value=value))

    def outcome(self, raw):
        return dict(experiment=self.experiment(raw["experiment"]), decision=_one(raw["decision"], DECISIONS),
                    gates=_gates(raw["gates"]), failure=_one(raw.get("failure"), FAILURES),
                    change=_change(raw.get("change"), self.unit, self.space))

    def summary(self, data):
        k = self.experiment(data["id"])
        require(not k.endswith("-0000"), "baseline is not an episode")
        return dict(id=k, decision=_one(data["decision"], DECISIONS),
                    change=_change(data["change"], self.unit, self.space),
                    prediction=self.prose(data["prediction"]) if data["prediction"] is not None else None,
                    paired_delta=_num(data["paired_delta"]) if data["paired_delta"] is not None else None)

    def observation(self, entry):
        tools = ["diagnose", "compare", "history", "memory"]
        if getattr(self, "staged", False):
            tools.append("episode")
        if getattr(self, "condition", None) == "M2":
            tools.append("recall")
        tools += ["skills"] if self.unit == "LIVE-C" else ["search", "read"]
        name = _one(entry["tool"], tools)
        result = dict(tool=name, status=_one(entry["status"], STATUS))
        if result["status"] != "OK" or name not in ("history", "diagnose", "compare", "recall", "episode"):
            return result
        raw = entry["value"]
        if name in ("recall","episode"):
            value = self.summary(raw)
            detail = self.history_detail(raw["detail"], value)
            require(detail["change"] == value["change"], "misbound recall")
            layer = ("unmeasured" if value["paired_delta"] is None else
                     "measured_rejection" if value["decision"] == "REJECTED" else "measured")
            result["value"] = dict(value, detail=detail, layer=_one(raw["layer"], [layer]))
            if name == "episode":
                from .live_cycle import prediction_audit
                seeds = list(map(str,self.seeds))
                scores = _checked_scores(raw["parent_scores"], seeds)
                require(set(scores)==set(seeds), "missing parent seeds")
                def points(data):
                    return {k:dict(scores=v) for k,v in data.items()}
                audit = prediction_audit(dict(parent_by_seed=points(scores), measured=points(detail["scores"]),
                                              decision=value["decision"]), detail["original"])
                require(audit["mean_delta"] == value["paired_delta"] and
                        audit["verdict"] == raw["prediction_status"], "misbound paired evidence")
                result["value"].update(parent_scores=scores, prediction_status=audit["verdict"],
                                       abridged=_one(raw["abridged"], (True,False)))
            return result
        if name == "history":
            result["value"] = self.memory("experiments", raw)
            if "detail" in raw:
                result["value"]["detail"] = self.history_detail(raw["detail"], result["value"])
            return result
        value = result["value"] = self.outcome(raw)
        if name == "diagnose":
            value.update(seeds=self.seeded(raw["seeds"], _diagnosis),
                         method="Search top 10. Active above median train length; head top 20% by train frequency. "
                                "Activity user means and popularity target recalls require at least two users.")
        else:
            value["status"] = _one(raw["status"], ("NOT_COMPARABLE", "PAIRED_SEARCH"))
            if "reference" in raw:
                value["reference"] = self.outcome(raw["reference"])
            if value["status"] == "PAIRED_SEARCH":
                value["per_seed_delta"] = self.seeded(raw["per_seed_delta"], _metrics)
        return result

    def induction(self, ctx):
        from .skills import contract as skill_contract
        from .skills import evidence as skill_evidence
        from .skills import lifecycle as skill_lifecycle
        # One generation per campaign, excluding the current observation.
        require(self.unit == "LIVE-C" and self.role == "main" and ctx["parents"] == {}, "invalid induction")
        facts = {}
        window = ctx.get("window", 3)
        late = window in skill_lifecycle.EXTENDED[1:]
        require("window" not in ctx or late and self.space and type(ctx["window"]) is int, "invalid window")
        for ident, item in ctx["experiments"].items():
            eid = self.experiment(ident)
            f = item["fact"]
            iteration = _one(f["iteration"], range(1, window))
            target = [sampling.FILE, sampling.VARIABLE]
            if self.space:
                require(item["target"] in [list(k) for k in ablation.targets()], "unknown induction target")
                target = list(item["target"])
                setting = _change(dict(file=target[0], variable=target[1], value=item["setting"]),
                                  self.unit, self.space)["value"]
            require(eid == f["id"] == f"{self.owner}-{iteration:04d}" and item["target"] == target
                    and item["external"] is None, "unbound induction fact")
            require(f.get("seeds") == self.seeds and all(type(x) is int for x in f["seeds"]),
                    "wrong induction seeds")
            fact = dict(id=eid, iteration=iteration, metric=_one(f["metric"], [METRICS[0]]),
                        value=_num(f["value"]), delta=_num(f["delta"]), direction=_one(f["direction"],
                        ("better", "worse", "flat")), decision=_one(f["decision"], ("PROMOTED", "REJECTED")),
                        failure=_one(f["failure"], FAILURES), seeds=list(self.seeds),
                        wins=_one(f["wins"], range(len(self.seeds) + 1)))
            delta = fact["delta"]
            require(0 <= fact["value"] <= 1 and -1 <= delta <= 1 and
                    fact["direction"] == ("better" if delta > 0 else "worse" if delta < 0 else "flat"),
                    "inconsistent induction statistics")
            facts[eid] = dict(fact=fact, target=target, external=None, setting=setting if self.space else _one(item["setting"], sampling.DOMAIN))
        require(2 <= len(facts) <= window - 1, "insufficient induction facts")
        if self.space:
            require(skill_evidence.compatible(dict(experiments=facts, window=window)), "incompatible induction records")
        return dict(operation=skill_contract.OP, fields=list(skill_contract.FIELDS), experiments=facts, parents={}, **({"window":window} if late else {}),
                    metric_direction="maximize", task="next_rating_basket", backbone="BPR-MF")

    def paper(self, ctx, view):
        from . import paper_evidence, source_http, sources
        view["method_evidence"] = _one(ctx["method_evidence"], [paper_evidence.VERSION])
        if "search" in ctx["tools"]:
            view["tools"]["search"] = dict(source=[paper_evidence.SOURCE], limit="1..5",
                                           query="1..8 public words", words=sorted(sources.WORDS))
        if "untrusted_hits" in ctx:
            hits = view["untrusted_hits"] = []
            for raw in ctx["untrusted_hits"]:
                ident = _match(raw["identifier"], r"PMC[1-9][0-9]{0,11}")
                source = _one(raw["source"], [paper_evidence.SOURCE])
                title, credit = self.prose(raw["title"]), self.prose(raw["credit"])
                rights = _one(raw["rights"], ("cc by", "cc by 3.0", "cc by 4.0", "cc0"))
                version = _one(raw["version"], [digest([ident, title, credit, rights])])
                hits.append(dict(source=source, source_id=_one(raw["source_id"], [source_http.source_id(source, ident)]),
                                 identifier=ident, title=title, credit=credit, rights=rights, version=version,
                                 rank=_one(raw["rank"], range(1, 6)), line=_numbers(raw, ["line"]).get("line")))
        if "read" in ctx["tools"]:
            view["tools"]["read"] = "source_id of retained hit, kind body, start equal to its line, count 1"
        if "read_status" in ctx:
            view["read_status"] = _one(ctx["read_status"], STATUS)
        if ctx.get("external_evidence"):
            item, = ctx["external_evidence"]
            doc, = [x for x in view["untrusted_hits"] if x["source_id"] == item["source_id"]]
            require(view["read_status"] == "OK" and doc["line"] == item["start"], "not a delivered paragraph")
            # The action layer has already checked the pinned snapshot, permissions and actual read receipt.
            paper_evidence._check_body(item, doc)
            view["external_evidence"] = [dict(source_id=doc["source_id"], identifier=doc["identifier"],
                source=doc["source"], version=doc["version"], title=doc["title"], credit=doc["credit"],
                status="AVAILABLE", kind="body", count=1, start=doc["line"], truncated=False,
                trust="UNTRUSTED_REFERENCE", text=self.prose(item["text"]),
                evidence_id=_match(item["evidence_id"], r"EV:external:[0-9a-f]{64}"),
                sha256=_match(item["sha256"], r"[0-9a-f]{64}"),
                content_version=_match(item["content_version"], r"[0-9a-f]{64}"))]

    def actions(self, ctx, view):
        from .decision import intent
        if "intent_protocol" in ctx:
            require(self.unit == "LIVE-C" and self.space == ablation.BPR_SPACE and not self.condition
                    and ctx["intent_protocol"] == intent.VERSION, "foreign intervention protocol")
            view["intent_protocol"] = intent.VERSION
        raw = ctx["training_contract"]
        parent = sampling.normalize(raw["parent"])
        require(raw.get("research_space") == self.space, "training space drift")
        if self.space:
            settings = _settings(raw["settings"])
            record = dict(method=parent, method_sha256=sampling.method_hash(parent),
                          numeric_settings=settings, sampling_contrast=raw["contrast"])
            dims = _numbers(raw["dimensions"], ("n_users", "n_items", "batch_size"))
            require(len(dims) == 3 and all(type(v) is int and 0 < v <= 100000 for v in dims.values()),
                    "invalid BPR settings")
            contract = ablation.bpr_contract(record, dims, raw["attempted_designs"])
            legal = [_change(c, self.unit, self.space) for c in ctx["legal_changes"]]
            allowed = ablation.bpr_options(parent, settings, raw["contrast"], dims)
            require(legal and all(c in allowed for c in legal), "invalid parent menu")
            structure = dict(editable=settings[scoring.MODEL])
        else:
            fixed = _settings(raw["fixed"])
            contract = sampling.contract(dict(method=parent, method_sha256=sampling.method_hash(parent),
                                              numeric_settings=fixed))
            legal = [sampling.change_for(change, parent) for change in ctx["legal_changes"]]
            structure = dict(editable={}, fixed=fixed[scoring.MODEL])
        menu = dict(submit="one structured proposal", abstain="{}", memory="query up to 512 characters",
                    diagnose="id: EV:champion or local experiment, training and Search groups",
                    compare="id: as diagnose, paired Search change vs visible parent",
                    history="id: returned experiment evidence ID")
        if self.unit == "LIVE-C":
            menu["skills"] = menu["memory"]
            if self.condition == "M2":
                menu["recall"] = "round: integer suffix of one history_directory entry"
        self.staged = "inquiry" in ctx
        if self.staged:
            require(self.owner == "LIVE-C_17" and self.condition is None and self.space == ablation.BPR_SPACE,
                    "foreign inquiry")
        evidence = {_match(k, r"EV:action:[0-9a-f]{24}"): self.observation(v)
                    for k, v in ctx["action_evidence"].items()}
        view.update(training_contract=contract, legal_changes=legal, step=_one(ctx["step"], range(1, 7)),
                    observation_protocol=_one(ctx["observation_protocol"], [P7_VERSION]), action_evidence=evidence,
                    backbone_structure={scoring.MODEL: structure},
                    tools={k: v for k, v in menu.items() if k in ctx["tools"]})
        if "last_observation" in ctx:
            last = ctx["last_observation"]
            if "evidence_id" in last:
                key = _one(last["evidence_id"], evidence)
                view["last_observation"] = dict(name=evidence[key]["tool"], status=evidence[key]["status"], evidence_id=key)
            else:
                view["last_observation"] = dict(name=_one(last["name"], (*menu, "search", "read")), status="CLIPPED")
        if self.unit == "LIVE-B":
            self.paper(ctx, view)
        elif self.unit == "LIVE-C":
            if "history_directory" in ctx:
                directory = [self.experiment(eid) for eid in ctx["history_directory"]]
                require(directory == sorted(set(directory)) and not any(i.endswith("-0000") for i in directory),
                        "invalid history directory")
                retrieved = {v["id"] for v in view["retrieved_memory"].get("experiments", [])}
                require(retrieved <= set(directory) and all(v["value"]["id"] in retrieved
                        for v in evidence.values() if v["tool"] == "history" and "value" in v),
                        "unretrieved episode")
                view["history_directory"] = directory
                if self.condition:
                    turn = _one(ctx["turn"], range(1,7))
                    hidden = ctx.get("history_disabled", False)
                    require(type(hidden) is bool and (not hidden or self.condition == "M0"),
                            "unexpected history suppression")
                    require(directory == ([] if hidden else [f"{self.owner}-{i:04d}" for i in range(1,turn)])
                            and all(v["value"]["id"] in directory for v in evidence.values()
                                    if v["tool"] == "recall" and "value" in v), "foreign history prefix")
                    if directory:
                        prev = self.summary(ctx["previous"])
                        require(prev["id"] == directory[-1], "wrong recent result")
                        view["previous"] = dict(prev, evidence_id="EV:previous")
                    else:
                        require("previous" not in ctx, "unexpected recent result")
            ids = context.available_ids(view)
            require(ids <= context.available_ids(ctx), "unbound action evidence")
            index = action_index(ids)
            # Empty receipts are legitimate evidence of a gap, not measurements for submit.
            usable = [int(n) for n, eid in index.items() if eid not in evidence or evidence[eid].get("value")]
            view.update(action_format=ACTION_FORMAT, action_index=index, submit_refs=usable,
                        change_index=change_index(legal, self.space))
            if self.staged:
                self.inquiry(ctx, view)
            for name in ("diagnose", "compare", "history"):
                if name in view["tools"]:
                    view["tools"][name] = ("id: integer index of a retrieved experiment" if name == "history"
                                           else "id: integer index of Champion or a retrieved experiment")
        return view

    def inquiry(self, ctx, view):
        from .decision import stages as actions
        src, directory = ctx["inquiry"], view["history_directory"]
        require(directory == [f"{self.owner}-{i:04d}" for i in range(1,len(directory)+1)]
                and len(directory) <= 5 and len(src["catalog"]) == len(directory), "catalog drift")
        state = dict(catalog=[dict(id=eid, change=_change(c,self.unit,self.space))
                              for eid,c in zip(directory,src["catalog"])])
        view["inquiry"] = state
        step = view["step"]
        phase = actions.stage(ctx)
        require(phase == ("acquire" if step==1 else "assess" if step==2 else "design"),
                "inquiry sequence")
        view["decision_stage"] = phase
        if phase != "design":
            require(set(ctx["tools"]) == {phase}, "unexpected inquiry tool")
            view["tools"] = {phase:actions.STAGED}
        episodes = {k:x["value"] for k,x in view["action_evidence"].items() if x["tool"]=="episode"}
        selected = []
        for key,name in (("request","acquire"), ("assessment","assess")):
            if key not in src:
                continue
            item = src[key]
            args = item["parameters"]
            actions.check_inquiry(name,args,directory,len(episodes))
            state[key] = dict(parameters=args, purpose=self.prose(item["purpose"]))
            if key=="request":
                selected = [directory[n-1] for n in args["rounds"]]
            else:
                # Reference numbers in the assessment belong to its own step only.
                index = action_index({"EV:champion", *episodes})
                state["assessment_index"] = index
        require(sorted(selected)==sorted(e["id"] for e in episodes.values()) and
                all(e["change"]==state["catalog"][directory.index(e["id"])]["change"]
                    for e in episodes.values()), "inquiry evidence drift")

    def reflection(self, ctx, view):
        current = ctx["outcome"]
        eid = self.experiment(current["experiment_id"])
        view["outcome"] = dict(experiment_id=eid, promotion_status=_one(current["promotion_status"], DECISIONS),
                               failure_type=_one(current.get("failure_type"), FAILURES),
                               change=_change(current.get("change"), self.unit, self.space),
                               hypothesis=self.prose(current["hypothesis"]),
                               scores_by_seed=self.seeded(current["scores_by_seed"], _metrics))
        self.measurements(ctx, view, eid)
        _attach_probe(current, view["outcome"])
        _search_feedback(self, ctx, view)
        if self.unit == "LIVE-C":
            self.feedback(ctx, view)
        allowed = context.available_ids(view)
        indices = ctx["evidence_index"]
        view["evidence_index"] = {str(i): indices[str(i)] for i in range(1, 11) if indices.get(str(i)) in allowed}
        require(view["evidence_index"], "no available reflection evidence")
        if ctx.get("may_learn"):
            # feedback() has already checked the exact round, evidence and remaining slot.
            require(self.unit == "LIVE-C" and self.role == "main", "wrong boundary")
            view["may_learn"] = True
        return view


# Fixed facts about checks only. Never project exception text, tensor values or repair suggestions.
_PROBE = {
    "G1": {
        "duplicate": "SAME_PARENT_AND_EDIT", "repeated_direction": "REPEATED_FAILED_EDIT",
        "verification_batch": "PROBE_BATCH_UNAVAILABLE", "input_shapes": "INPUT_SHAPE_MISMATCH",
        "negative_sampling": "INVALID_NEGATIVE_BATCH", "embedding": "EMBEDDING_UNUSED",
        "output_shape": "OUTPUT_SHAPE_MISMATCH", "finite_output": "NONFINITE_PREDICTION",
        "scalar_loss": "LOSS_NOT_FINITE_SCALAR", "loss_definition": "LOSS_REFERENCE_MISMATCH",
        "autograd_graph": "LOSS_DISCONNECTED", "unused_parameters": "MISSING_GRADIENT",
        "trainable_gradients": "NONFINITE_GRADIENT", "nonzero_gradient": "ALL_GRADIENTS_ZERO",
        "both_embeddings": "EMBEDDING_GRADIENT_ZERO", "pair_catalog": "PAIR_CATALOG_DISAGREE",
        "changed_margin": "NO_OBSERVED_MARGIN_CHANGE", "trainable_parameters": "NO_TRAINABLE_TENSOR",
        "forward": "FORWARD_FAILED", "loss": "LOSS_FAILED", "backward": "BACKWARD_FAILED",
    },
    "G2": {
        "import": "ENTRY_LOAD_FAILED", "initialization": "MODEL_INIT_FAILED",
        "forward": "FORWARD_FAILED", "loss": "LOSS_FAILED", "backward": "BACKWARD_FAILED",
        "optimizer_step": "OPTIMIZER_STEP_FAILED", "parameter_update": "NO_PARAMETER_CHANGED",
        "finite": "NONFINITE_PARAMETER_AFTER_STEP", "smoke_training": "SMOKE_TEST_FAILED",
        "gpu_memory": "PEAK_MEMORY_LIMIT", "campaign_budget": "WORKER_BUDGET_EXCEEDED",
        "verify": "WORKER_DID_NOT_COMPLETE", "binding": "SCORE_BINDING_FAILED",
        "timeout": "PROBE_TIMEOUT", "interrupted": "PROBE_INTERRUPTED",
    },
}


def probe_diagnostic(gate, key, kind):
    checks = _PROBE[gate]
    check = key if key in checks else "UNCLASSIFIED"
    return dict(gate=gate, check=check, code=checks.get(check, "NO_TRUSTED_DETAIL"),
                failure_type=_one(kind, FAILURES), performance_measured=False)


def _attach_probe(raw, item):
    info = raw.get("gate_feedback") or {}
    review, failure = info.get("mechanism"), info.get("diagnostic")
    if review:
        item["mechanism_review"] = dict(
            status=_one(review["status"], ("CONSISTENT", "INCONSISTENT", "NOT_VERIFIABLE")),
            basis=_one(review["basis"], ("NO_DIRECT_MATCH", "SQUARED_DISTANCE_SIGN", "NUMERIC_INTERVENTION")),
            binding=False)
    if failure:
        gate = _one(failure["gate"], ("G1", "G2"))
        expected = probe_diagnostic(gate, failure["check"], item["failure_type"])
        require(expected == failure and item["promotion_status"] in ("FAILED", "REJECTED"),
                "inconsistent probe diagnostic")
        item["probe_failure"] = expected


def _checked_scores(raw, seeds):
    require(type(raw) is dict and set(raw) <= set(seeds), "foreign Search seed")
    result = {s: _metrics(raw[s]) for s in seeds if s in raw}
    require(all(0 <= value <= 1 for scores in result.values() for value in scores.values()),
            "invalid Search metric")
    return result


def _search_feedback(scope, ctx, view):
    """Recompute public comparisons, never forward private checks, scores or precomputed deltas."""
    from statistics import fmean
    if scope.unit != "LIVE-A" or scope.role != "main" or "search_reference" not in ctx:
        return
    ref = ctx["search_reference"]
    expected = context.search_citations(ctx)
    if "search_scope" in ctx:
        scope_data = ctx["search_scope"]
        view["search_scope"] = dict(turn=scope_data["turn"], tag=scope_data["tag"])
    champion = view["champion_summary"]
    require(ref["parent"] == champion["experiment_id"], "different Search parent")
    seeds = [str(s) for s in scope.seeds]
    parent = _checked_scores(ref["scores"], seeds)
    means = {METRICS[0]: champion["primary_metric"], **champion["secondary_metrics"]}
    require(len(parent) == len(seeds) and all(
            fmean(p[m] for p in parent.values()) == means[m] for m in METRICS),
            "incomplete or inconsistent parent Search")
    task = view["task_specification"]
    minimum = task["min_delta"]
    wins = task["min_seed_wins"]
    from .live_protocol import GATE_VERSION
    view["search_protocol"] = dict(version=GATE_VERSION, parent_by_seed=parent,
        required_seeds=scope.seeds, visible_gates=list(GATES), require_full_search=True,
        mean_min_delta=minimum, min_strict_wins=wins, final_decision_field="promotion_status",
        training_diagnostics="ENABLED" if _one(ref["collected"], (True, False)) else "NOT_COLLECTED")

    def attach(raw, item, current):
        check = raw["search_check"]
        if "search_scope" in ctx:
            require(expected.get(raw.get("evidence_id")) == item["experiment_id"], "foreign Search reference")
            item["evidence_id"] = raw["evidence_id"]
        reason = _one(check["reason"], (None, "DUPLICATE", "REPEATED_DIRECTION",
                      *(g + "_FAIL" for g in GATES)))
        scores = _checked_scores(check["scores"], seeds)
        if current:
            require(scores == item["scores_by_seed"], "inconsistent Search measurements")
            if reason:
                gate = ("G1" if reason in ("DUPLICATE", "REPEATED_DIRECTION") else reason[:2])
                require(any(v["value"].get(gate, {}).get("status") == "FAIL"
                            for v in view["verification"]), "unbound gate reason")
        else:
            item["change"] = _change(raw["change"], scope.unit, scope.space)
            _attach_probe(raw, item)
        if reason in ("DUPLICATE", "REPEATED_DIRECTION"):
            require(not scores and item["promotion_status"] == "REJECTED", "measured repeat")
        if not scores and item["failure_type"] == "PERFORMANCE_FAILURE":
            item["failure_type"] = None
        deltas = {s: {m: scores[s][m] - parent[s][m] for m in METRICS} for s in scores}
        primary = [d[METRICS[0]] for d in deltas.values()]
        full = len(scores) == len(seeds)
        mean = fmean(primary) if primary else None
        count = sum(d > 0 for d in primary)
        # These labels are derived from Search alone. A full Search is not a promotion.
        unmet = []
        if full:
            if mean < minimum:
                unmet.append("MEAN_MIN_DELTA")
            if count < wins:
                unmet.append("MIN_SEED_WINS")
        if reason is None and not scores:
            reason = "NO_SEARCH_OBSERVATION"
        if reason is None and full and unmet:
            reason = "SEARCH_CRITERIA_NOT_MET"
        item["search_result"] = dict(parent=ref["parent"], reason=reason, unmet_search_checks=unmet,
            coverage="FULL" if full else "PARTIAL" if scores else "UNMEASURED",
            delta_by_seed=deltas, observed_mean_delta=mean, observed_wins=count,
            full_mean_met=mean >= minimum if full else None, full_wins_met=count >= wins if full else None)

    if "outcome" in view:
        attach(ctx["outcome"], view["outcome"], True)
    for raw, item in zip(ctx.get("recent_experiments", []), view["recent_experiments"], strict=True):
        if "search_check" in raw:
            attach(raw, item, False)
    require(context.search_citations(view) == expected, "Search citation projection drift")
    for failure in view["retrieved_memory"].get("failures", []):
        for item in view["recent_experiments"]:
            result = item.get("search_result", {})
            if failure["episode"] == item["experiment_id"] and result.get("coverage") == "UNMEASURED":
                failure["kind"] = result["reason"] or "UNMEASURED"


def outbound(operation, ctx, unit, role, live, space=None, condition=None):
    """Build only the operation's public leaves; the caller enforces the full serialized request cap."""
    require(ctx.get("memory_condition") == condition, "memory condition drift")
    if condition is not None:
        require(condition in ("M0","M1","M2") and space == ablation.BPR_SPACE and unit == "LIVE-C"
                and role == "main" and operation in ("research_action_enhanced","reflect_enhanced")
                and not any(ctx.get(k) for k in ("active_skills","recent_experiments","may_learn"))
                and not (ctx.get("feedback") or {}).get("prior"), "foreign treatment")
        tools = set(ctx.get("tools",{})) | {v["tool"] for v in ctx.get("action_evidence",{}).values()}
        allowed = {"diagnose","compare","submit","abstain"}
        if condition != "M0":
            allowed.update(("memory","history"))
        if condition == "M2":
            allowed.add("recall")
        require(tools <= allowed and (operation != "research_action_enhanced" or "history_directory" in ctx),
                "foreign tool")
        if condition == "M0" or operation == "reflect_enhanced":
            require(not any(ctx.get("retrieved_memory",{}).values()), "unexpected memory")
    if operation == "learn_skill_enhanced":
        return _Scope(unit, role, unit + "_17", live, space).induction(ctx)
    champion = ctx["champion_summary"]
    scope = _Scope(unit, role, champion["experiment_id"].rpartition("-")[0], live, space)
    scope.condition = condition
    eid = scope.experiment(champion["experiment_id"])
    task = ctx["task_specification"]
    expected = dict(task_type="next_rating_basket", backbone_name="BPR-MF", metric_direction="maximize",
                    dataset_name="MovieLens-100K" if live else "synthetic", random_seeds=scope.seeds,
                    primary_metric=METRICS[0], secondary_metrics=list(METRICS[1:]))
    require(all(task[k] == v for k, v in expected.items()), "not a frozen P7 task")
    expected.update(_numbers(task, ("min_delta", "min_seed_wins")))
    history = ctx.get("retrieved_memory", {})
    channels = ("experiments", "semantic", "failures") if unit == "LIVE-A" else ("experiments",)
    view = dict(operation=operation, task_specification=expected,
                research_objective="Improve paired Search NDCG@10 under frozen gates.",
                champion_summary=dict(experiment_id=eid, primary_metric=_num(champion["primary_metric"]),
                    secondary_metrics=_numbers(champion["secondary_metrics"], METRICS[1:])),
                remaining_budget=_numbers(ctx["remaining_budget"], ("iterations", "calls", "seconds", "tokens",
                    "cny", "steps", "tools", "decisions", "result_bytes", "context_bytes")),
                recent_experiments=[scope.recent(row) for row in ctx.get("recent_experiments", [])],
                retrieved_memory={k: [scope.memory(k, v) for v in history[k]] for k in channels if k in history},
                active_skills=[])
    if operation == "research_action_enhanced" and unit == "LIVE-C":
        skills = ctx.get("active_skills", [])
        require(len(skills) <= 1, "too many skills")
        view["active_skills"] = [scope.skill(s, view["remaining_budget"]["iterations"]) for s in skills]
    if operation == "reflect_enhanced":
        scope.reflection(ctx, view)
        return view
    if operation == "research_action_enhanced" and unit != "LIVE-A":
        if condition:
            view["history_protocol"] = "p23-local-v1"
        return scope.actions(ctx, view)
    require(operation == "plan_enhanced" and unit == "LIVE-A", "unexpected operation")
    scope.measurements(ctx, view, eid)
    _search_feedback(scope, ctx, view)
    # Never trust an index supplied by the local context or by an earlier request.
    ids = context.available_ids(view)
    require("EV:champion" in ids and ids <= context.available_ids(ctx), "unbound proposal evidence")
    ordered = sorted(ids, key=lambda k: (k != "EV:champion", not k.startswith("EV:recent:"), k))
    view["evidence_index"] = {str(i): key for i, key in enumerate(ordered, 1)}
    settings = _settings({scoring.MODEL: ctx["backbone_structure"][scoring.MODEL]["editable"]})
    raw = ctx["score_contract"]
    contract = scoring.contract(scoring.normalize(raw["parent"])[0])
    contract.update(_numbers(raw, ("dimension", "batch_size", "items")))
    view.update(score_contract=contract, backbone_structure={scoring.MODEL: dict(editable=settings[scoring.MODEL])})
    if ctx.get("previous_problem"):
        view["previous_problem"] = "Repair needed after " + _one(ctx["previous_problem"].partition(":")[0], FAILURES)
    if ctx.get("stagnation_review"):
        review = ctx["stagnation_review"]
        view["stagnation_review"] = dict(_numbers(review, ("exact_repeats", "unmeasured_calls")),
            component_counts=_numbers(review["component_counts"], ("DIM", "INIT_STD", "score")),
            diagnostics=[dict(id=scope.experiment(x["id"]), **_numbers(x, ["delta"])) for x in review["diagnostics"]])
    return view
