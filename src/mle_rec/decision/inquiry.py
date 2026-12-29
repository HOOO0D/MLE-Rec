"""One inquiry transition. Evidence access and grading are supplied by the caller."""
from copy import deepcopy

from ..memory import size
from ..schemas import require


def advance(view, action, context_bytes, *, fetch, grade):
    """Return a new view and separate evaluator labels, never feed grades to the agent."""
    checks = None
    new = deepcopy(view)
    state = new["inquiry"]
    args = action["parameters"]
    if action["name"] == "acquire":
        state["request"] = action
        for n in args["rounds"]:
            key, data = fetch(view["history_directory"][n - 1])
            require(size(data) <= view["remaining_budget"]["result_bytes"], "packet budget")
            new["action_evidence"][key] = dict(tool="episode", status="OK", value=data)
        require(size(new["action_evidence"]) <= view["remaining_budget"]["result_bytes"], "inquiry budget")
    else:
        state["assessment"] = action
        checks = grade(view, args, action["evidence_ids"])
    require(size(new) <= context_bytes - 256, "inquiry context budget")
    return new, checks
