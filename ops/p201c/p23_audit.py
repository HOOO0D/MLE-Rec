"""P23 offline audit. Use the verified P23 source, with no provider or credentials."""
import json
from hashlib import sha256
from pathlib import Path
from statistics import fmean
from decimal import Decimal
import p23_build

BATCHES = {"M1":"690044fba492bdf8e1b7b7b9e2499653e17f0bcdc9c0a66f972cd7c0bee34b5a","M2":"c76643eedc25e2adcdfee1709a5998006e08fe793a4350908fb6e7bfbe181ac7","M0":"77ae08889135f7ba188b5c4d9c52f238dfedfd2b774fd8ece178b0d9917983b8"}
PIN = "2f9a352818e73a9ed73d761eecdda4dc27f5b71a79dcedb6ab1af0ac0be74d8b"
LAUNCH = {"M1":"d122a86b3902ced4f9de0f054c343b681e5196f51978ea518aca2cc134632c3e","M2":"902d4a38f152f066ca61c1c1632152fa3e7e2142335ec4a95a1d2c5502ab05e2","M0":"7f2c1d8c8d96b1aad16693f2ffcd5329ca1ad13dd78389dcc8a3bdcdbbd24213"}
OUT = p23_build.ROOT / "docs/p23"


def sha(path):
    return sha256(path.read_bytes()).hexdigest()


def pick(r, keys):
    return {k:r.get(k) for k in keys.split()}


def case(arm, folder, rows, r):
    from mle_rec import live_cycle as cycle, study_runner as runner
    from mle_rec.skills import digest
    steps = r.get("actions", [])
    last = steps[-1] if steps else {}
    slot = r["iteration"]
    if last.get("status") not in ("SUBMITTED","ABSTAINED"):
        return {}, {}
    ctx = runner.read(folder/r["experiment_id"]/"research_context_actions.json")
    cycle.check_history(ctx,r,rows,arm["runtime"]["memory_condition"])
    call = next(c for c in r["llm_calls"] if c["id"]==last["bill"]["id"])
    v = cycle._wire(arm,call,ctx)
    assert not v["active_skills"] and not v["recent_experiments"]
    # Verify the observed opportunity at the first decision, before any tool call.
    if len(steps) == 1:
        expected = {"submit","abstain","diagnose","compare"}
        condition = arm["runtime"]["memory_condition"]
        if slot > 1 and condition in ("M1","M2"):
            expected.add("memory")
        if slot > 1 and condition == "M2":
            expected.add("recall")
        assert set(v["tools"]) == expected and v["remaining_budget"]["tools"] == 4
        assert sorted(v["history_directory"]) == sorted(old["experiment_id"] for old in rows[1:slot])
        assert digest(ctx) == last["input"]
    past = v.get("previous")
    if slot > 1:
        assert past == cycle.previous(rows[slot-1])
    else:
        assert not past
    history = {}
    citations = set(last["cited"])
    sources = {}
    if past:
        eid = past["id"]
        history[eid] = pick(past,"change prediction paired_delta decision")
        sources["EV:previous"] = eid
    items = v["retrieved_memory"].get("experiments",[])
    for item in items:
        eid = item["id"]
        sources[item["evidence_id"]] = eid
        history.setdefault(eid,{}).update(pick(item,"hypothesis modification validation_delta decision"))
    exact = []
    details = {}
    for k, entry in v["action_evidence"].items():
        if entry["status"]!="OK" or not entry.get("value"):
            continue
        obs = entry["value"]
        if entry["tool"] in ("history","recall"):
            eid = obs["id"]
            sources[k]=eid
            if entry["tool"]=="recall":
                exact.append(eid)
            history.setdefault(eid,{}).update(pick(obs,"decision detail"))
        else:
            details[len(details)+1] = obs
            if obs["experiment"] in v["history_directory"]:
                sources[k]=obs["experiment"]
    for eid in history:
        assert eid in v["history_directory"]
        old = rows[int(eid[-4:])]
        assert old["experiment_id"]==eid and old["promotion_status"]==history[eid]["decision"]
        if "validation_delta" in history[eid]:
            assert old.get("delta")==history[eid]["validation_delta"]
    cited = sorted({sources[x] for x in citations if x in sources})
    brief = dict(available=v["history_directory"],previous=past and past["id"],
                 previous_cited="EV:previous" in citations,related=[it["id"] for it in items],
                 exact=exact,cited=cited,delivered=sorted(history),
                 input_hash=call["body_sha256"],submitted=last["status"]=="SUBMITTED",
                 remaining_tools=v["remaining_budget"]["tools"],
                 cited_optional=sorted({sources[x] for x in citations if x in sources and x!="EV:previous"}))
    if arm["runtime"]["memory_condition"]=="M0":
        assert not items and not exact and not any(s.get("name") in ("history","recall","memory") for s in steps)
    prop = dict(r.get("structured_proposal") or {})
    if prop.get("hypothesis"):
        prop["hypothesis"]={k:v for k,v in prop["hypothesis"].items() if k!="evidence_ids"}
    card = dict(parent=v["champion_summary"], settings=pick(v["training_contract"],"parent settings"),
                evidence=history,cited=cited,measurements=details,decision=prop,purpose=last["purpose"])
    return brief,card


def analyze():
    assert __debug__ and p23_build.build()==PIN
    from mle_rec import live_budget as lb, study_runner as runner, research_trace
    from mle_rec.skills import digest
    assert sha(OUT/"protocol.md")=="ea11ea369c1b58ae795adeb47499b15601455ccc2e364010231d002e575e7a97"
    result, cards, partitions = {}, {}, set()
    for mode,bid in BATCHES.items():
        base=p23_build.ROOT/"runs"/(mode.lower()+"-"+PIN[:10])
        root=base/"C"
        folder=root/"arms/LIVE-C_17/LIVE-C_17"
        spec=runner.read(root/"batch.json")
        assert sha(base/"launch.py")==LAUNCH[mode] and digest(spec)==bid
        assert sha(base/"source/docs/p201/candidate-a.json")==PIN
        st,rows=lb._read(folder/"harness.sqlite3")
        arm=st["study"]["comparison"]
        assert arm["runtime"]==spec["runtime"] and arm["runtime"]["memory_condition"]==mode
        assert not st["skill_snapshot"] and not st["used_studies"] and not arm["evolve"]
        bill=lb.summary(root)
        calls=bill["receipts"]
        partition=lb.cache_partition(bid,"main")
        assert partition not in partitions and all(c["cache_partition"]==partition for c in calls)
        partitions.add(partition)
        assert st["status"] in ("PAUSED","FAILED","COMPLETED")
        assert not bill["reserved_calls"] and not bill["unknown"] and not bill["overrun"]
        assert all(c["settlement"]=="ESTIMATED" for c in calls)
        assert sum(Decimal(str(c["estimated_cny"])) for c in calls)==Decimal(str(bill["estimated_cny"]))
        if st["status"]=="COMPLETED":
            assert len(rows)==7 and not bill["blocked"] and (root/"sealed.json").is_file()
            assert runner.read(base/"report/development.json")["batch"]==bid
            research_trace.report(folder.parent,spec["cells"][0],rows)
        result[mode]=record=dict(status=st["status"],batch=bid,launcher=LAUNCH[mode],champion=st["champion"],
            database=sha(folder/"harness.sqlite3"),report=sha(base/"report/development.json") if (root/"sealed.json").exists() else None,
            receipts=digest(calls),model=sorted({c.get("reported_model") or "" for c in calls}),
            fingerprints=sorted({c.get("system_fingerprint") or "" for c in calls}),
            budget=pick(bill,"calls known_tokens reserved_calls unknown estimated_cny actual_cny blocked"),
            cpu_seconds=st["seconds"],wall_seconds=bill["roles"]["main"]["wall_seconds"],
            usage={k:sum(c.get(k) or 0 for c in calls) for k in
                    ("input_tokens","cache_hit_tokens","cache_miss_tokens","output_tokens")},rounds=[])
        token=0
        for r in rows:
            i=r["iteration"]
            token+=sum(c.get("priced_tokens") or 0 for c in r.get("llm_calls",[]))
            brief,card=case(arm,folder,rows,r)
            key=digest([bid,i,"decision"])[:10]
            if card and i>=2:
                assert key not in cards
                cards[key]=card
            tr=r.get("research_trace") or {}
            measured=[t["seed"] for t in r["trials"]]==[42,43,44]
            rec=dict(pick(r,"iteration phase promotion_status primary_metric delta seed_wins failure_type change parent_iteration"),
                id=key, tokens_to_date=token, exposure=brief,
                tools=[pick(a,"name status") for a in r.get("actions",[])],
                gates={g:v["status"] for g,v in r["verification"].items()},
                measured=measured,search=[t["metrics"]["NDCG@10"] for t in r["trials"]],
                confirm=[t["metrics"]["NDCG@10"] for t in r["confirmation"]],
                failure_codes=[c["failure_code"] for c in r.get("llm_calls",[]) if c.get("failure_code")],
                audit=pick(tr.get("prediction_audit",{}),"verdict reported consistency mean_delta"),
                layer=("baseline" if not i else "unmeasured" if not measured else
                       "measured_rejection" if r["promotion_status"]=="REJECTED" else "measured"))
            record["rounds"].append(rec)
        assert token==bill["known_tokens"]
        record["knowledge"]=dict(validated=[],exposed=[],induction=False)
        record["gain"]=rows[st["champion"]]["primary_metric"]-rows[0]["primary_metric"]
    assert len({tuple(v["rounds"][0]["search"]) for v in result.values()})==1
    assert len({tuple(v["rounds"][0]["confirm"]) for v in result.values()})==1
    return result,dict(sorted(cards.items()))


def score(result,cards,grades):
    assert set(grades)==set(cards)
    for mode,x in result.items():
        slots=x["rounds"][2:]
        for r in slots:
            g=grades.get(r["id"])
            if g:
                assert g["E"] in (0,1,2) and g["D"] in (None,0,1,2) and g["reason"]
                if g["E"]==2 and r["exposure"]["submitted"]:
                    assert g["D"]==2
                r["grade"]=g
        events=[r for r in slots if r.get("grade",{}).get("E")==2]
        n=len(events)
        missing=5-sum("grade" in r for r in slots)
        tokens=x["budget"]["known_tokens"]
        x["performance"]=dict(E2=n,rate=n/5,missing=missing,upper=(n+missing)/5,
            first=events[0]["iteration"] if n else None,
            first_tokens=events[0]["tokens_to_date"] if n else None,
            per_10k=n*10000/tokens if tokens else None,
            per_1000s=n*1000/x["cpu_seconds"] if x["cpu_seconds"] else None,
            proposals=sum(r["exposure"].get("submitted",False) for r in x["rounds"][1:]),
            measured=sum(r["measured"] for r in x["rounds"][1:]))
    return dict(pin=PIN,order=list(BATCHES),arms=result,
        percentage_points={a+"-"+b:20*(result[a]["performance"]["E2"]-result[b]["performance"]["E2"])
                           for a,b in [("M1","M0"),("M2","M1")]})


def save(name,obj):
    path=OUT/name
    raw=(json.dumps(obj,ensure_ascii=False,sort_keys=True,indent=2,allow_nan=False)+"\n").encode()
    if path.exists():
        assert path.read_bytes()==raw
    else:
        with path.open("xb") as h:
            h.write(raw)
    print(name,sha(path))


if __name__=="__main__":
    result,cards=analyze()
    save("cards.json",cards)
    if (OUT/"grades.json").is_file():
        assert sha(OUT/"grades.json")=="3fe85abf01bb65532c2d718db6a4c21dafe0f3591e7c3e120db88a08291b0deb"
        grades=json.loads((OUT/"grades.json").read_bytes())
        save("results.json",score(result,cards,grades))
