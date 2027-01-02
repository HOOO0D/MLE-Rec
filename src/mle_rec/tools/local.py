"""Local, read-only queries within a round."""
from __future__ import annotations

from .. import context
from ..memory import retrieval
from ..diagnostics import P7_VERSION
from ..schemas import require


def diagnostic_mode(state):
    return (state.get("campaign", {}).get("actions") or {}).get("diagnostics") == P7_VERSION


def local_tool(m,r,parent,view,name,args):
    if name in ("memory","skills"):
        channel = "experiments" if name=="memory" else "skills"
        trace = {}
        r.setdefault("retrievals",[]).append(trace)
        data = retrieval.search(m.memory,m.task,m.state,args["query"],r["experiment_id"],trace,
                                channel=channel)
        return data[channel]
    if name == "recall":
        from ..memory.history import recall
        require(m.comparison["runtime"].get("memory_condition") == "M2", "unauthorized recall")
        return recall(m, r, args["round"])
    if name == "inspect":
        key = args["component"]
        if "training_contract" in view:
            return dict(component=key, fixed=view["training_contract"]["fixed"][key],
                        sha256=parent["manifest"][key])
        return dict(component=key, settings=view["backbone_structure"][key]["editable"],
                    sha256=parent["manifest"][key])
    if diagnostic_mode(m.state) and name in ("diagnose","compare"):
        from ..observations import observe
        return observe(m, r, view, name, args["id"])
    if name == "diagnose":
        return [dict(seed=x["seed"],measurement=k,value=x["value"])
                for k,x in context.measurements(dict(parent,comparisons={}),None)
                if k in ("training_diagnostics","gradient_statistics","embedding_statistics")
                and x["availability_status"]=="AVAILABLE"]
    item = next(x for x in view["retrieved_memory"]["experiments"] if x["evidence_id"]==args["id"])
    if name == "history":
        if (m.comparison or {}).get("runtime", {}).get("unit") == "LIVE-C":
            from ..memory.history import history_detail
            return dict(item, detail=history_detail(m, r, item))
        return item
    return dict(reference=item["id"], parent_delta=item["validation_delta"], decision=item["decision"])
