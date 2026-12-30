"""Local evidence provenance for historical failure assessments. No retrieval authority."""
import re
from decimal import Decimal

from ..schemas import require
from ..skills import digest


PROTOCOL = "prior-search-v1"
SCOPED = "bound-limit-v1"
# No additional targets, numbers or references may be introduced by the rationale.
LIMITS = ("SETTING_SPECIFIC", "MECHANISM_UNTESTED", "CONDITIONAL_PATTERN", "LIMITED_EVIDENCE")


def limitation(reason):
    require(type(reason) is str and reason in LIMITS, "negative_evidence unbound_reason")


SCOPES = {"LOCAL_ONLY": "LOCAL_OBSERVATION", "REUSABLE": "TRANSFER_HYPOTHESIS",
          "INSUFFICIENT_EVIDENCE": "UNRESOLVED"}


def select(rounds, eligible, reason):
    """The model cites a subset. Values and provenance come exclusively from the ledger."""
    require(type(rounds) is list and rounds and all(type(i) is int and i > 0 for i in rounds)
            and rounds == sorted(set(rounds)) and set(rounds) <= set(eligible),
            "negative_evidence invalid_rounds")
    # A prose assertion cannot be reconciled like a structured measurement.
    prose = re.sub(r"\b(?:L2|NDCG@10|Recall@10|Hit@10)\b", "", reason, flags=re.I)
    require(not any(c.isdecimal() for c in prose) and not re.search(
        r"\b(current|today|this (round|trial|result|experiment))\b|本轮|当前|此次", reason, re.I),
        "negative_evidence unbound_reason")
    return rounds


def bind(judgment, traces, batch, *, scoped=False):
    eligible = [t for t in traces if t["observed"]["decision"] == "REJECTED"
                and t.get("prediction_audit", {}).get("complete")
                and t["prediction_audit"]["mean_delta"] < 0]
    ids = [t["iteration"] for t in eligible]
    selected = select(judgment.get("rounds"), ids, judgment["reason"])
    if scoped:
        limitation(judgment["reason"])
    facts = []
    for t in eligible:
        if t["iteration"] not in selected:
            continue
        audit = t["prediction_audit"]
        facts.append(dict(experiment=t["experiment_id"], parent=t["parent_experiment_id"],
                          parent_commit=t["parent_commit"], decision=t["observed"]["decision"],
                          delta=audit["mean_delta"], prediction=audit["verdict"],
                          trace_sha256=digest(t)))
        if scoped:
            receipt = t.get("intent_audit", {})
            require(receipt.get("execution") == "VERIFIED" and receipt.get("effect") == "NEGATIVE",
                    "unverified negative source")
            facts[-1].update(target=t["hypothesis"]["target"], value=t["hypothesis"]["value"],
                             measurement=receipt["measurement"])
    require(batch and len(facts) == len(selected), "missing prior evidence")
    return dict(scope=judgment["scope"], reason=judgment["reason"], iterations=selected,
                eligible_iterations=ids, protocol=SCOPED if scoped else PROTOCOL, batch=batch, facts=facts,
                knowledge=SCOPES[judgment["scope"]], interpretation="UNVERIFIED")


def audit_history(rounds):
    """Flag unique rounded references to the current paired delta in legacy public reports.

    This narrow diagnostic never certifies free text or edits a historical decision.
    """
    findings = []
    for row in rounds:
        claim = row.get("negative_evidence")
        if not claim:
            continue
        i = row["round"]
        candidates = [r for r in rounds if r["round"] in claim["iterations"] and r["round"] < i]
        require([r["round"] for r in candidates] == claim["iterations"] and all(
            r["decision"] == "REJECTED" and r["delta"] < 0 for r in candidates), "invalid prior scope")
        numbers = re.findall(r"(?<![\w.])[+-]?\d+\.\d{5,}(?!\d)", claim["reason"].replace("−", "-"))
        matches = []
        for token in numbers:
            value = Decimal(token)
            tolerance = Decimal(5).scaleb(value.as_tuple().exponent - 1)
            source = [r["round"] for r in [*candidates, row] if r.get("delta") is not None
                      and abs(Decimal(str(r["delta"])) - value) <= tolerance]
            if source == [i]:
                matches.append(token)
        findings.append(dict(round=i, historical_scope=claim["iterations"], matching_current_delta=matches,
                             status="CURRENT_DELTA_IN_PRIOR_REASON" if matches else "UNVERIFIED"))
    return findings
