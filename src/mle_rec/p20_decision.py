"""Frozen P20 offline decisions. Policies receive only the current public action view."""
from . import method_evidence as evidence
from .research_trace import PREDICTION
from .schemas import require

VERSION = "p20-chain-v1"
INTENTS = ("favor-frequent", "favor-rare")
FIXED = (("diagnose", "search", "read", "submit"), ("memory", "abstain"))


def _action(name, purpose, args=None, ids=None):
    return dict(name=name, purpose=purpose, parameters=args or {}, evidence_ids=ids or ["EV:champion"])


def _memory():
    return _action("memory", "Check earlier sampling outcomes", dict(query="negative frequency"))


def _review(view, tool=None):
    if view["step"] == 1:
        return _memory()
    history = view["retrieved_memory"].get("experiments", [])
    if len(history) != 1 or history[0]["applicability"] != "SAME_SCOPE":
        return _action("abstain", "No unique prior local trial to review")
    prior, = history
    key = prior["evidence_id"]
    if prior["decision"] not in ("PROMOTED", "REJECTED"):
        return _action("abstain", "Earlier round supplied no validated contrast", ids=[key])
    if tool and view["step"] == 2 and tool in view["tools"]:
        return _action(tool, "Review the previous sampling experiment", dict(id=key), [key])
    ids = [key]
    last = view["last_observation"]
    if last["name"] == tool and last["status"] == "OK":
        ids.append(last["evidence_id"])
    reason = ("Prior trial was rejected; no independent rule justifies repeating it"
              if prior["decision"] == "REJECTED" else "Prior rule already promoted; no new contrast")
    return _action("abstain", reason, ids=ids)


def _supported(view):
    """P18 binds the only possible edit to the delivered body, not to an intent."""
    local = evidence.diagnostic(view)
    if local and "method_evidence" not in view:
        return _action("abstain", "No source authority for the proposed rule", ids=[local])
    decision = evidence.decide(view)
    if decision["name"] == "submit":
        decision["parameters"]["hypothesis"]["predicted_outcomes"] = [PREDICTION]
    return decision


def manual(view, request):
    if request["round"] == 2:
        return _review(view, "history")
    decision = _supported(view)
    if decision["name"] == "submit":
        value = decision["parameters"]["change"]["value"]
        if (value > 0) != (request["intent"] == "favor-frequent"):
            return _action("abstain", "Supported rule conflicts with the specified direction",
                           ids=decision["evidence_ids"])
    return decision


def fixed(view, request):
    # Fixed sequence and +1 contrast. A failed precondition cannot select a substitute.
    decision = _review(view) if request["round"] == 2 else _supported(view)
    if decision["name"] == "submit" and decision["parameters"]["change"]["value"] != 1.0:
        return _action("abstain", "Body does not support the preregistered unit exponent",
                       ids=decision["evidence_ids"])
    require(decision["name"] in (request["step_name"], "abstain"), "fixed decision drift")
    return decision


def adaptive(view, request):
    """Replaceable offline policy: check duplication first, then require usable diagnostics."""
    if request["round"] == 2:
        return _review(view, "compare")
    if view["step"] == 1:
        return _memory()
    if view["step"] == 2:
        if view["last_observation"]["status"] != "EMPTY":
            return _action("abstain", "No clean starting history for a new contrast")
        return _action("diagnose", "Check parent Search coverage and training exposure", dict(id="EV:champion"))
    local = evidence.diagnostic(view)
    if local:
        seeds = view["action_evidence"][local]["value"]["seeds"]
        if not seeds or not all(s["status"] == "AVAILABLE" and s["groups"] and s["total_updates"]
                                and s["sampling"]["draws"] for s in seeds.values()):
            return _action("abstain", "Missing subgroup or training support", ids=[local])
    return _supported(view)


# Only reviewed local implementations, versioned and frozen with the Study code.
POLICIES = {"manual-v1": manual, "fixed-v1": fixed, "adaptive-v1": adaptive}


def config(policy, intent=None):
    require(policy in POLICIES and (intent in INTENTS if policy == "manual-v1" else intent is None),
            "invalid P20 policy or manual intent")
    return dict(version=VERSION, policy=policy, intent=intent)


def script(decision):
    require(decision == config(decision["policy"], decision["intent"]), "decision version drift")
    return [dict(actions=[dict(decision, round=i, step_name=name) for name in
                          (FIXED[i-1] if decision["policy"] == "fixed-v1" else [None]*6)],
                 reflect_enhanced=dict(decision, round=i)) for i in (1, 2)]


def complete(decision, index, reply, operation, view):
    require(index in (1, 2) and reply == script(decision)[index-1], "decision script integrity")
    if operation == "reflect_enhanced":
        outcome = view["outcome"]["promotion_status"]
        gates = [x["evidence_id"] for x in view["verification"] if x["availability_status"] == "AVAILABLE"]
        return dict(OBSERVED_FACT=["EV:champion", *gates],
                    INTERPRETATION=f"The submitted contrast was {outcome.lower()} under the paired gates.",
                    HYPOTHESIS="A change in negative exposure need not improve ranking.",
                    INCONCLUSIVE="Review the local trial before considering any repeat.")
    require(operation == "research_action_enhanced" and 1 <= view["step"] <= len(reply["actions"]),
            "unexpected decision operation")
    request = reply["actions"][view["step"]-1]
    action = POLICIES[decision["policy"]](view, dict(request))
    if action["name"] not in view["tools"]:
        return _action("abstain", "Required observation unavailable within the remaining budget")
    return action
