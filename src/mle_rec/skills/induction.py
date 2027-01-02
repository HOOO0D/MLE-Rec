"""Prepare and persist an evidence-bound research suggestion."""
from __future__ import annotations

from .. import campaign
from ..memory import size
from ..schemas import dump, require
from .contract import MODE, OP, validate
from .evidence import compatible, evidence
from .lifecycle import due
from .methods import digest, now


def boundary_abstention(row):
    """A skipped experiment alone is never authority for a skill decision."""
    steps = row.get("actions") or []
    if (row.get("campaign_id") != "LIVE-C_17" or not due(row) or not steps
            or steps[-1].get("status") != "ABSTAINED"):
        return False
    step = steps[-1]
    purpose = step.get("purpose")
    require(step.get("name") == "abstain" and type(purpose) is str and 8 <= len(purpose.strip()) <= 200
            and row.get("reason") == row.get("plan") == purpose and row.get("promotion_status") == "SKIPPED"
            and row.get("execution_status") == "SKIPPED" and not row["trials"]
            and not any(row.get(k) for k in ("failure_type", "failed_stage", "submission", "change", "git_commit",
                                              "attempts", "confirmation", "job", "security_event"))
            and all(s.get("status") in ("OK", "EMPTY", "CLIPPED") for s in steps[:-1]),
            "invalid abstention integrity")
    return True


def review_basis(memory, task, state, iteration=3):
    """Use the original evidence selector, excluding the unmeasured current round."""
    ctx = evidence(memory, task, state, iteration)
    if not compatible(ctx):
        return "INCOMPATIBLE_PAIRED_EVIDENCE"
    if size(ctx) > task.context_bytes:
        return "INDUCTION_CONTEXT_LIMIT"
    return digest(ctx)


def _induction(task, state, row):
    arm = (state.get("study") or {}).get("comparison") or {}
    if "runtime" not in arm and getattr(task, "provider", None) != "deepseek":
        return None
    runtime = arm["runtime"]
    require(task.provider == "deepseek" and runtime["version"] == "p201-a" and runtime["unit"] == "LIVE-C"
            and runtime["live"] is (task.dataset_name != "synthetic") and arm["role"] == "main"
            and arm["evolve"] is True and state["campaign"]["skill_mode"] == MODE
            and task.distill_interval == 3 and due(row) and row.get("research_space") == runtime.get("research_space") and (row["trials"] or boundary_abstention(row))
            and row["structured_reflection"].get("request_skill") is True, "unauthorized induction")
    if not row["trials"]:
        from ..research_trace import check_calls
        check_calls(state, row)
        require(row["structured_reflection"]["skill_decision"]["choice"] == "REQUEST_INDUCTION",
                "unauthorized abstention induction")
    return runtime


def prepare(manager, row):
    task, state = manager.task, manager.state
    if not row["iteration"] or (row["iteration"] % task.distill_interval and
                                not (task.provider == "deepseek" and due(row))):
        return
    runtime = _induction(task, state, row)
    try:
        ctx = evidence(manager.memory, task, state, row["iteration"])
        if len(ctx["experiments"]) < 2 or size(ctx) > task.context_bytes:
            row["distillation_skip"] = "insufficient completed evidence or context cap"
            return
        if runtime and not compatible(ctx):
            row["distillation_skip"] = "INCOMPATIBLE_PAIRED_EVIDENCE"
            return
        if runtime and not row["trials"]:
            require(row.get("abstention_basis") == digest(ctx), "abstention evidence drift")
        fingerprint = row.setdefault("learned_context_sha256", digest(ctx))
        require(digest(ctx) == fingerprint, "learned context changed")
        reply = campaign.invoke(manager, row, OP, lambda: manager.agent.learn_skill(ctx))
        validate(ctx, reply)
        row["learned_output"] = reply
    except (ValueError, RuntimeError, KeyError, TypeError, AttributeError) as exc:
        if runtime:
            raise  # corrupted receipts or evidence cannot be recorded as voluntary abstention
        row["distillation_skip"] = "learned response or evidence failure: " + type(exc).__name__


def persist(memory, task, state, subject, row):
    if "learned_output" not in row:
        return
    runtime = _induction(task, state, row)
    eid = row["experiment_id"]
    versions = []
    ctx = evidence(memory, task, state, row["iteration"])
    if digest(ctx) != row["learned_context_sha256"]:
        row["distillation_skip"] = "evidence changed before archive"
        return
    item = validate(ctx, row["learned_output"])["method"]
    action = "abstain" if item is None else item["action"]
    if action == "retire":
        row["retirement_request"] = dict(parent=item["parents"][0], reason=item["reason"])
    elif item:
        sid = "learned-" + digest([ctx["scope"], eid, item])[:24]
        if action == "revise":
            sid = item["parents"][0].split("@")[0]
        version = memory.db.execute("SELECT coalesce(max(version),0)+1 FROM mem.skills WHERE id=?",
                                    (sid,)).fetchone()[0]
        support = [x["id"] for x in item["observations"]]
        skill = dict(skill_id=sid, version=version, scope=ctx["scope"], category="LEARNED",
            origin="AGENT", strategy=MODE, campaign=task.campaign_id, episode=eid, iteration=row["iteration"],
            group=(state.get("study") or {}).get("batch"), created_at=now(), confidence=0.,
            name=item["name"], description=item["problem"], procedure=" ".join(item["steps"]),
            preconditions=[item["trigger"]], expected_outcome=item["prediction"],
            applicable_backbones=[subject["backbone"]], applicable_tasks=[subject["task"]],
            applicable_datasets=[subject["dataset"]], target=ctx["experiments"][support[0]]["target"],
            supporting_experiments=support, counter_evidence=list(item["counter_evidence"]),
            validation_ids=[], method=item, content_hash=digest(item),
            lineage={key:ctx["parents"][key]["content_hash"] for key in item["parents"]})
        if runtime:
            require(action == "new" and version == 1, "one new LIVE-C skill only")
            skill.update(runtime_sha256=digest(runtime), synthetic=not runtime["live"])
        memory.skills._save(skill, "PROPOSED", action)
        memory.skills.organize(sid, version, counter_evidence=list(item["counter_evidence"]),
                               validation_plan=item["verification"])
        versions.append([sid, version])
    memory.db.execute("INSERT INTO mem.distillations VALUES(?,?,?,?)",
                      (eid, dump([MODE, action]), dump(versions), now()))
