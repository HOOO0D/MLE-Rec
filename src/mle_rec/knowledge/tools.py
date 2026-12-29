"""Local evidence queries and bounded result projection. No archive writes."""
from copy import deepcopy

from .. import context, retrieval
from ..diagnostics import P7_VERSION
from ..memory import size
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
        from .history import recall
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
            from .history import history_detail
            return dict(item, detail=history_detail(m, r, item))
        return item
    return dict(reference=item["id"], parent_delta=item["validation_delta"], decision=item["decision"])


def project(view, name, step_id, data, context_bytes):
    """Build the next view without altering the receipt, input or database."""
    cap = view["remaining_budget"]["result_bytes"]
    data = deepcopy(data)
    had_data = bool(data)
    if isinstance(data,list):
        while data and size(data)>cap:
            data.pop()
    clipped = size(data)>cap or (had_data and not data)
    status = "CLIPPED" if clipped else "OK" if data else "EMPTY"
    new = deepcopy(view)
    if name=="search":
        new["untrusted_hits"] = [] if clipped else data
    elif name=="read":
        if not clipped and data["status"]=="AVAILABLE":
            new["external_evidence"] = [data]
        elif not clipped:
            status = "UNAVAILABLE"
        new["read_status"] = status
    elif name in ("memory","skills"):
        channel = new["active_skills"] if name=="skills" else new["retrieved_memory"].setdefault("experiments",[])
        if not clipped:
            for item in data:
                if item not in channel:
                    channel.append(item)
    key = "EV:action:"+step_id
    entry = dict(tool=name,status=status)
    if not clipped and name in ("diagnose","inspect","history","compare","recall"):
        entry["value"] = data
    new["action_evidence"][key] = entry
    new["last_observation"] = dict(evidence_id=key,name=name,status=status)
    if size(new)>context_bytes-256:
        new = deepcopy(view)
        status = "CLIPPED"
        new["last_observation"] = dict(name=name,status=status)
        if name=="search":
            new["untrusted_hits"] = []
        if name=="read":
            new["read_status"] = status
    return new, status
