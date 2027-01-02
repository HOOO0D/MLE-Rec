"""Frozen skill opportunities, consumption and audit. No provider or training access."""
from ..schemas import require

VERSION = "prior-review-v1"
DEFAULT = (3, 5)
EXTENDED = (3, 5, 6)


def windows(record):
    version = record.get("lifecycle")
    require(version in (None, VERSION), "unknown skill lifecycle")
    return EXTENDED if version else DEFAULT


def due(row):
    i = row.get("iteration")
    return i == 3 or bool(row.get("research_space") and i in windows(row)[1:]
                          and row.get("generation_used") is False)


def cutoff(rows):
    """A settled generation, including null, closes the single generation slot."""
    if not rows or not rows[0].get("research_space"):
        return 3
    slots = windows(rows[0])
    return next((i for i in slots if i < len(rows) and "learned_output" in rows[i]), slots[-1])


def verify_slots(rows, runtime):
    consumed = False
    for i, row in enumerate(rows):
        require(row["iteration"] == i, "out-of-order skill history")
        require(row.get("lifecycle") == runtime.get("lifecycle"), "lifecycle drift")
        if i in windows(runtime)[1:] and runtime.get("research_space"):
            require(row.get("generation_used") is consumed, "generation slot drift")
        else:
            require("generation_used" not in row, "unexpected generation flag")
        if "learned_output" in row:
            require(i in windows(runtime) and due(row) and not consumed, "unexpected generation")
            consumed = True


def terminal(runtime, iterations):
    return runtime.get("lifecycle") == VERSION and iterations == EXTENDED[-1]


def review(outcome, followup, rows):
    """Describe measured use, without changing the independently decided status."""
    from .evidence import paired_search
    validated = outcome["decision"] == "VALIDATED"
    uses = []
    for checkpoint in followup:
        if not (checkpoint["claimed"] and checkpoint["measured"]):
            continue
        i = checkpoint["iteration"]
        require(validated and checkpoint["visible"] and checkpoint["allocated"] and 0 < i < len(rows),
                "unvalidated skill exposure")
        row = rows[i]
        parent = rows[row["parent_iteration"]]
        evidence = paired_search(row, parent, row["random_seeds"])
        uses.append(dict(iteration=i, parent=row["parent_iteration"], decision=row["promotion_status"],
                         delta=evidence["delta"], wins=evidence["wins"]))
    # A failed trial does not by itself falsify a method. Keep revision and
    # activation authority out of the development report.
    if not validated:
        status = "NOT_VALIDATED"
    elif not followup:
        status = "NO_FOLLOWUP"
    elif not uses:
        status = "NO_MEASURED_USE"
    elif any(x["delta"] < 0 for x in uses):
        status = "REVIEW_COUNTEREVIDENCE"
    else:
        status = "MEASURED_USE"
    return dict(decision=outcome["decision"], validation_phase=outcome["phase"],
                opportunities=sum(bool(c["visible"]) for c in followup), measured_claims=uses,
                status=status, validated_without_followup=validated and not followup)
