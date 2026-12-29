"""P23.7 offline. Recompute authenticated exposure, decisions and costs before counting."""
import json
import sys
from collections import Counter
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
import p237 as p


def main():
    p.main(["--audit"])
    items={}
    groups={}
    calls=[]
    for cell in json.loads((p.RUN/"frozen.json").read_bytes())["cells"]:
        key=cell["id"]
        label,arm=key
        r=json.loads((p.RUN/key/"result.json").read_bytes())
        calls.extend(r["receipts"])
        terminal=r["decision"]
        params=(terminal or {}).get("parameters",{})
        fact=p.FACTS[label][r["target"]]
        f=r["finding"]
        rev=r["review"]
        match=bool(f and f["direction"]==p.facts.direction(fact["delta"]))
        verified=bool(rev and rev["status"]=="VERIFIED")
        p.check(not verified or match)
        selected=(r["acquisition"] or {}).get("round")
        p.check(arm!="C" or r["delivered"]==([] if selected is None else [selected]))
        items[key]=dict(target=r["target"],parent=fact["parent"],delta=fact["delta"],
            original_change=fact["change"],promotion=fact["promotion"],binding=fact["sha256"],
            acquisition=r["acquisition"],delivered=r["target"] in r["delivered"],
            finding=f,review=rev,match=match,verified=verified,
            complete=bool(terminal),terminal=(terminal or {}).get("name"),failure=r["failure"],
            design_cited=r["target"] in r["cited"],design_refs=r["cited"],
            proposal=params.get("change"),purpose=(terminal or {}).get("purpose"),
            observation=params.get("hypothesis",{}).get("observation"),novelty=params.get("novelty_check"),
            budget=p.lb.totals(r["receipts"]))
    for arm in "ABC":
        slots=[v for k,v in items.items() if k[1]==arm]
        p.check(len(slots)==6)
        tokens=sum(x["budget"]["known_tokens"] for x in slots)
        hits=sum(x["verified"] and x["complete"] for x in slots)
        options=[x["acquisition"]["round"] for x in slots if x["acquisition"]]
        groups[arm]=dict(slots=6,judged=sum(bool(x["finding"]) for x in slots),
            direction=sum(x["match"] for x in slots),verified=sum(x["verified"] for x in slots),
            terminal=sum(x["complete"] for x in slots),verified_terminal=hits,
            delivered=sum(x["delivered"] for x in slots),design_cited=sum(x["design_cited"] for x in slots),
            queried=sum(n is not None for n in options),skipped=options.count(None),
            calls=sum(x["budget"]["calls"] for x in slots),tokens=tokens,
            estimated_cny=round(sum(x["budget"]["estimated_cny"] for x in slots),8),
            per_10k=hits*10000/tokens if tokens else None,
            flags=dict(Counter(f for x in slots for f in (x["review"] or {}).get("flags",[]))),
            failures=dict(Counter(x["failure"]["code"] for x in slots if x["failure"])))
    totals=p.lb.totals(calls)
    p.check(len(calls)<=36 and not totals["reserved_calls"] and not totals["overrun"])
    result=dict(batch=p.digest(json.loads((p.RUN/"frozen.json").read_bytes())),records=items,groups=groups,
        B_minus_A={k:groups["B"][k]-groups["A"][k] for k in ("verified","verified_terminal","terminal")},
        budget=totals,usage={k:sum(c[k] for c in calls) for k in
        ("input_tokens","output_tokens","cache_hit_tokens","cache_miss_tokens")},
        fingerprints=sorted(set(c.get("system_fingerprint") or "" for c in calls)),
        models=sorted(set(c["reported_model"] for c in calls)))
    path=p.DOC/"results.json"
    if path.exists():
        p.check(json.loads(path.read_bytes())==result)
    else:
        p.save(path,result)
    print(json.dumps({k:v for k,v in result.items() if k!="records"}))
    print(p.sha(path))


if __name__=="__main__":
    main()
