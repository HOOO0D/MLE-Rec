"""Approved literature tools and evidence receipts."""
from __future__ import annotations

from .. import literature, sources
from ..schemas import dump, require, write
from ..skills import digest


def external_tool(m,r,view,action):
    config = m.state["campaign"]["literature"]
    tool = sources.SourceTool(config)
    ledger = r.setdefault("literature",dict(mode=config["mode"]))
    if tool.paper:
        ledger.update(origin=tool.data["origin"], snapshot_sha256=config["snapshot"]["sha256"])
    name, args = action["name"], action["parameters"]
    if name == "search":
        request = ledger["query"] = dict(args,purpose=action["purpose"])
        def search(get):
            tool.get = get
            hits = tool.search(request)
            return dict(documents=tool.docs,hits=hits)
        result = literature.run_step(m,r,name,request,search)
        tool.docs = result["documents"]
        if config["mode"]=="live":
            # Keep a search-only capture even if the agent never reads a hit.
            snapshot = sources.capture(m.source_origin,request,tool.docs)
            path = m.root/r["experiment_id"]/"search_snapshot.json"
            path.parent.mkdir(exist_ok=True)
            write(path,dump(snapshot))
        return result["hits"]
    search = ledger["search"]
    require(search["sha256"]==digest(search["result"]), "search integrity")
    tool.docs = search["result"]["documents"]
    ledger["selection"] = args
    def read(get):
        tool.get = get
        return tool.read(args)
    item = literature.run_step(m,r,name,args,read)
    literature.publish(m,r,tool,ledger["query"],args,item)
    ledger["visible"] = []
    return item
