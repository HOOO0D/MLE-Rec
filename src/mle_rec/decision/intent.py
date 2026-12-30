"""Typed intervention declarations, candidate provenance and Search attribution."""
from ..schemas import require
from ..skills import digest


VERSION = "declared-intervention-v1"


def declaration(hypothesis, change):
    """Compare the agent's separate declaration with the resolved executable edit."""
    claim = hypothesis.get("proposed_intervention")
    require(type(claim) is dict and set(claim) == {"variable", "value"},
            "invalid intervention declaration")
    require(claim["variable"] == change["variable"], "intervention target mismatch")
    require(digest(claim["value"]) == digest(change["value"]), "intervention value mismatch")
    return claim


def candidate(row, parent):
    """G0 separately reconstructs the actual source and method from the parent."""
    from .. import sampling
    change = row["change"]
    proposal = row["structured_proposal"]
    claim = declaration(proposal["hypothesis"], change)
    require(digest(proposal["change"]) == digest(change) and
            proposal["hypothesis"]["target_component"] == claim["variable"] and
            row["parent_commit"] == parent["git_commit"] and
            row["parent_experiment_id"] == parent["experiment_id"] and
            row["changed_files"] == [change["file"]], "intervention lineage mismatch")
    expected = {k: dict(v) for k, v in parent["numeric_settings"].items()}
    if change["file"] != sampling.FILE:
        expected[change["file"]][claim["variable"]] = claim["value"]
    require(digest(expected) == digest(row["numeric_settings"]), "intervention settings mismatch")
    require(row["method_sha256"] == sampling.method_hash(row["method"]), "intervention method drift")
    return digest([VERSION, row["protocol_hash"], row["experiment_id"], row["parent_commit"],
                   row["git_commit"], row["manifest"], row["method_sha256"], expected, claim])


def measurements(state, row, parent):
    """Only observations bound to the checked candidate can support a claim."""
    from ..observations import stamp
    identity = candidate(row, parent)
    require(identity == row.get("candidate_binding") and row["protocol_hash"] == state["protocol_hash"],
            "unbound candidate")
    seeds = [t["seed"] for t in row["trials"]]
    require(seeds and seeds == row["random_seeds"][:len(seeds)] and len(set(seeds)) == len(seeds),
            "intervention seed drift")
    for trial in row["trials"]:
        seed = trial["seed"]
        diag = row["diagnostics"][str(seed)]
        require(diag["weights"] == trial["checkpoint_hash"] and diag["binding"] == stamp(state, row, seed, diag),
                "unbound intervention measurement")
    return digest([identity, [(t["seed"], t["checkpoint_hash"], t["metrics"]) for t in row["trials"]]])


def assessment(state, row, parent, forecast):
    """Keep the execution, direction of effect, forecast and promotion independent."""
    result = dict(execution="NOT_MEASURED", effect="UNKNOWN", prediction="NOT_TESTED",
                  decision=row["promotion_status"], mechanism="UNVERIFIED")
    if not row["trials"]:
        if row.get("failure_type") == "RESEARCH_DESIGN_ERROR":
            result["execution"] = "DESIGN_ERROR"
        return result
    result.update(execution="VERIFIED", measurement=measurements(state, row, parent))
    if forecast.get("complete"):
        delta = forecast["mean_delta"]
        result.update(effect="POSITIVE" if delta > 0 else "NEGATIVE" if delta < 0 else "FLAT",
                      prediction=forecast["verdict"])
    return result
