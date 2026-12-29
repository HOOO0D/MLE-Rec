"""Offline D5.3 replay of only the pinned public D5.2 evidence, with no inferred agent fields."""
import hashlib
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import d53_build as build

RECEIPT = "09839fd1cb5bf185146ebe1ec89ddb50361ff2a1d28e4042535c8a938be75a89"


def points(row):
    return {seed: dict(scores=values) for seed, values in row["per_seed"].items()}


def replay():
    from mle_rec import learned, live_cycle
    from mle_rec.schemas import require

    raw = (build.ROOT / "docs/p201d52/live_evidence_1225.json").read_bytes()
    require(hashlib.sha256(raw).hexdigest() == RECEIPT, "unexpected D5.2 receipt")
    data = json.loads(raw)
    rows = data["rounds"]
    result = dict(receipt_sha256=RECEIPT, batch=data["batch"], historical_source=data["source"],
                  comparison="offline replay of the original primary rules only", forecasts=[], windows=[])
    contrasts, experiments = {}, {}
    for i, row in enumerate(rows[1:], 1):
        parent = rows[row["parent"]]
        require(row["iteration"] == i and parent["iteration"] < i, "parent drift")
        eid = f"LIVE-C_17-{i:04d}"
        record = dict(experiment=eid, decision=row["decision"], change=row["change"],
                      measured=points(row), parent_by_seed=points(parent))
        audit = live_cycle.prediction_audit(record, dict(predicted_outcomes=row["predictions"]))
        old = row["online"]
        require(audit["complete"] and audit["mean_score"] == row["means"]["NDCG@10"]
                and audit["paired_delta"]["NDCG@10"] == old["paired_delta"]["NDCG@10"]
                and audit["verdict"] == row["offline_mean_gt"]["verdict"], "D5.2 comparison drift")
        # Legacy prose is never re-labelled as a structured answer.
        checked = live_cycle.reflected(audit, dict(INTERPRETATION=row["reflection"]))
        result["forecasts"].append(dict(iteration=i, parent=row["parent"], rule=row["predictions"][0],
            mean=audit["mean_score"], old_verdict=old["verdict"], old_reason=old.get("reason"),
            old_prefix=old["reported"], old_consistency=old["consistency"],
            replay_verdict=checked["verdict"], reported=checked["reported"],
            consistency=checked["consistency"], decision=row["decision"]))
        if i in learned.WINDOWS:
            snapshot, = [x for x in data["preseal_eligibility"] if x["iteration"] == i]
            prior = row["prior_shown"]
            require(prior == snapshot["prior"] == list(contrasts), "history exposure drift")
            ctx = dict(experiments=experiments, window=i)
            require(learned.compatible(ctx) == snapshot["compatible"]
                    and learned.groups(ctx) == snapshot["groups"], "eligibility drift")
            negatives = live_cycle.negative_iterations([contrasts[j] for j in prior])
            result["windows"].append(dict(iteration=i, prior=prior, negative_iterations=negatives,
                compatible_groups=learned.groups(ctx), decision=row["induction"],
                negative_evidence_scope="UNREPORTED",
                cited_in_proposal=row["cited"], tool_calls=row["tools"]))
        contrasts[i] = record
        target = [row["change"][k] for k in ("file","variable")]
        delta = audit["mean_delta"]
        experiments[eid] = dict(target=target, fact=dict(iteration=i, decision=row["decision"],
            direction="better" if delta > 0 else "worse" if delta < 0 else "flat"))
    return result


if __name__ == "__main__":
    print(json.dumps(dict(candidate=build.build(), **replay()), indent=2))
