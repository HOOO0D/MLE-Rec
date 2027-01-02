"""Translate public indices and validate responses without sending requests."""
import re
from ..experiment.recommendation.interventions.space import preflight_task

from .. import ablation, context as research, egress, sampling, scoring
from ..skills import contract as skill_contract
from ..skills import evidence as skill_evidence
from ..skills import lifecycle as skill_lifecycle
from ..schemas import dump, require
from ..skills import digest
from . import contracts as actions
from .stages import PLAN, REFLECT, validate_finding


def public_view(op, ctx, unit, role, live, space, condition):
    view = egress.outbound(op, ctx, unit, role, live, space, condition)
    stage = ctx.get("split_stage")
    if stage is None:
        return view
    require(stage in ("acquire","assess","design") and op == actions.OP and
            unit == "LIVE-C" and role == "main" and condition == "M2" and
            view.get("history_protocol") == "p23-local-v1", "invalid split stage")
    view["split_stage"] = stage
    if stage == "design":
        # Only the agent's six original typed fields. No evaluator labels, corrections or prose.
        view["prior_finding"] = validate_finding(ctx["prior_finding"])
    else:
        require("prior_finding" not in ctx, "unexpected previous finding")
        if stage == "acquire":
            # Only public, canonical change labels. Do not export any archive fields.
            catalog = ctx["catalog"]
            require(type(catalog) is list and len(catalog)==len(view["history_directory"]),
                    "bad catalog size")
            changes = [egress._change(c,unit,space) for c in catalog]
            require(all(c and not ablation.generated(c) for c in changes), "bad historical change")
            view["catalog"] = [dict(id=k,variable=c["variable"],value=c["value"])
                               for k,c in zip(view["history_directory"],changes)]
            for item in view["action_evidence"].values():
                val=item["value"]
                require(item["tool"]=="recall" and
                        val["change"]==changes[view["history_directory"].index(val["id"])],
                        "unbound catalog entry")
        view["tools"] = {"recall": "one earlier round or null"} if stage == "acquire" else {}
    return view


def split_answer(view, answer):
    if view["split_stage"] == "assess":
        return validate_finding(answer)
    require(view["split_stage"] == "acquire" and type(answer) is dict and
            set(answer) == {"sufficiency","missing","missing_round","round","purpose"}, "invalid retrieval choice")
    gaps = answer["missing"]
    require(answer["sufficiency"] in ("SUFFICIENT","INSUFFICIENT","UNSURE") and
            type(gaps) is list and all(k in ("parent","delta","promotion") for k in gaps)
            and len(set(gaps))==len(gaps), "invalid gap categories")
    missing = answer["missing_round"]
    require(missing is None or type(missing) is int and 1 <= missing <= len(view["history_directory"]),
            "invalid missing round")
    n, purpose = answer["round"], answer["purpose"]
    require(type(purpose) is str and 4 <= len(purpose.strip()) <= 200 and
            not re.search(r"[\r\n]|://|EV:", purpose), "action purpose")
    if n is not None:
        actions.validate(dict(name="recall",parameters=dict(round=n),purpose=purpose,
                              evidence_ids=["EV:champion"]),view)
    return answer


def _resolve_induction(view, reply):
    """Keep provider reply hash and canonical evidence hash separately reconstructible."""
    item = reply.get("method")
    if item is None:
        return reply
    require(type(item) is dict and set(reply) == {"method"}, "invalid induction shape")
    ids = item.get("observations")
    require(type(ids) is list and all(type(i) is int for i in ids) and skill_evidence.compatible(view)
            and ids in (skill_evidence.groups(view) if view.get("window") in skill_lifecycle.EXTENDED[1:] else [[1, 2]]),
            "invalid induction references")
    facts = {x["fact"]["iteration"]: x["fact"] for x in view["experiments"].values()}
    return dict(method=dict(item, observations=[facts[i] for i in ids]))


def _resolve_plan(view, reply):
    """Resolve a single, typed citation format against this exact outbound request."""
    if not isinstance(reply, dict) or reply.get("status") != "PROPOSED":
        return reply
    h = reply.get("hypothesis")
    ids = h.get("evidence_ids") if isinstance(h, dict) else None
    require(type(ids) is list and ids, "evidence IDs required")
    require("EV:" not in dump(dict(reply, hypothesis=dict(h, evidence_ids=[]))),
            "evidence ID outside citation field")
    options = view["evidence_index"]
    if all(type(i) is int for i in ids):
        require(all(str(i) in options for i in ids), "unknown proposal evidence index")
        ids = [options[str(i)] for i in ids]
    else:
        # Existing structured clients may still copy exact canonical IDs. Never guess an alias.
        require(all(type(i) is str for i in ids), "invalid proposal evidence type")
        require(set(ids) <= set(options.values()), "unknown proposal evidence ID")
    require(len(set(ids)) == len(ids), "duplicate proposal evidence")
    require("EV:champion" in ids, "missing proposal champion")
    return dict(reply, hypothesis=dict(h, evidence_ids=ids))


def _resolve_change(view, args):
    """Reject raw values even if valid. Diagnose without storing model content."""
    space = view["training_contract"].get("research_space")
    menu = egress.change_index(view["legal_changes"], space)
    require(digest(menu) == digest(view["change_index"]), "change index drift")
    parent = view["training_contract"]["parent"]["exponent"]
    if "design" in args:
        require(space == ablation.BPR_SPACE and not {"change_id", "change"}.intersection(args),
                "ambiguous design")
        params = dict(args)
        item = params.pop("design")
        require(type(item) is dict and set(item) == {"variable", "value"}, "design fields")
        change = dict(file=sampling.FILE, **item)
        ablation.canonical(change)  # preserve original ordering for the signed response digest
        require(ablation.permitted(change, view), "repeated design")
        return dict(params, change=change)
    if "change" in args:
        require("change_id" not in args, "ambiguous sampler selection")
        raw = args["change"]
        require(type(raw) is dict and set(raw) == {"file", "variable", "value"} and
                raw["file"] == sampling.FILE and raw["variable"] == sampling.VARIABLE, "forbidden sampler edit")
        value = raw["value"]
        require(type(value) in (int, float), "sampler value type")
        require(value in sampling.DOMAIN, "sampler value outside domain")
        require(value != parent, "unchanged sampler")
        require(raw in view["legal_changes"], "unavailable sampling change")
        raise ValueError("change id required")
    require("change_id" in args, "change id required")
    params = dict(args)
    key = params.pop("change_id")
    require(type(key) is int, "change id type")
    if space == ablation.BPR_SPACE:
        require(1 <= key <= len(ablation.registry()), "change id outside domain")
        require(str(key) in menu, "unavailable BPR change")
        params["change"] = dict(menu[str(key)])
        return params
    require(1 <= key <= len(sampling.DOMAIN), "change id outside domain")
    require(sampling.DOMAIN[key - 1] != parent, "unchanged sampler")
    require(str(key) in menu, "unavailable sampling change")
    params["change"] = dict(menu[str(key)])
    return params


def _resolve_action(view, reply):
    """An explicit alternate wire format, never a repair of malformed legacy actions."""
    require(view.get("action_format") == egress.ACTION_FORMAT and
            set(reply) == {"name", "purpose", "parameters", "refs"}, "action fields")
    name, args, refs = reply["name"], reply["parameters"], reply["refs"]
    require(type(name) is str and name in view["tools"], "action menu")
    require(type(args) is dict, "action parameters")
    require(actions.size(reply) <= 12288, "action too large")
    index = egress.action_index(research.available_ids(view))
    require(index == view["action_index"], "action index drift")
    require(type(refs) is list and refs and all(type(i) is int for i in refs), "action ref type")
    require(len(set(refs)) == len(refs), "action ref duplicate")
    require(all(str(i) in index for i in refs), "action ref unknown")
    ids = [index[str(i)] for i in refs]
    if name in ("diagnose", "compare", "history"):
        require(set(args) == {"id"} and type(args["id"]) is int and args["id"] in refs,
                "missing cited target")
        args = dict(id=index[str(args["id"])])
    elif name == "abstain":
        require(not args, "invalid abstention")
        require(type(reply["purpose"]) is str and len(reply["purpose"].strip()) >= 8
                and reply["purpose"].strip() != "<specific public reason>", "missing public abstention reason")
    elif name == "submit":
        h = args.get("hypothesis")
        require(type(h) is dict and "evidence_ids" not in h, "action nested refs")
        require("EV:champion" in ids, "missing proposal champion")
        require(all(e not in view["action_evidence"] or view["action_evidence"][e].get("value")
                    for e in ids), "missing action evidence")
        args = _resolve_change(view, args)
        if view["training_contract"].get("research_space") == ablation.BPR_SPACE:
            require("target_component" not in h, "duplicate design target")
            if view.get("intent_protocol"):
                from .intent import declaration
                declaration(h, args["change"])
            h = dict(h, target_component=args["change"]["variable"])
        args = dict(args, hypothesis=dict(h, evidence_ids=ids.copy()))
    return dict(name=name, purpose=reply["purpose"], parameters=args, evidence_ids=ids)


def indexed_reply(action, index, menu, space=None):
    """Reconstruct the wire object for receipt verification, without storing a second reply."""
    refs = {eid: int(i) for i, eid in index.items()}
    name, args, ids = action["name"], action["parameters"], action["evidence_ids"]
    require(ids and len(set(ids)) == len(ids) and set(ids) <= refs.keys(), "unbound indexed action")
    if name in ("diagnose", "compare", "history"):
        require(set(args) == {"id"} and args["id"] in ids, "missing cited target")
        args = dict(id=refs[args["id"]])
    elif name == "submit":
        h = dict(args["hypothesis"])
        require(h.pop("evidence_ids") == ids and "EV:champion" in ids, "inconsistent submission")
        args = dict(args, hypothesis=h)
        change = args.pop("change")
        if space == ablation.BPR_SPACE:
            require(h.pop("target_component", None) == change["variable"], "inconsistent BPR target")
        require("change_id" not in args and "design" not in args, "change index drift")
        if ablation.generated(change):
            ablation.canonical(change)
            args["design"] = dict(variable=change["variable"], value=change["value"])
        else:
            matches = [int(k) for k, item in menu.items() if digest(item) == digest(change)]
            require(len(matches) == 1, "change index drift")
            args["change_id"] = matches[0]
    return dict(name=name, purpose=action["purpose"], parameters=args, refs=[refs[e] for e in ids])


def _validate(op, view, reply, context):
    """Validate before a raw action could enter campaign.invoke's operation cache.

    This is a wire preflight only. The Harness still rechecks proposals using the
    real task (including exact dataset dimensions), context and all local gates.
    """
    if op == REFLECT:
        return actions.check_reflection(view, dict(reply))  # Keep wire indices for the real agent.
    if op == skill_contract.OP:
        skill_contract.validate(view, reply)
        return
    if op == actions.OP:
        try:
            actions.validate(reply, view)
        except ValueError as exc:
            # Refine the existing generic rejection without recording any reply fields.
            if exc.args != ("invalid action",):
                raise
            require(set(reply) == {"name", "purpose", "parameters", "evidence_ids"}, "action fields")
            require(type(reply["name"]) is str and reply["name"] in view["tools"], "action menu")
            require(type(reply["parameters"]) is dict, "action parameters")
            require(actions.size(reply) <= 12288, "action too large")
            raise ValueError("action purpose") from None
        if reply["name"] != "submit":
            return
        if view.get("action_format") == egress.ACTION_FORMAT:
            require("EV:champion" in reply["evidence_ids"], "missing proposal champion")
        require(all(e not in view["action_evidence"] or view["action_evidence"][e].get("value")
                    for e in reply["evidence_ids"]), "missing action evidence")
        reply = reply["parameters"]
        if "external_evidence" in view:
            # Validate the local license and receipt, not just the smaller wire projection.
            view = dict(view, external_evidence=context["external_evidence"])
    task = preflight_task(view, generated_score=op == PLAN)
    research.proposal(task, view, reply)


def resolve(operation, view, reply, context, receipt, *, unit, role, focus, space):
    """Keep the wire hash and canonical action distinct, including partial reflections."""
    if view.get("split_stage") in ("acquire", "assess"):
        answer = split_answer(view, reply)
        receipt.update(status="OK", reply_sha256=digest(reply),
                       action_index_sha256=digest(view["action_index"]))
        return answer
    original = reply
    if focus is not None and "split_stage" not in view and reply.get("name") in ("submit","abstain"):
        reply = dict(reply)
        require("finding" in reply, "missing finding")
        receipt["finding"] = validate_finding(reply.pop("finding"))
        required = {"name","purpose","parameters","refs"}
        require(required <= reply.keys(), "missing action field")
        require(reply.keys() == required, "extra action field")
    resolved = _resolve_plan(view, reply) if operation == PLAN else reply
    if operation == skill_contract.OP:
        resolved = _resolve_induction(view, reply)
    indexed = operation == actions.OP and unit == "LIVE-C" and "refs" in reply
    if indexed:
        resolved = _resolve_action(view, reply)
    if operation == actions.OP and unit == "LIVE-C" and not indexed and reply.get("name") == "submit":
        args = reply.get("parameters")
        if type(args) is dict and "change" in args:
            _resolve_change(view, args)  # Diagnostic only. Raw edits always fail.
    checked = _validate(operation, view, resolved, context)
    if operation == REFLECT and space:
        audit = research.component_audit(checked)
        require(role == "main" or audit["status"] == "COMPLETE", "partial validation reflection")
        receipt["reflection_audit"] = audit
        if audit["status"] == "PARTIAL":
            # A settled response with valid cited reflection. Bind just the accepted projection.
            reply = research.assessment_wire(checked, view["evidence_index"])
            receipt["reply_binding"] = "ACCEPTED_FIELDS_ONLY"
    if operation == actions.OP and unit == "LIVE-C":
        require(indexed, "action fields")
        require(digest(indexed_reply(resolved, view["action_index"], view["change_index"], space)) == digest(reply),
                "action index drift")
        receipt.update(action_format=egress.ACTION_FORMAT, action_index_sha256=digest(view["action_index"]),
                       change_index_sha256=digest(view["change_index"]))
    receipt.update(status="OK", reply_sha256=digest(original if focus is not None else reply))
    return resolved
