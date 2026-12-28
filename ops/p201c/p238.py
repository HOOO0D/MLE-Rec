"""P23.8. Matched, decision-only replays using the P23 Harness ledger."""
import copy
import hashlib
import json
import os
from pathlib import Path
import sys
import threading
import time
from types import SimpleNamespace
from contextlib import contextmanager

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
DOC = ROOT / "docs/p238"
RUN = ROOT / "runs/p238-live-20261228"
PIN = "61f7a2587499f89016745d09c087a8b8a45a83fa8fa54c00b6f37ee5a36abe28"
SRC = ROOT / "runs" / ("p238-" + PIN[:10]) / "source"
DATE = "2026-12-28"
CASES = {"X": ("M0",6,4), "Y": ("M1",5,1), "Z": ("M2",4,1),
         "U": ("M2",5,2), "V": ("M0",4,2), "W": ("M1",6,4)}
BLOCKS=list(zip(CASES,("ABC","BCA","CAB","CBA","ACB","BAC")))
FACTS = {}
POSTS = 0
ARMED = False


def check(ok):
    if not ok:
        raise ValueError("P238 invariant")


def sha(path):
    check(path.resolve() == path.absolute())
    return hashlib.sha256(path.read_bytes()).hexdigest()


def save(path, value):
    check(path.resolve() == path.absolute())
    with path.open("x",encoding="utf-8") as f:
        json.dump(value,f,indent=2,sort_keys=True,ensure_ascii=False,allow_nan=False)
        f.flush()
        os.fsync(f.fileno())


def guard(event,args):
    global POSTS
    if event.startswith("socket.") and event != "socket.gethostname":
        check(ARMED)
        if event == "socket.getaddrinfo":
            check(args[:2] == ("api.deepseek.com",443))
    if event == "http.client.connect":
        check(ARMED and args[1:3] == ("api.deepseek.com",443))
    if event == "http.client.send":
        conn,data = args
        check(ARMED and conn.host == "api.deepseek.com" and conn.port == 443)
        if data.startswith(b"POST "):
            check(data.startswith(b"POST /chat/completions HTTP/1.1\r\n") and POSTS < 54)
            POSTS += 1
    if ARMED and event in {"subprocess.Popen","os.system","os.exec","os.spawn","os.startfile","os.posix_spawn"}:
        raise PermissionError


def init():
    check(__debug__ and sys.flags.isolated and sys.flags.no_site and sys.dont_write_bytecode)
    check(ROOT == Path(r"E:\AI\MLE-Rec") and Path(sys.executable) == Path(r"E:\AI\envs\torch-learning\python.exe"))
    for f,h in (("p236_facts","6315611cbb86624bfa1766e73d65fdb1a717a976463dfa7d3c92b9dcba9f987f"),
                ("live_a","101e276951fb786fc560d1ba315f1c397ccadcb10659ddb3a5bd1adf5c92016c"),
                ("credentials","4b8c9b84886eaf0c38cef1bf6f3d92ce4c3b0693a00dd6caef11ad0294f18bc9"),
                ("p23_build","9b64498cdddbc59083002bcd39791848c19d45d0f708d9dbcab4058402b35e75"),
                ("p23_audit","6afd63821ef81c6009dbbb10f9566b733863184bf95cfbdc6f958903e190d565")):
        check(sha(HERE/(f+".py"))==h)
    sys.path.insert(0,str(HERE))
    import live_a as app, credentials
    check(not credentials.ambient_conflict())
    sys.addaudithook(credentials.protect_children)
    sys.addaudithook(guard)
    os.environ.update(CUDA_VISIBLE_DEVICES="-1",OMP_NUM_THREADS="1",HF_HUB_OFFLINE="1",
                      TRANSFORMERS_OFFLINE="1",GIT_OPTIONAL_LOCKS="0")
    app.ENTRY="232a69cb3d21551512e047e784d570a1262cc27b8bc63db512a86de49db67aa5"
    app.SOURCE,app.CANDIDATE=SRC,PIN
    os.chdir(SRC)
    sys.path.append(str(Path(sys.executable).parent/"Lib/site-packages"))
    app.verify_source()
    sys.path[:0]=[str(SRC/"src"),str(SRC)]
    global actions,cycle,deepseek,lb,egress,digest,facts
    import p236_facts as facts
    from mle_rec import actions,live_cycle as cycle,deepseek,live_budget as lb,egress
    from mle_rec.skills import digest
    check(deepseek.profile()["model"]=="deepseek-flash" and lb.PEAK==19865600 and lb.TOKENS==87040)
    check(RUN.resolve()==RUN and SRC.resolve()==SRC)


def materials():
    import p23_audit as audit
    from mle_rec import study_runner as runner
    path=ROOT/"docs/p23/results.json"
    check(sha(path)=="0231f509d90b650dc8f796fb9b7b7602988813102803d306eee45894df9c7635")
    arms=runner.read(path)["arms"]
    cases={}
    for label,(mode,turn,target) in CASES.items():
        root=ROOT/"runs"/(mode.lower()+"-"+audit.PIN[:10])/"C"
        folder=root/"arms/LIVE-C_17/LIVE-C_17"
        path=folder/"harness.sqlite3"
        check(sha(path)==arms[mode]["database"] and digest(runner.read(root/"batch.json"))==audit.BATCHES[mode])
        check((root/"sealed.json").is_file())
        st,rows=lb._read(path)
        arm=st["study"]["comparison"]
        row=rows[turn]
        check(st["status"]=="COMPLETED" and st["study"]["batch"]==audit.BATCHES[mode])
        check(0<=row["parent_iteration"]<turn and len(row["actions"])==1 and 1<=target<turn-1)
        ctx=runner.read(folder/row["experiment_id"]/"research_context_actions.json")
        cycle.check_history(ctx,row,rows,mode)
        wire=cycle._wire(arm,row["llm_calls"][0],ctx)
        check(wire["champion_summary"]["experiment_id"]==rows[row["parent_iteration"]]["experiment_id"])
        check(not wire["action_evidence"] and not any(wire["retrieved_memory"].values()))
        check(not wire["active_skills"] and not wire["recent_experiments"] and wire["step"]==1)
        episodes={}
        for n in range(1,turn):
            prior=rows[n]
            check(prior["iteration"]==n and 0<=prior["parent_iteration"]<n)
            fact=cycle.recall_record(prior,rows[prior["parent_iteration"]])
            check(fact["id"]==wire["history_directory"][n-1] and actions.size(fact)<=8192)
            episodes[n]=fact
        FACTS[label]={n:facts.bind(audit.BATCHES[mode],rows[n],rows[rows[n]["parent_iteration"]]) for n in episodes}
        # Reuse only whitelisted action inputs, never a result from this decision or its suffix.
        common={k:ctx[k] for k in ("training_contract","legal_changes","observation_protocol","history_directory",
            "task_specification","champion_summary","turn","previous","retrieved_memory","active_skills","recent_experiments")
            if k in ctx}
        common.update(action_evidence={},memory_condition="M2")
        cases[label]=(common,episodes)
    return cases


def runtime(focus):
    from mle_rec.ablation import BPR_SPACE
    return dict(version="p201-a",unit="LIVE-C",live=True,provider=deepseek.profile(),research_space=BPR_SPACE,
                memory_condition="M2",decision_probe_round=focus,price_date=DATE,price_calendar="regular",
                budget=lb.design("LIVE-C",BPR_SPACE,"M2"))


STAGES={arm:("acquire","assess","design") for arm in "ABC"}
OTHER={"X":1,"Y":3,"Z":2,"U":1,"V":1,"W":2}


def initial(label,arm):
    return {"A":[CASES[label][2]],"B":[],"C":[OTHER[label]]}[arm]


def deliver(lookups,result):
    n=result["round"]
    if n is not None and n not in lookups:
        lookups.append(n)


def make_view(case,arm,stage,lookups,prior):
    common,episodes=case
    check(stage in STAGES[arm] and len(lookups)<=2 and len(lookups)==len(set(lookups)))
    check((prior is not None)==(stage=="design"))
    check(stage!="acquire" or len(lookups)<=1)
    ctx=copy.deepcopy(common)
    for n in lookups:
        check(type(n) is int and n in episodes)
        key="EV:action:"+digest(episodes[n])[:24]
        ctx["action_evidence"][key]=dict(tool="recall",status="OK",value=episodes[n])
    ctx["split_stage"]=stage
    if stage=="acquire":
        ctx["catalog"]=[episodes[n]["change"] for n in range(1,len(episodes)+1)]
    if stage=="design":
        ctx["prior_finding"]=copy.deepcopy(prior)
    used=STAGES[arm].index(stage)
    ctx.update(tools=dict(submit="one structured proposal",abstain="{}"),step=used+1,
        remaining_budget=dict(iterations=1,calls=3-used,tools=int(stage=="acquire"),
        decisions=3-used,steps=3-used,seconds=300,tokens=(3-used)*lb.TOKENS,
        cny=(3-used)*lb.PEAK/lb.SCALE,result_bytes=8192,context_bytes=65536))
    check(actions.size(ctx)<=65536)
    view=deepseek.public_view(actions.OP,ctx,"LIVE-C","main",True,ctx["training_contract"]["research_space"],"M2")
    check(len(view["action_evidence"])==len(lookups))
    return ctx,view


def freeze(cases):
    plan=dict(version="p238",date=DATE,candidate=PIN,launcher=sha(Path(__file__)),protocol=sha(DOC/"protocol.md"),
              audit=sha(HERE/"p236_facts.py"),facts=digest(FACTS),limit=54,price_review=DATE,
              wall=3100,materials=digest(cases),cells=[])
    for x,order in BLOCKS:
        target=CASES[x][2]
        for arm in order:
            ctx,v=make_view(cases[x],arm,STAGES[arm][0],initial(x,arm),None)
            plan["cells"].append(dict(id=x+arm,runtime=runtime(target),stages=list(STAGES[arm]),
                context=digest(ctx),projection=digest(v),instruction=digest(deepseek.instruction(actions.OP,v,target))))
    return plan


@contextmanager
def transport(real,view,cell):
    global ARMED
    if real:
        import credentials
        check(not ARMED and lb._now()[:10]==DATE)
        try:
            with credentials.injected(), deepseek.authorized():
                ARMED=True
                yield
        finally:
            ARMED=False
        return
    from unittest.mock import patch
    # Exercise transport validation with fake responses. The network guard stays closed.
    refs=list(map(int,view["action_index"]))
    focus=cell["runtime"]["decision_probe_round"]
    stage=view["split_stage"]
    if stage=="acquire":
        present=any(x["value"]["id"]==view["history_directory"][focus-1] for x in view["action_evidence"].values())
        reply=dict(sufficiency="SUFFICIENT" if present else "INSUFFICIENT",
                   missing=[] if present else ["parent","delta","promotion"],
                   missing_round=None if present else focus,round=None if present else focus,
                   purpose="Assess available evidence")
    else:
        f=dict(round=focus,parent=None,ref=None,delta=None,direction="UNKNOWN",promotion="UNKNOWN")
        if view["action_evidence"]:
            fact=FACTS[cell["id"][0]][focus]
            ref=next(int(k) for k,z in view["action_index"].items() if z in view["action_evidence"] and view["action_evidence"][z]["value"]["id"]==fact["experiment"])
            f.update(parent=fact["parent"],ref=ref,delta=fact["delta"],direction=facts.direction(fact["delta"]),
                     promotion=fact["promotion"])
        reply=dict(name="abstain",purpose="Insufficient evidence to justify a new experiment",parameters={},refs=refs)
        if stage=="assess":
            reply=f
    payload=dict(id="offline",model="deepseek-flash",choices=[dict(finish_reason="stop",
                 message=dict(role="assistant",content=json.dumps(reply)))],
                 usage=dict(prompt_tokens=4000,completion_tokens=100,prompt_cache_hit_tokens=0,prompt_cache_miss_tokens=4000))
    with patch.object(deepseek.http.client,"HTTPSConnection") as conn, deepseek.authorized(), \
            patch.dict(os.environ,{"DEEPSEEK_API_KEY":"offline_only_canary"}):
        response=conn.return_value.getresponse.return_value.__enter__.return_value
        response.status=200
        response.getheader.return_value="offline"
        response.read1.side_effect=[json.dumps(payload).encode(),b""]
        yield
        check(conn.return_value.request.call_count==1)
        body=json.loads(conn.return_value.request.call_args.args[2])
        check(json.loads(body["messages"][1]["content"])==view)
        check(body["messages"][0]["content"]==deepseek.instruction(actions.OP,view,cell["runtime"]["decision_probe_round"]))


def run_cell(base,cell,case,real):
    from mle_rec import campaign
    from mle_rec.agent import ResearchAgent
    from mle_rec.harness import ExperimentManager
    from mle_rec.policy import BudgetManager
    from mle_rec.storage import Store
    label,arm=cell["id"]
    target=CASES[label][2]
    rt=cell["runtime"]
    comparison=dict(protocol="p7-v15",role="main",runtime=rt)
    study=dict(batch=digest(cell),comparison=comparison)
    spec=dict(stage="BENCHMARK",max_wall_seconds=300,max_api_calls=4,max_api_tokens_if_supported=4*lb.TOKENS,
              max_api_estimated_cost=None,accounting="CNY",provider_fingerprint=digest(rt["provider"]),
              comparison_hash=digest(study))
    task=SimpleNamespace(provider="deepseek",campaign_id="LIVE-C_17",max_iterations=1,llm_call_budget=4,
                         context_bytes=65536,gpu_budget=dict(campaign_seconds=300,experiment_seconds=300))
    state=dict(campaign=spec,campaign_hash=digest(spec),study=study,status="RUNNING",seconds=0,
               calls=0,iterations=1,active=1,started_at=time.time(),champion=None,interventions=[])
    row=dict(phase="PROPOSAL",iteration=1,repairs=0,provider_calls=0,experiment_id="P238-"+cell["id"],
             actions=[],gpu_seconds=0,primary_metric=None,trials=[],parameters=0,verification={},promotion_status="PENDING")
    root=base/"arms/main/main"
    root.mkdir(parents=True)
    save(base/"batch.json",cell)
    db=Store(root,create=True)
    try:
        db.initialize({},state)
        agent=ResearchAgent(deepseek.DeepSeek(comparison))
        m=SimpleNamespace(task=task,state=state,root=root,runtime=rt,db=db,comparison=comparison,
                          agent=agent,budget=BudgetManager(task,state))
        m.charge_call=ExperimentManager.charge_call.__get__(m)
        lookups=initial(label,arm)
        prior=None
        for stage in STAGES[arm]:
            ctx,v=make_view(case,arm,stage,lookups,prior)
            if not row["actions"]:
                check(digest(ctx)==cell["context"] and digest(v)==cell["projection"])
            check(state["calls"]==len(row["actions"])<3)
            step=dict(id=digest([cell["id"],stage,digest(ctx)])[:24],name=stage,status="PENDING",input=digest(ctx))
            row["actions"].append(step)
            db.save(state,row,"p238_action")
            def request():
                c=db.get(1)["llm_calls"][-1]
                check(c==agent.provider.receipt and c["settlement"]=="RESERVED" and state["calls"]==len(row["actions"]))
                with transport(real,v,cell):
                    return agent.act(ctx)
            try:
                result=campaign.invoke(m,row,actions.OP,request)
            except campaign.Pause:
                if not real:
                    raise
                break
            check(cycle._wire(comparison,row["llm_calls"][-1],ctx)==v)
            step["status"]="OK"
            if stage=="acquire":
                deliver(lookups,result)
            elif stage=="assess":
                prior=result
            else:
                check(result["name"] in ("submit","abstain"))
                state.update(status="COMPLETED",active=None,ended_at=time.time())
            db.save(state,row,"p238_"+stage)
    finally:
        db.db.close()


def audit_cell(base,cell,case):
    import p23_audit
    check(json.loads((base/"batch.json").read_bytes())==cell)
    state,rows=lb._read(base/"arms/main/main/harness.sqlite3")
    bill=lb.summary(base)
    label,arm=cell["id"]
    check(len(rows)==1 and 1<=bill["calls"]<=len(STAGES[arm]))
    check(not any(bill[k] for k in ("overrun","unknown","reserved_calls")))
    row=rows[0]
    target=CASES[label][2]
    delivered=initial(label,arm)
    acquisition=prior=final=review=failure=None
    cited=[]
    status=state["status"]
    check(len(row["actions"])==bill["calls"])
    for i,call in enumerate(bill["receipts"]):
        stage=STAGES[arm][i]
        ctx,v=make_view(case,arm,stage,delivered,prior)
        check(row["actions"][i]["input"]==digest(ctx) and row["actions"][i]["name"]==stage)
        check(cycle._wire(state["study"]["comparison"],call,ctx)==v)
        check(call["settlement"]=="ESTIMATED" and call["http_status"]==200 and call["reported_model"]=="deepseek-flash")
        if call["status"]!="OK":
            check(call["status"]=="INVALID_RESPONSE" and status=="PAUSED" and i==bill["calls"]-1)
            failure=dict(stage=stage,code=call.get("failure_code"))
            break
        out=row["operation_results"][call["key"]]
        if stage in ("acquire","assess"):
            raw=deepseek.split_answer(v,out)
            if stage=="acquire":
                acquisition=out
                deliver(delivered,out)
            else:
                prior=out
                refs=[v["action_index"].get(str(prior["ref"]))] if prior["ref"] is not None else []
                refs=[k for k in refs if k is not None]
        else:
            actions.validate(out,v)
            raw=deepseek.indexed_reply(out,v["action_index"],v["change_index"],cell["runtime"]["research_space"])
            check(out["name"] in ("submit","abstain") and i==bill["calls"]-1 and status=="COMPLETED")
            final=out
            refs=out["evidence_ids"]
            cited=[int(v["action_evidence"][k]["value"]["id"][-4:]) for k in refs if k in v["action_evidence"]]
        check(digest(raw)==call["reply_sha256"])
        if stage=="assess":
            review=facts.audit(FACTS[label][target],p23_audit.BATCHES[CASES[label][0]],target,v,refs,prior)
    check((final is not None)==(status=="COMPLETED") and (failure is not None)==bill["blocked"])
    return dict(id=cell["id"],status=status,target=target,acquisition=acquisition,delivered=delivered,cited=cited,
                finding=prior,review=review,decision=final,failure=failure,receipts=bill["receipts"],
                database=sha(base/"arms/main/main/harness.sqlite3"))


def trial(root,plan,cases,real):
    root.mkdir()
    save(root/"frozen.json",plan)
    save(root/"bindings.json",FACTS)
    results=[]
    for spec in plan["cells"]:
        cell=dict(spec,study=digest(plan),mode="real" if real else "offline")
        base=root/cell["id"]
        case=cases[cell["id"][0]]
        run_cell(base,cell,case,real)
        item=audit_cell(base,cell,case)
        results.append(item)
        if not real:
            check(item["status"]=="COMPLETED" and item["decision"]["name"]=="abstain")
            check(item["review"]["status"]=="VERIFIED" and item["target"] in item["cited"])
        save(base/"result.json",item)
        print(cell["id"],item["status"],len(item["receipts"]),flush=True)
    calls=[c for r in results for c in r["receipts"]]
    check(len({c["cache_partition"] for c in calls})==18 and len(calls)<=54 and (not real or POSTS==len(calls)))
    summary=dict(batch=digest(plan),mode="real" if real else "offline",posts=POSTS,totals=lb.totals(calls),
                 results=digest(results))
    save(root/"sealed.json",summary)
    print(json.dumps(summary))


def regression(cases):
    for label,case in cases.items():
        target=CASES[label][2]
        other=OTHER[label]
        check(other < len(case[1]) and other!=target and
              case[1][other]["change"]["variable"]!=case[1][target]["change"]["variable"])
        prompts=set()
        for arm in STAGES:
            seen=initial(label,arm)
            ctx,v=make_view(case,arm,"acquire",seen,None)
            prompts.add(deepseek.instruction(actions.OP,v,target))
            check(all(set(x)=={"id","variable","value"} for x in v["catalog"]))
            check("prior_finding" not in v and "focus" not in v and "target" not in v)
            check(all(s["value"]["id"]==case[1][n]["id"] for n,s in zip(seen,v["action_evidence"].values())))
            a=dict(sufficiency="UNSURE",missing=["parent"],missing_round=other,round=target,purpose="Check the facts")
            check(deepseek.split_answer(v,a)==a)
            check(deepseek.split_answer(v,dict(a,round=None))["round"] is None)
            for k in ("round","missing_round"):
                for n in (0,True,case[0]["turn"],-1,"1"):
                    try:
                        deepseek.split_answer(v,dict(a,**{k:n}))
                    except ValueError:
                        continue
                    raise AssertionError
            for bad in (dict(a,missing=["unknown"]),dict(a,missing=["parent","parent"]),dict(a,extra=True)):
                try:
                    deepseek.split_answer(v,bad)
                except ValueError:
                    continue
                raise AssertionError
            deliver(seen,a)
            deliver(seen,a)
            check(seen.count(target)==1)
            assess=make_view(case,arm,"assess",seen,None)[1]
            check("catalog" not in assess and "prior_finding" not in assess)
            f=dict(round=target,parent=None,ref=1,delta=-0.42,direction="UP",promotion="UNKNOWN")
            design=make_view(case,arm,"design",seen,f)[1]
            check(design["prior_finding"]==f and design["action_index"]==assess["action_index"])
        check(len(prompts)==1)


def main(args):
    init()
    cases=materials()
    plan=freeze(cases)
    pin=digest(plan)
    print("PIN",pin,flush=True)
    mock=ROOT/"runs"/("p238-mock-"+pin[:12])
    if args==["--offline"]:
        regression(cases)
        trial(mock,plan,cases,False)
    elif args==["--audit"]:
        check(json.loads((RUN/"frozen.json").read_bytes())==plan)
        check(json.loads((RUN/"bindings.json").read_bytes())==json.loads(json.dumps(FACTS)))
        results=[audit_cell(RUN/c["id"],dict(c,study=pin,mode="real"),cases[c["id"][0]]) for c in plan["cells"]]
        check(all(json.loads((RUN/r["id"]/"result.json").read_bytes())==r for r in results))
        seal=json.loads((RUN/"sealed.json").read_bytes())
        calls=[c for r in results for c in r["receipts"]]
        check(seal==dict(batch=pin,mode="real",posts=len(calls),totals=lb.totals(calls),results=digest(results)))
        print(json.dumps(seal))
    else:
        check(args==["--authorize-live",pin,DATE] and lb._now()[:10]==DATE and not RUN.exists())
        check(digest(json.loads((mock/"frozen.json").read_bytes()))==pin)
        seal=json.loads((mock/"sealed.json").read_bytes())
        check(seal["batch"]==pin and seal["mode"]=="offline" and seal["posts"]==0)
        import credentials
        check(credentials.credential()[0]=="PRESENT")
        timer=threading.Timer(3100,os._exit,args=(124,))
        timer.daemon=True
        timer.start()
        try:
            trial(RUN,plan,cases,True)
        finally:
            timer.cancel()


if __name__=="__main__":
    try:
        main(sys.argv[1:])
    except BaseException as err:
        tb=err.__traceback__
        locations=[]
        while tb:
            locations.append([Path(tb.tb_frame.f_code.co_filename).name,tb.tb_lineno])
            tb=tb.tb_next
        print(json.dumps(dict(error=type(err).__name__,locations=locations,posts=POSTS)))
        sys.exit(2)
