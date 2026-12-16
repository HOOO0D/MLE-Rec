"""Search overlap with local history. Only the existing performance block is binding."""
from difflib import SequenceMatcher
from .schemas import Record


def novelty(row: Record, history: list[Record]) -> Record:
    change = row.get("change")
    matches = []
    for old in reversed(history):
        other = old.get("change")
        if not change or not other or old.get("protocol_hash") != row.get("protocol_hash"):
            continue
        if old.get("parent_commit") == row.get("parent_commit") and change == other:
            matches.append(dict(id=old["experiment_id"], kind="EXACT", reasons=["same parent and edit"]))
            continue
        reasons = []
        if (other["file"], other["variable"]) == (change["file"], change["variable"]):
            reasons.append("same variable")
            a, b = change["value"], other["value"]
            if all(type(x) in (float, int) for x in (a, b)) and abs(a-b) <= .15 * max(abs(a), abs(b)):
                reasons.append("nearby value")
        prior, new = old.get("hypothesis", ""), row.get("hypothesis", "")
        if prior and new and SequenceMatcher(None, prior.lower()[:512], new.lower()[:512]).ratio() >= .75:
            reasons.append("similar hypothesis")
        if (row.get("metric_name") and row.get("metric_name") == old.get("metric_name") and reasons):
            reasons.append("same objective")
        for field in ("target_component", "suspected_mechanism", "observation"):
            a, b = [r.get("structured_proposal", {}).get("hypothesis", {}).get(field, "")
                    for r in (row, old)]
            if a and b and SequenceMatcher(None, a.lower()[:512], b.lower()[:512]).ratio() >= .7:
                reasons.append(field)
        if reasons:
            matches.append(dict(id=old["experiment_id"], kind="NEAR", reasons=reasons))
    matches.sort(key=lambda m: m["kind"] != "EXACT")
    return dict(status="EXACT" if any(m["kind"] == "EXACT" for m in matches)
                else "NEAR" if matches else "NEW", references=matches[:8])
