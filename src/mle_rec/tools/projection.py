"""Project tool output into the visible byte budget."""
from __future__ import annotations

from copy import deepcopy

from ..memory import size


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
