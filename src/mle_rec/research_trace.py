"""Sampler audit projection. Never a source of retrieval, induction or authority."""
from contextlib import closing
import json
import re
from statistics import fmean

from . import ablation, sampling
from .memory import Memory, scope_of
from .memory.retrieval import Document
from .schemas import dump, number, require
from .skills import digest
from .storage import Store


# Only score this frozen, pre-experiment prediction. Do not infer the sign of an
# arbitrary new claim from a promotion, a rejection or a retrospective reflection.
PREDICTION = "Mean sampled train frequency shifts and paired Search NDCG improves."
QUESTION = "Does tilting negative sampling change exposure and improve paired Search NDCG@10?"
VERSION = "p201-trace-v1"


def _measure(row, seed):
    trials = [t for t in row["trials"] if t["seed"] == seed]
    require(len(trials) <= 1, "duplicate trace seed")
    score = trials[0]["metrics"]["NDCG@10"] if trials else None
    freq = row.get("sampling_witnesses", {}).get(str(seed), {}).get("mean_train_frequency")
    require(all(x is None or number(x) for x in (score, freq)), "invalid trace observation")
    return score, freq


def _assess(current, parent, expected, *, increase):
    delta = current - parent if current is not None and parent is not None else None
    if not expected or delta is None:
        return delta, "INCONCLUSIVE"
    supports = delta > 0 if increase else delta != 0
    return delta, "SUPPORTS" if supports else "COUNTEREXAMPLE"


def _skills(row, *, runtime=False):
    """An abstention has no submitted context. Count deliveries, not allocations."""
    steps = row.get("actions", [])
    visible = None
    for step in steps:
        if step.get("name") != "skills" or step["status"] not in ("OK", "EMPTY"):
            continue
        if runtime and step is steps[-1]:
            continue  # no subsequent call received this observation
        receipt = step["skills"]
        result = receipt["result"]
        require(receipt["sha256"] == digest(result) and step["status"] == ("OK" if result else "EMPTY"),
                "skill receipt drift")
        visible = []
        for item in result:
            key = item["evidence_id"]
            delivered = key in step["delivered"] or runtime and key in step["visible"]
            require(delivered and key in steps[-1]["visible"], "skill not visible")
            visible.append([item["skill_id"], item["version"]])
    candidates = (row.get("skill_event") or {}).get("versions", [])
    claimed = (row.get("skill_exposure") or {}).get("claimed", [])
    require(all(re.fullmatch(r"learned-[a-f0-9]{24}", sid) and type(v) is int and v > 0
                for sid, v in candidates + (visible or [])) and
            set(claimed) <= {f"{sid}@{v}" for sid, v in visible or []}, "invalid trace skill")
    return dict(requested=(row.get("structured_reflection") or {}).get("request_skill") is True,
                candidates=candidates, visible=visible, claimed=claimed)


def _observations(row, parent, expected, paired):
    if not paired:
        seed = row["random_seeds"][0]
        score, freq = _measure(row, seed)
        base, original = _measure(parent, seed)
        gain, ranking = _assess(score, base, expected, increase=True)
        shift, exposure = _assess(freq, original, expected, increase=False)
        return dict(seed=seed, search_ndcg_delta=gain, mean_train_frequency_delta=shift), ranking, exposure

    from .skills.evidence import paired_search
    seeds = row["random_seeds"]
    available = [t["seed"] for t in row["trials"]]
    require(available == seeds[:len(available)], "unexpected trace seed order")
    gain = shift = wins = None
    if available == seeds:
        stats = paired_search(row, parent, seeds)
        gain, wins = stats["delta"], stats["wins"]
        frequencies = [(_measure(row, s)[1], _measure(parent, s)[1]) for s in seeds]
        if all(a is not None and b is not None for a, b in frequencies):
            shift = fmean(a - b for a, b in frequencies)
    return (dict(seeds=available, complete=available == seeds, wins=wins, search_ndcg_delta=gain,
                 mean_train_frequency_delta=shift), _assess(gain, 0, expected, increase=True)[1],
            _assess(shift, 0, expected, increase=False)[1])


def _record(row, parent, previous, *, runtime=False, paired=False):
    i = row["iteration"]
    proposal = row.get("structured_proposal") or {}
    h = proposal.get("hypothesis") or {}
    expected = h.get("predicted_outcomes") == [PREDICTION]
    hypothesis = None
    if h:
        change = row["change"]
        expanded = row.get("research_space") == ablation.BPR_SPACE
        if expanded:
            if ablation.generated(change):
                ablation.canonical(change)
            else:
                ablation.choice_id(change)
            require(digest(proposal["change"]) == digest(change) and h["target_component"] == change["variable"],
                    "trace BPR intervention drift")
        else:
            require(proposal["change"] == change and change["variable"] == sampling.VARIABLE and
                    number(change["value"]) and change["value"] in sampling.DOMAIN, "trace intervention drift")
        # Re-citing the same hypothesis is not itself a revision.
        content = {k:v for k,v in h.items() if k not in ("evidence_ids", "adopted_skills", "external_claim")}
        hypothesis = (dict(target=change["variable"], value=change["value"], sha256=digest(content))
                      if expanded else dict(target=sampling.VARIABLE, exponent=change["value"], sha256=digest(content)))
    observation, ranking, exposure = _observations(row, parent, expected, paired)
    gain = observation["search_ndcg_delta"]
    steps = row.get("actions", [])
    final = steps[-1] if steps else {}
    cited = set(final.get("visible", [])) & set(final.get("cited", []))
    history = [f"{row['campaign_id']}-{j:04d}" for j in range(1, i)]
    skills = _skills(row, runtime=runtime)
    if final.get("status") == "ABSTAINED" and not skills["candidates"]:
        next_step = "ABSTAIN"
    elif skills["candidates"]:
        next_step = "INDEPENDENT_VALIDATION"
    elif skills["requested"] or i == 3 or "skill_decision" in (row.get("structured_reflection") or {}):
        next_step = "NO_CANDIDATE"
    elif gain is None or row["execution_status"] != "SUCCESS":
        next_step = "REVIEW_FAILURE"
    else:
        next_step = "NEXT_PREREGISTERED_CONTRAST"
    require(row["promotion_status"] in ("PROMOTED", "REJECTED", "FAILED", "SKIPPED") and
            row["execution_status"] in ("SUCCESS", "FAILED", "SKIPPED"), "invalid trace decision")
    revised = hypothesis is not None and hypothesis != (previous or {}).get("hypothesis")
    return dict(iteration=i, experiment_id=row["experiment_id"], parent_experiment_id=parent["experiment_id"],
                parent_commit=parent["git_commit"], question=("How does the selected BPR intervention affect paired Search NDCG@10?"
                          if row.get("research_space") else QUESTION), hypothesis=hypothesis,
                previous_sha256=digest(previous) if previous else None,
                hypothesis_version=(previous["hypothesis_version"] if previous else 0) + int(revised),
                expected_observation=PREDICTION if expected else None,
                cited_experiments=[eid for eid in history if Document("experiments", eid, {}, "").evidence_id in cited],
                observed=dict(observation,
                              execution=row["execution_status"], decision=row["promotion_status"]),
                external_claim_sha256=digest(h["external_claim"]) if "external_claim" in h else None,
                interpretation=dict(search_ndcg=ranking, mean_train_frequency=exposure,
                                    reflection_sha256=digest(row["structured_reflection"]) if "structured_reflection" in row else None),
                skills=skills, open_questions=["CAUSAL_MECHANISM", "INDEPENDENT_REPLICATION"], next_step=next_step)


def enabled(state):
    arm = state["study"]["comparison"]
    mode = state["campaign"]["skill_mode"]
    if "runtime" in arm:
        rt = arm["runtime"]
        return (rt.get("version") == "p201-a" and arm.get("role") == "main"
                and arm.get("protocol") == "p7-v15" and "skill_cycle" not in arm and "decision" not in arm
                and arm.get("training_method") == sampling.VERSION and
                ((rt["unit"], mode, arm["static"]) in (("LIVE-B", "STATIC", False), ("LIVE-C", "LEARNED_V1", True))
                 or (rt["unit"] == "LIVE-C" and rt.get("memory_condition") in ("M0","M1","M2")
                     and mode == "STATIC" and not arm["static"])))
    if "decision" not in arm:
        return arm.get("skill_cycle") == "bootstrap-v1" and mode == "LEARNED_V1"
    from .p20_decision import VERSION
    return (mode == "STATIC" and "skill_cycle" not in arm and arm["decision"]["version"] == VERSION
            and arm.get("training_method") == sampling.VERSION and not arm["static"])


def _reply_digest(operation, result, window=5):
    from .skills import contract as skill_contract
    if operation == skill_contract.OP and result.get("method") is not None:
        item = result["method"]
        indices = [f["iteration"] for f in item["observations"]]
        require(2 <= len(indices) < window and all(type(i) is int and 1 <= i < window for i in indices)
                and indices == sorted(set(indices)), "unknown induction references")
        return digest(dict(method=dict(item, observations=indices)))
    return digest(result)


def check_assessment(call, result, role):
    from .context import component_audit
    audit = component_audit(result)
    partial = audit["status"] == "PARTIAL"
    require(call.get("reflection_audit") == audit and call.get("prompt_version", "").endswith("/d54")
            and call.get("reply_binding") == ("ACCEPTED_FIELDS_ONLY" if partial else None)
            and (not partial or role == "main" and "request_skill" not in result),
            "unbound component receipt")


def check_calls(state, row):
    """Bind each autonomous P13 step to a single, settled phase-keyed result."""
    from . import actions, campaign
    from .skills import contract as skill_contract
    from .skills import induction as skill_induction
    from .skills import lifecycle as skill_lifecycle
    arm = state["study"]["comparison"]
    rt = arm["runtime"]
    require(row.get("research_space") == rt.get("research_space"), "research space drift")
    entries, cache = row.get("llm_calls", []), row.get("operation_results", {})
    keys = [c["key"] for c in entries]
    steps = row.get("actions", [])
    done = row["phase"] == "COMPLETED"
    require(row.get("memory_condition") == rt.get("memory_condition"), "foreign memory condition")
    eligible = (not rt.get("memory_condition") and rt["unit"] == "LIVE-C" and arm["role"] == "main" and skill_lifecycle.due(row)
                and (bool(row["trials"]) or skill_induction.boundary_abstention(row)))
    if eligible and not row["trials"]:
        require(not state.get("budget_pause") and
                (not done or row.get("structured_reflection") or row.get("distillation_skip") in
                 ("INCOMPATIBLE_PAIRED_EVIDENCE", "INDUCTION_CONTEXT_LIMIT")), "missing abstention review")
    requested = (row.get("structured_reflection") or {}).get("request_skill") is True
    reflection = row.get("structured_reflection") or {}
    if eligible and reflection:
        from .context import skill_decision
        errors = reflection.get("assessment_errors", {})
        choice = None if "skill_decision" in errors else skill_decision(reflection.get("skill_decision"))["choice"]
        require(requested == (not errors and choice == "REQUEST_INDUCTION") and ("request_skill" in reflection) == requested,
                "induction choice drift")
    else:
        require("skill_decision" not in reflection, "out of turn induction decision")
    require(rt["version"] == "p201-a" and rt["unit"] in ("LIVE-B", "LIVE-C") and not row["repairs"]
            and (eligible or not requested) and (row["iteration"] or not entries)
            and len(set(keys)) == len(keys) == row["provider_calls"] and set(keys) == cache.keys(),
            "duplicate, unknown or unauthorized research call")
    for pos, c in enumerate(entries):
        result = cache[c["key"]]
        if c["operation"] == "reflect_enhanced" and rt.get("research_space"):
            check_assessment(c, result, arm["role"])
        else:
            require("reflection_audit" not in c and "reply_binding" not in c, "foreign component receipt")
        if ((rt["unit"] == "LIVE-C" and c["operation"] == actions.OP)
                or {"action_format", "action_index_sha256", "change_index_sha256"} & c.keys()):
            from . import deepseek, egress
            require(rt["unit"] == "LIVE-C" and c["operation"] == actions.OP and pos < len(steps)
                    and c.get("action_format") == egress.ACTION_FORMAT, "foreign indexed action")
            index = egress.action_index(steps[pos]["visible"])
            require(c.get("action_index_sha256") == digest(index), "action index drift")
            menu = egress.change_index(row["injection"]["legal_changes"], rt.get("research_space"))
            require(c.get("change_index_sha256") == digest(menu), "change index drift")
            result = deepseek.indexed_reply(result, index, menu, rt.get("research_space"))
        require(c["status"] == "OK" and c["settlement"] == "ESTIMATED" and c["sent"] is True
                and c["live"] is rt["live"] and all(c.get(k) == v for k, v in rt["provider"].items())
                and c["http_status"] == 200 and c["finish_reason"] == "stop"
                and (c["operation"] == "reflect_enhanced" or c["reply_sha256"] == _reply_digest(c["operation"], result, row["iteration"]))
                and c["model"] == "deepseek-flash" and c.get("reported_model")
                and digest(cache[c["key"]]) == c["result_sha256"], "unsettled or unbound research result")
    expected = []
    for step in steps:
        key = campaign.call_key(dict(row, phase="PROPOSAL", actions=[step]), actions.OP)
        if step["status"] == "PENDING" and step is steps[-1] and not done:
            if key in cache:
                expected.append((key, actions.OP))
            continue
        expected.append((key, actions.OP))
        require(key in cache and digest(cache[key]) == step["output"] and
                entries[len(expected)-1]["id"] == step["bill"]["id"], "unbound action result")
        if step["status"] != "INVALID":
            raw = cache[key]
            require(raw["name"] == step["name"] and raw["purpose"] == step["purpose"] and
                    raw["evidence_ids"] == step["cited"] and set(step["cited"]) <= set(step["visible"]) and
                    digest(raw["parameters"]) == step["parameters_sha256"], "research action drift")
            if step["status"] == "SUBMITTED":
                require(step is steps[-1] and step["name"] == "submit" and
                        digest(row["structured_proposal"]) == step["parameters_sha256"], "unbound proposal")
            elif step["status"] == "ABSTAINED":
                require(step is steps[-1] and step["name"] == "abstain" and raw["parameters"] == {}
                        and row["plan"] == step["purpose"]
                        and not row["trials"] and not row.get("submission"), "unbound abstention")
    for op, phase, field in (("reflect_enhanced", "REFLECTION", "structured_reflection"),
                             (skill_contract.OP, "MEMORY_UPDATE", "learned_output")):
        key = campaign.call_key(dict(row, phase=phase), op)
        if key in cache or field in row:
            require((op != skill_contract.OP or requested) and key in cache and
                    ((not done and field not in row) or digest(cache[key]) == digest(row[field])),
                    "reflection or induction drift")
            expected.append((key, op))
    require(expected == [(c["key"], c["operation"]) for c in entries], "research call sequence drift")


def verify(db, task, state, rows):
    """Recompute a committed prefix, including its original Memory namespaces."""
    require(enabled(state), "inactive research trace")
    scope = scope_of(task, state)
    subject = dict(backbone=task.backbone_name, dataset=task.dataset_name, task=task.task_type)
    traces = []
    champion = None
    for i, row in enumerate(rows):
        eid = f"{task.campaign_id}-{i:04d}"
        archived = db.execute("SELECT * FROM mem.episodes WHERE id=?", (eid,)).fetchone()
        require(archived and archived[:-1] == Memory._episode_values(task, state, row, scope, subject) and
                row["campaign_id"] == task.campaign_id and row["experiment_id"] == eid and row["iteration"] == i
                and row["phase"] == "COMPLETED" and row["protocol_hash"] == state["protocol_hash"]
                and row["random_seeds"] == task.random_seeds and not row.get("hidden") and not row.get("sealed"),
                "research archive drift")
        if "runtime" in state["study"]["comparison"]:
            require(task.provider == "deepseek", "foreign trace provider")
            check_calls(state, row)
        if i:
            trace = _next(row, champion, traces, state)
            require(dump(row.get("research_trace")) == dump(trace), "research trace drift")
            traces.append(trace)
        else:
            require("research_trace" not in row, "unexpected baseline trace")
        if row["promotion_status"] in ("BASELINE", "PROMOTED"):
            champion = row
    return traces, champion


def _next(row, parent, traces, state):
    require(parent and row["iteration"] == len(traces) + 1 and row["parent_experiment_id"] == parent["experiment_id"]
            and row["parent_commit"] == parent["git_commit"] and row["parent_iteration"] == parent["iteration"]
            and re.fullmatch(r"[a-f0-9]{40}(?:[a-f0-9]{24})?", parent["git_commit"]),
            "research parent drift")
    arm = state["study"]["comparison"]
    trace = _record(row, parent, traces[-1] if traces else None, runtime="runtime" in arm,
                    paired=arm.get("runtime", {}).get("unit") == "LIVE-C")
    if "runtime" in arm:
        rt = arm["runtime"]
        h = (row.get("structured_proposal") or {}).get("hypothesis", {})
        reflection = row.get("structured_reflection") or {}
        # No scripted question, prediction or forced next experiment. Arbitrary
        # free-form predictions remain ungraded, even on a promoted candidate.
        trace.update(version=VERSION, unit=rt["unit"], synthetic=not rt["live"],
                     question=h.get("suspected_mechanism"), expected_observation=h.get("predicted_outcomes"),
                     cited_evidence_ids=h.get("evidence_ids", []),
                     open_questions=[reflection["INCONCLUSIVE"]] if reflection else [],
                     actions=[dict(name=s.get("name"), status=s["status"], input=s["input"],
                                   output=s.get("output")) for s in row.get("actions", [])])
        if row.get("actions") and row["actions"][-1]["status"] == "ABSTAINED":
            trace.update(abstention_reason=row["plan"], cited_evidence_ids=row["actions"][-1]["cited"])
        if rt.get("research_space") and h:
            from .memory.history import contrast, claim, prediction_audit, reflected
            audit = prediction_audit(contrast(row, parent), claim(row))
            trace["prediction_audit"] = reflected(audit, reflection)
        if rt.get("intent_protocol"):
            from .decision import intent
            require(rt["intent_protocol"] == row.get("intent_protocol") == intent.VERSION,
                    "intervention protocol drift")
            trace["intent_audit"] = intent.assessment(state, row, parent, trace.get("prediction_audit", {}))
        if rt.get("research_space") and reflection:
            from .context import component_audit
            trace["reflection_audit"] = component_audit(reflection)
        if "negative_evidence" in reflection:
            negative = [p["iteration"] for p in traces if p["observed"]["decision"] == "REJECTED"
                        and p.get("prediction_audit", {}).get("complete")
                        and p["prediction_audit"]["mean_delta"] < 0]
            require(rt.get("research_space") and negative and ("skill_decision" in reflection or
                    "skill_decision" in reflection.get("assessment_errors", {})),
                    "unbound negative evidence")
            from .memory import experience
            judgment = reflection["negative_evidence"]
            if rt.get("lifecycle"):
                trace["negative_evidence"] = experience.bind(
                    judgment, traces, state["study"]["batch"], scoped=bool(rt.get("intent_protocol")))
            else:
                trace["negative_evidence"] = dict(judgment, iterations=negative,
                                                  interpretation="UNVERIFIED_ELIGIBLE_SET")
        if "skill_decision" in reflection:
            trace["induction_decision"] = reflection["skill_decision"]
        if rt["unit"] == "LIVE-B" or rt.get("memory_condition"):
            require(trace["skills"] == dict(requested=False, candidates=[], visible=None, claimed=[])
                    and not row.get("skills_used"), "unexpected LIVE-B skill")
        if trace["next_step"] == "NEXT_PREREGISTERED_CONTRAST" or (
                rt["unit"] == "LIVE-B" and trace["next_step"] == "NO_CANDIDATE"):
            trace["next_step"] = "REVIEW_LOCAL_TRIAL" if row["trials"] else "REVIEW_FAILURE"
    if "decision" in state["study"]["comparison"]:
        require(trace["skills"] == dict(requested=False, candidates=[], visible=None, claimed=[])
                and not row.get("skills_used"), "unexpected skill exposure")
        if trace["next_step"] == "NEXT_PREREGISTERED_CONTRAST":
            trace["next_step"] = "REVIEW_LOCAL_TRIAL"
    return trace


def persist(memory, task, state, row):
    # Store._persist has not saved the current experiment yet. Only prior rows
    # are authoritative; the current skill event was just finalized by P12.
    db = memory.db
    prior = [json.loads(raw) for raw, in db.execute(
        "SELECT record FROM experiments WHERE iteration < ? ORDER BY iteration", (row["iteration"],))]
    traces, parent = verify(db, task, state, prior)
    if "runtime" in state["study"]["comparison"]:
        check_calls(state, row)
    eid = row["experiment_id"]
    h = memory.episode(eid)["HYPOTHESIS"]
    h["research_trace"] = row["research_trace"] = _next(row, parent, traces, state)
    db.execute("UPDATE mem.episodes SET hypothesis=? WHERE id=?", (dump(h), eid))


def report(base, cell, rows):
    store = Store(base/cell["id"])
    with closing(store.db) as db:
        db.execute("PRAGMA query_only=ON")
        path = base/"knowledge.sqlite3"
        require(path.is_file(), "missing research archive")
        db.execute("ATTACH DATABASE ? AS mem", (str(path),))
        task, state = store.load()
        require(task.campaign_id == cell["id"] and db.execute("SELECT count(*) FROM mem.episodes").fetchone()[0]
                == len(rows), "unexpected research archive")
        if "runtime" in state["study"]["comparison"]:
            require(digest(rows) == digest(store.history()), "foreign research history")
        return verify(db, task, state, rows)[0]
