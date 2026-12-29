"""Reconstruct read-only evidence from the original experiment and its own parent."""
from ..memory import Memory, scope_of
from ..schemas import require
from ..skills import digest


def prediction_audit(record, original):
    """Grade only the declared primary rule against complete same-parent Search pairs."""
    import re
    from decimal import Decimal
    from statistics import fmean

    measured, base = record["measured"], record["parent_by_seed"]
    paired = sorted(measured.keys() & base.keys())
    def value(point, key):
        return point["scores"].get(key) if key.endswith("@10") else point.get(key)
    changes = {}
    for key in ("NDCG@10", "Recall@10", "Hit@10", "head_recall", "tail_recall"):
        changes[key] = {s:value(measured[s],key)-value(base[s],key) for s in paired
                        if value(measured[s],key) is not None and value(base[s],key) is not None}
    directions = {key: dict(up=[s for s,v in ds.items() if v > 0],
                            down=[s for s,v in ds.items() if v < 0],
                            flat=[s for s,v in ds.items() if v == 0],
                            missing=sorted(base.keys()-ds.keys()),
                            mean=fmean(ds.values()) if ds and ds.keys()==base.keys() else None)
                  for key,ds in changes.items()}
    deltas = changes["NDCG@10"]
    complete = bool(base) and set(deltas) == set(base) == set(measured)
    result = dict(verdict="INSUFFICIENT_EVIDENCE", mechanism="NOT_VERIFIABLE",
                  decision=record["decision"], paired_delta=changes, directions=directions, complete=complete,
                  positive_seeds=[s for s,v in deltas.items() if v > 0], qualifying_seeds=None,
                  mean_delta=fmean(deltas.values()) if complete else None,
                  mean_score=fmean(value(measured[s],"NDCG@10") for s in paired) if complete else None)
    predictions = (original or {}).get("predicted_outcomes") or []
    if not predictions:
        return dict(result, reason="MISSING_RULE")
    # Parse the published decimal, without rounding a threshold to binary64.
    # Compare with the canonical serialized Search value used by the experiment.
    match = re.fullmatch(r"NDCG@10 (SEEDS_GE|MEAN_DELTA_GE|MEAN_GT) "
                         r"(-?(?:0|[1-9][0-9]*)(?:\.[0-9]+)?)(?: ([123]))?", predictions[0])
    if not match:
        return dict(result, reason="UNRECOGNIZED_RULE")
    mode, raw, count = match.groups()
    threshold = Decimal(raw)
    if (not -1 <= threshold <= 1 or (mode == "SEEDS_GE") != bool(count)
            or (mode == "MEAN_GT" and threshold < 0) or (count and int(count) > len(base))):
        return dict(result, reason="INVALID_RULE")
    result.update(rule=mode, threshold=raw, required=int(count) if count else None)
    if not complete:
        return dict(result, reason="INCOMPLETE_PAIRS")
    if count:
        result["qualifying_seeds"] = [s for s,d in deltas.items() if Decimal(str(d)) >= threshold]
        passed = len(result["qualifying_seeds"]) >= int(count)
    elif mode == "MEAN_GT":
        passed = Decimal(str(result["mean_score"])) > threshold
    else:
        passed = Decimal(str(result["mean_delta"])) >= threshold
    return dict(result, verdict="SUPPORTED" if passed else "CONTRADICTED")


def reflected(audit, reflection):
    """Keep the reported assessment separate, even when it disagrees with measurement."""
    from ..context import VERDICTS
    stated = reflection.get("prediction_verdict")
    require("prediction_verdict" not in reflection or stated in VERDICTS, "invalid prediction verdict")
    return dict(audit, reported=stated,
                consistency=("UNREPORTED" if not stated else
                             "MATCH" if stated == audit["verdict"] else "MISMATCH"))


def past(manager, row):
    """Only discover earlier, queryable episodes from this arm at its fixed cutoff."""
    from ..retrieval import before
    s, db = manager.state, manager.memory.db
    require(s["active"] == row["iteration"] and row["campaign_id"] == manager.task.campaign_id
            and row["protocol_hash"] == s["protocol_hash"] and not s.get("sealed")
            and not s["study"].get("sealed") and not any((p/"sealed.json").exists()
            for p in [manager.memory.base, *manager.memory.base.parents]), "inactive history")
    candidates = db.execute("""SELECT id, iteration, created_at FROM mem.episodes
        WHERE campaign=? AND scope=? AND iteration>0 AND iteration<?
        ORDER BY iteration""", (row["campaign_id"], scope_of(manager.task, s), row["iteration"]))
    for eid, i, stamp in candidates:
        if not before(stamp, s["retrieval_cutoff"]):
            continue
        fact = manager.memory.episode(eid)["OBSERVED_FACT"]
        if (fact.get("memory_group") != s["study"]["batch"] or fact["protocol_hash"] != s["protocol_hash"]
                or fact["phase"] != "COMPLETED" or fact.get("hidden") or fact.get("sealed")):
            continue
        require(eid == f"{row['campaign_id']}-{i:04d}" == fact["experiment_id"] and
                fact["iteration"] == i and fact["campaign_id"] == row["campaign_id"], "history binding")
        yield eid


def prior(manager, current, eid):
    require(eid in past(manager, current), "history outside this decision")
    episode = manager.memory.episode(eid)
    fact = episode["OBSERVED_FACT"]
    saved = manager.db.get(fact["iteration"])
    task = manager.task
    subject = dict(backbone=task.backbone_name, dataset=task.dataset_name, task=task.task_type)
    expected = Memory._episode_values(task, manager.state, saved, scope_of(task, manager.state), subject)
    archived = manager.memory.db.execute("SELECT * FROM mem.episodes WHERE id=?", (eid,)).fetchone()
    require(archived[:-1] == expected and saved["phase"] == "COMPLETED", "history archive drift")
    return saved


def _points(row):
    result = {}
    for trial in row["trials"]:
        k = str(trial["seed"])
        diag = row.get("diagnostics", {}).get(k, {})
        groups = diag.get("evaluation_diagnostics", {}).get("groups", {})
        proof = row.get("sampling_witnesses", {}).get(k, {})
        require(k not in result, "duplicate seed")
        result[k] = dict(scores=trial["metrics"], frequency=proof.get("mean_train_frequency"),
                         gradient_l2=diag.get("gradient_statistics", {}).get("global_gradient_l2_norm"),
                         head_recall=groups.get("head", {}).get("recall"),
                         tail_recall=groups.get("tail", {}).get("recall"),
                         activity={g: groups[g]["metrics"] for g in ("active", "less_active")
                                   if groups.get(g, {}).get("metrics")})
    return result


def contrast(row, parent):
    require(row["parent_experiment_id"] == parent["experiment_id"] and
            row["parent_commit"] == parent["git_commit"] and row["parent_iteration"] == parent["iteration"]
            and parent["iteration"] < row["iteration"] and parent["phase"] == "COMPLETED"
            and not parent.get("hidden") and not parent.get("sealed") and
            all(row[k] == parent[k] for k in ("campaign_id", "protocol_hash", "random_seeds")),
            "foreign feedback parent")
    return dict(experiment=row["experiment_id"], parent=parent["experiment_id"],
                change=row.get("change"), decision=row["promotion_status"], failure=row.get("failure_type"),
                parent_by_seed=_points(parent), measured=_points(row))


def claim(row):
    h = (row.get("structured_proposal") or {}).get("hypothesis")
    if not h:
        return None
    return {k:h[k] for k in ("suspected_mechanism", "predicted_outcomes", "falsification_conditions")}


def negative_iterations(prior):
    """Describe complete, measured negative contrasts. Never grant induction eligibility."""
    from statistics import fmean
    ids = []
    for r in prior:
        ref, measured = r["parent_by_seed"], r["measured"]
        if (r["decision"] != "REJECTED" or not r["change"]
                or set(measured) != set(ref) or set(ref) != {"42", "43", "44"}):
            continue
        if fmean(measured[k]["scores"]["NDCG@10"] - ref[k]["scores"]["NDCG@10"]
                 for k in sorted(ref)) < 0:
            ids.append(int(r["experiment"][-4:]))
    return ids


def history_detail(manager, current, item):
    old = prior(manager, current, item["id"])
    return detail(old, manager.db.get(old["parent_iteration"]))


def previous(row):
    first = (claim(row) or {}).get("predicted_outcomes") or []
    return dict(id=row["experiment_id"], change=row.get("change"), prediction=first[0] if first else None,
                paired_delta=row.get("delta") if len(row["trials"]) == len(row["random_seeds"]) else None,
                decision=row["promotion_status"], evidence_id="EV:previous")


def recall_record(old, parent):
    """One committed Search episode. Keep a local failure distinct from a general rule."""
    record = previous(old)
    record.pop("evidence_id")
    status = record["decision"]
    record["layer"] = ("measured_rejection" if status == "REJECTED" and record["paired_delta"] is not None
                       else "unmeasured" if record["paired_delta"] is None else "measured")
    record["detail"] = detail(old, parent)
    return record


def packet_key(step, old):
    return "EV:action:" + digest([step["id"], old["experiment_id"], old["parent_commit"]])[:24]


def packet(old, parent):
    record = contrast(old, parent)
    audit = prediction_audit(record, claim(old))
    from ..memory import size
    value = dict(recall_record(old, parent), paired_delta=audit["mean_delta"],
                 parent_scores={k:v["scores"] for k,v in record["parent_by_seed"].items()},
                 prediction_status=audit["verdict"], abridged=False)
    # Leave room for two receipts under the common 8192-byte result budget.
    if size(value) > 3850:
        value["abridged"] = True
        detail = value["detail"]
        for field in ("alternative","interpretation","unresolved"):
            detail[field] = None
        if size(value) > 3850 and detail["original"]:
            h = detail["original"]
            h["predicted_outcomes"] = h["predicted_outcomes"][:1]
            h["suspected_mechanism"] = "[omitted]"
            h["falsification_conditions"] = ["[omitted]"]
    return value


def recall(manager, current, number):
    require(type(number) is int and 1 <= number < current["iteration"], "unavailable round")
    old = prior(manager, current, f"{current['campaign_id']}-{number:04d}")
    return recall_record(old, manager.db.get(old["parent_iteration"]))


def detail(old, parent):
    record = contrast(old, parent)
    reflection = old.get("structured_reflection") or {}
    return dict(original=claim(old), parent=record["parent"], change=record["change"],
                decision=record["decision"], failure=record["failure"],
                scores={k:v["scores"] for k,v in record["measured"].items()},
                interpretation=reflection.get("INTERPRETATION"), alternative=reflection.get("HYPOTHESIS"),
                unresolved=reflection.get("INCONCLUSIVE"))
