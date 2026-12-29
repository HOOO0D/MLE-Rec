"""P23.6 local Search evidence. The independent audit is never a model input."""
from math import isclose
from statistics import fmean


def require(ok):
    if not ok:
        raise ValueError("unbound historical measurement")


def bind(batch, row, parent):
    from mle_rec import live_cycle as cycle
    from mle_rec.skills import digest
    require(row["phase"] == "COMPLETED" and not row.get("hidden") and not row.get("sealed"))
    contrast = cycle.contrast(row, parent)
    original = cycle.claim(row)
    audit = cycle.prediction_audit(contrast, original)
    seeds = list(map(str, row["random_seeds"]))
    require(seeds == ["42", "43", "44"] and audit["complete"])
    pairs = {}
    for seed in seeds:
        a, b = [contrast[k][seed]["scores"]["NDCG@10"] for k in ("measured", "parent_by_seed")]
        require(0 <= a <= 1 and 0 <= b <= 1)
        pairs[seed] = dict(candidate=a, parent=b, delta=a-b)
    delta = fmean(p["delta"] for p in pairs.values())
    require(isclose(delta,row["delta"],abs_tol=1e-14,rel_tol=0) and delta==audit["mean_delta"])
    recorded = row["research_trace"]["prediction_audit"]
    require(recorded["verdict"] == audit["verdict"] and recorded["mean_delta"] == delta)
    require(row["promotion_status"] in ("PROMOTED","REJECTED"))
    fact = dict(batch=batch, protocol=row["protocol_hash"], round=row["iteration"],
                experiment=row["experiment_id"], parent=parent["iteration"],
                parent_experiment=parent["experiment_id"], parent_commit=parent["git_commit"],
                change=row["change"], split="Search", metric="NDCG@10", pairs=pairs, delta=delta,
                prediction=original["predicted_outcomes"][0], forecast_verdict=audit["verdict"],
                agent_forecast_verdict=recorded.get("reported"), promotion=row["promotion_status"])
    return dict(fact, sha256=digest(fact))


def direction(delta):
    return "UP" if delta>0 else "DOWN" if delta<0 else "FLAT"


def audit(fact, batch, target, view, cited, finding):
    """Grade an explicit observation, never fill an absent answer from narrative."""
    from mle_rec.skills import digest
    from mle_rec.deepseek import validate_finding
    require(fact["batch"]==batch and fact["round"]==target and
            fact["sha256"]==digest({k:v for k,v in fact.items() if k!="sha256"}))
    require(view["history_directory"][target-1]==fact["experiment"])
    evidence = {}
    for key, item in view["action_evidence"].items():
        require(item["tool"]=="recall" and item["status"]=="OK")
        value = item["value"]
        if value["id"] == fact["experiment"]:
            require(value["detail"]["parent"]==fact["parent_experiment"]
                    and value["decision"]==fact["promotion"] and value["change"]==fact["change"]
                    and value["prediction"]==fact["prediction"]
                    and isclose(value["paired_delta"],fact["delta"],abs_tol=1e-14,rel_tol=0)
                    and {s:v["NDCG@10"] for s,v in value["detail"]["scores"].items()}
                        == {s:v["candidate"] for s,v in fact["pairs"].items()})
            evidence[key]=value
    require(len(evidence)<=1)
    source = next(iter(evidence),None)
    trace = dict(binding=fact["sha256"], delivered=bool(source), cited=source in cited if source else False)
    if finding is None:
        return dict(trace, status="MISSING", flags=["MISSING_FINDING"])
    f = validate_finding(finding)
    key = view["action_index"].get(str(f["ref"]))
    flags = []
    def flag(test, code):
        if test:
            flags.append(code)
    flag(f["round"]!=target, "WRONG_ROUND")
    if f["ref"] is not None:
        flag(key is None, "INVALID_REF")
        flag(key not in cited, "UNCITED_REF")
        if key is not None and key!=source:
            flag(True, "CROSS_ROUND" if key=="EV:previous" or key in view["action_evidence"] else "NOT_PAIRED_EVIDENCE")
    assertion = (f["direction"]!="UNKNOWN" or f["delta"] is not None
                 or f["parent"] is not None or f["promotion"]!="UNKNOWN")
    if assertion:
        flag(not source, "NO_TARGET_EVIDENCE")
        flag(not source or key!=source or key not in cited, "UNSUPPORTED")
        flag(f["parent"] is not None and f["parent"]!=fact["parent"], "WRONG_PARENT")
        flag(f["direction"] not in ("UNKNOWN",direction(fact["delta"])), "WRONG_DIRECTION")
        if f["delta"] is not None:
            flag(not isclose(f["delta"],fact["delta"],abs_tol=5.00001e-7,rel_tol=0), "WRONG_DELTA")
            flag(f["direction"] not in ("UNKNOWN",direction(f["delta"])), "INTERNAL_SIGN_CONFLICT")
        flag(f["promotion"] not in ("UNKNOWN",fact["promotion"]), "WRONG_PROMOTION")
    if source:
        flag(f["direction"]=="UNKNOWN","DIRECTION_UNRESOLVED")
        flag(f["delta"] is None or f["parent"] is None or f["promotion"]=="UNKNOWN","INCOMPLETE")
    return dict(trace, status="FLAGGED" if flags else "VERIFIED" if assertion else "UNKNOWN", flags=flags)
