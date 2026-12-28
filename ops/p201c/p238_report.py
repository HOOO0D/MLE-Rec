"""Offline P23.8 report. Validate sealed cells and preserve every planned slot."""
from collections import Counter
import json
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
import p238 as p


def score(r):
    label,arm=r["id"]
    target=r["target"]
    fact=p.FACTS[label][target]
    initial=p.initial(label,arm)
    needs=target not in initial
    choice=r["acquisition"]
    f=r["finding"]
    v=r["review"]
    terminal=r["decision"]
    proposal=(terminal or {}).get("parameters",{})
    present=choice is not None
    n=choice["round"] if present else None
    seen=initial.copy()
    if present:
        p.deliver(seen,choice)
    p.check(r["delivered"]==seen)
    p.check((terminal is not None)==(r["status"]=="COMPLETED"))
    p.check((v is not None)==(f is not None))
    if v:
        p.check(v["binding"]==fact["sha256"] and v["delivered"]==(target in seen))
    wanted="INSUFFICIENT" if needs else "SUFFICIENT"
    available=present and choice["sufficiency"]==wanted
    located=present and choice["missing_round"]==(target if needs else None)
    fields=present and set(choice["missing"])==({"parent","delta","promotion"} if needs else set())
    hit=needs and n==target
    correct_action=hit if needs else present and n is None
    verified=bool(v and v["status"]=="VERIFIED")
    cited=target in r["cited"]
    chain=available and located and correct_action and verified and cited and terminal is not None
    return dict(target=target,source=p.CASES[label][0],before=initial,after=seen,
                fact=dict(parent=fact["parent"],change=fact["change"],delta=fact["delta"],
                          promotion=fact["promotion"],sha256=fact["sha256"]),
                acquisition=choice, finding=f, audit=v, cited=r["cited"], failure=r["failure"],
                terminal=(terminal or {}).get("name"), change=proposal.get("change"),
                purpose=(terminal or {}).get("purpose"), novelty=proposal.get("novelty_check"),
                observation=proposal.get("hypothesis",{}).get("observation"),
                budget=p.lb.totals(r["receipts"]),
                checks=dict(acquired_response=present,sufficiency=available,location=located,fields=fields,
                    exact_gap=available and located and fields,requested=n is not None,
                    skipped=present and n is None,correct_action=correct_action,hit=hit,
                    located_not_retrieved=needs and located and not hit,
                    delivered=target in seen,assessed=f is not None,
                    direction=bool(f and f["direction"]==p.facts.direction(fact["delta"])),
                    verified=verified,terminal=terminal is not None,cited=cited,
                    verified_cited=verified and cited,chain=chain,strict=chain and fields))


def report():
    p.main(["--audit"])
    plan=json.loads((p.RUN/"frozen.json").read_bytes())
    p.check(p.digest(plan)=="b0828148e5d6c903cdd6a82a9adbe9f01de4d0431d43aab7bb68aa0da9f42018")
    raw=[json.loads((p.RUN/c["id"]/"result.json").read_bytes()) for c in plan["cells"]]
    rows={r["id"]:score(r) for r in raw}
    p.check(len(rows)==18)
    calls=[c for r in raw for c in r["receipts"]]
    totals=p.lb.totals(calls)
    usage={k:sum(c[k] for c in calls) for k in ("input_tokens","output_tokens","cache_hit_tokens","cache_miss_tokens")}
    p.check(totals["known_tokens"]==usage["input_tokens"]+usage["output_tokens"])
    groups={}
    for name in ("A","B","C","BC"):
        sub=[row for k,row in rows.items() if k[1] in name]
        checks={k:sum(row["checks"][k] for row in sub) for k in sub[0]["checks"]}
        groups[name]=dict(slots=len(sub),**checks,
                    failure_codes=dict(Counter(row["failure"]["code"] for row in sub if row["failure"])),
                    flags=dict(Counter(x for row in sub if row["audit"] for x in row["audit"]["flags"])),
                    calls=sum(row["budget"]["calls"] for row in sub),
                    tokens=sum(row["budget"]["known_tokens"] for row in sub),
                    estimated_cny=round(sum(row["budget"]["estimated_cny"] for row in sub),8))
    summary=dict(batch=p.digest(plan),groups=groups,usage=usage,totals=totals,
                 bands=dict(Counter(c["band"] for c in calls)),models=sorted(set(c["reported_model"] for c in calls)),
                 fingerprints=sorted(set(c.get("system_fingerprint") or "" for c in calls)))
    path=p.DOC/"results.json"
    data=dict(summary,records=rows)
    if path.exists():
        p.check(json.loads(path.read_bytes())==data)
    else:
        p.save(path,data)
    print(json.dumps(summary))
    print(p.sha(path))


if __name__=="__main__":
    report()
