"""Authorize a single observation and record its bounded result."""
from __future__ import annotations

from .. import literature
from ..decision.contracts import visible
from ..diagnostics import P7_VERSION
from ..memory import retrieval
from ..schemas import require
from ..skills import digest
from .external import external_tool
from .local import diagnostic_mode
from .policy import menu
from .projection import project


def observe(m, r, parent, view, step, action, *, local_tool):
    name,args = action["name"],action["parameters"]
    require(name in menu(m.state,view,view["remaining_budget"]) and name not in ("submit","abstain"),
            "disabled tool")
    if name in ("read","search"):
        data = external_tool(m,r,view,action)
        receipt = r["literature"][name]
    else:
        request = args
        if diagnostic_mode(m.state) and name in ("diagnose","compare"):
            request = dict(args, protocol=r["protocol_hash"], experiment=r["experiment_id"],
                           parent=r["parent_commit"], input=step["input"], version=P7_VERSION)
        data = literature.run_step(m,r,name,request,lambda _:local_tool(m,r,parent,view,name,args),
                                   local=step)
        receipt = step[name]
    step.update(seconds=receipt["seconds"],requests=receipt["requests"],bytes=receipt["bytes"])
    new, status = project(view, name, step["id"], data, m.task.context_bytes)
    if name=="read" and new.get("external_evidence"):
        r["literature"]["visible"] = [data["evidence_id"]]
    if name in ("memory","skills"):
        retrieval.delivery(r,new,tool=True)
    step.update(status=status,observation=digest(new),delivered=sorted(visible(new)-visible(view)))
    r["action_view"] = new
    m.db.save(m.state,r,"action_observed",step=step["id"])
