"""Canonical experiment summaries and archive columns."""
from __future__ import annotations

from ..schemas import Record, dump


def summary(record: Record) -> Record:
    return {k: record.get(k) for k in (
        "experiment_id", "iteration", "hypothesis", "modification_summary", "primary_metric",
        "secondary_metrics", "promotion_status", "delta", "reflection", "failed_stage",
        "failure_type", "trajectory")}


def episode_values(t, s, r, scope, subject):
    """Canonical archive columns except the timestamp, also used for read-only checks."""
    duplicate = r["duplicate"]
    hypothesis = {k: r[k] for k in ("hypothesis", "plan", "modification_summary")}
    if "structured_proposal" in r:
        hypothesis["structured_proposal"] = r["structured_proposal"]
    # A rolled-back Store.save may retry with the already enriched dict.
    if "research_trace" in r:
        hypothesis["research_trace"] = r["research_trace"]
    facts = {k: v for k, v in r.items() if k not in (*hypothesis, "reflection", "structured_reflection", "repair_history")}
    facts.update(subject, scope=scope)
    if (s.get("study") or {}).get("batch"):
        facts["memory_group"] = s["study"]["batch"]
    hypotheses = dict(hypothesis, repairs=[h.get("structured_proposal") or h.get("hypothesis")
                                            for h in r.get("repair_history", [])])
    facts["repair_history"] = [{k: v for k, v in h.items() if k not in ("hypothesis", "structured_proposal")}
                               for h in r.get("repair_history", [])]
    projection = summary(r)
    projection["duplicate"] = duplicate["status"]
    projection["execution_status"] = r["execution_status"]
    return (r["experiment_id"], t.campaign_id, r["iteration"], scope, t.backbone_name, t.dataset_name, t.task_type,
            duplicate["signature"], duplicate["direction"], dump(facts), dump(hypotheses),
            dump({k: r[k] for k in ("reflection", "structured_reflection") if k in r}), dump(projection))
