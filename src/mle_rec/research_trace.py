"""Sampler audit projection. Never a source of retrieval, induction or authority."""
from contextlib import closing
import json
import re

from . import sampling
from .memory import Memory, scope_of
from .retrieval import Document
from .schemas import dump, number, require
from .skills import digest
from .storage import Store


# Only score this frozen, pre-experiment prediction. Do not infer the sign of an
# arbitrary new claim from a promotion, a rejection or a retrospective reflection.
PREDICTION = "Mean sampled train frequency shifts and paired Search NDCG improves."
QUESTION = "Does tilting negative sampling change exposure and improve paired Search NDCG@10?"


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


def _skills(row):
    """An abstention has no submitted context. Count deliveries, not allocations."""
    steps = row.get("actions", [])
    visible = None
    for step in steps:
        if step.get("name") != "skills" or step["status"] not in ("OK", "EMPTY"):
            continue
        receipt = step["skills"]
        result = receipt["result"]
        require(receipt["sha256"] == digest(result) and step["status"] == ("OK" if result else "EMPTY"),
                "skill receipt drift")
        visible = []
        for item in result:
            key = item["evidence_id"]
            require(key in step["delivered"] and key in steps[-1]["visible"], "skill not visible")
            visible.append([item["skill_id"], item["version"]])
    candidates = (row.get("skill_event") or {}).get("versions", [])
    claimed = (row.get("skill_exposure") or {}).get("claimed", [])
    require(all(re.fullmatch(r"learned-[a-f0-9]{24}", sid) and type(v) is int and v > 0
                for sid, v in candidates + (visible or [])) and
            set(claimed) <= {f"{sid}@{v}" for sid, v in visible or []}, "invalid trace skill")
    return dict(requested=(row.get("structured_reflection") or {}).get("request_skill") is True,
                candidates=candidates, visible=visible, claimed=claimed)


def _record(row, parent, previous):
    i = row["iteration"]
    proposal = row.get("structured_proposal") or {}
    h = proposal.get("hypothesis") or {}
    expected = h.get("predicted_outcomes") == [PREDICTION]
    hypothesis = None
    if h:
        change = row["change"]
        require(proposal["change"] == change and change["variable"] == sampling.VARIABLE and
                number(change["value"]) and change["value"] in sampling.DOMAIN, "trace intervention drift")
        # Re-citing the same hypothesis is not itself a revision.
        content = {k:v for k,v in h.items() if k not in ("evidence_ids", "adopted_skills", "external_claim")}
        hypothesis = dict(target=sampling.VARIABLE, exponent=change["value"], sha256=digest(content))
    seed = row["random_seeds"][0]
    score, freq = _measure(row, seed)
    base, original = _measure(parent, seed)
    gain, ranking = _assess(score, base, expected, increase=True)
    shift, exposure = _assess(freq, original, expected, increase=False)
    steps = row.get("actions", [])
    final = steps[-1] if steps else {}
    cited = set(final.get("visible", [])) & set(final.get("cited", []))
    history = [f"{row['campaign_id']}-{j:04d}" for j in range(1, i)]
    skills = _skills(row)
    if final.get("status") == "ABSTAINED":
        next_step = "ABSTAIN"
    elif skills["candidates"]:
        next_step = "INDEPENDENT_VALIDATION"
    elif skills["requested"] or i == 3:
        next_step = "NO_CANDIDATE"
    elif gain is None or row["execution_status"] != "SUCCESS":
        next_step = "REVIEW_FAILURE"
    else:
        next_step = "NEXT_PREREGISTERED_CONTRAST"
    require(row["promotion_status"] in ("PROMOTED", "REJECTED", "FAILED", "SKIPPED") and
            row["execution_status"] in ("SUCCESS", "FAILED", "SKIPPED"), "invalid trace decision")
    revised = hypothesis is not None and hypothesis != (previous or {}).get("hypothesis")
    return dict(iteration=i, experiment_id=row["experiment_id"], parent_experiment_id=parent["experiment_id"],
                parent_commit=parent["git_commit"], question=QUESTION, hypothesis=hypothesis,
                previous_sha256=digest(previous) if previous else None,
                hypothesis_version=(previous["hypothesis_version"] if previous else 0) + int(revised),
                expected_observation=PREDICTION if expected else None,
                cited_experiments=[eid for eid in history if Document("experiments", eid, {}, "").evidence_id in cited],
                observed=dict(seed=seed, search_ndcg_delta=gain, mean_train_frequency_delta=shift,
                              execution=row["execution_status"], decision=row["promotion_status"]),
                external_claim_sha256=digest(h["external_claim"]) if "external_claim" in h else None,
                interpretation=dict(search_ndcg=ranking, mean_train_frequency=exposure,
                                    reflection_sha256=digest(row["structured_reflection"]) if "structured_reflection" in row else None),
                skills=skills, open_questions=["CAUSAL_MECHANISM", "INDEPENDENT_REPLICATION"], next_step=next_step)


def enabled(state):
    arm = state["study"]["comparison"]
    mode = state["campaign"]["skill_mode"]
    if "decision" not in arm:
        return arm.get("skill_cycle") == "bootstrap-v1" and mode == "LEARNED_V1"
    from .p20_decision import VERSION
    return (mode == "STATIC" and "skill_cycle" not in arm and arm["decision"]["version"] == VERSION
            and arm.get("training_method") == sampling.VERSION and not arm["static"])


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
    trace = _record(row, parent, traces[-1] if traces else None)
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
        return verify(db, task, state, rows)[0]
