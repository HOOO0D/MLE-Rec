"""P23.6. Matched, decision-only replays using the P23 Harness ledger."""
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
DOC = ROOT / "docs/p236"
RUN = ROOT / "runs/p236-live-20261228"
PIN = "ffc2819d301563640bedc4655efebdd98b2e5be1049a39cc20b14cc84604f425"
SRC = ROOT / "runs" / ("p236-" + PIN[:10]) / "source"
DATE = "2026-12-28"
CASES = {"X": ("M0",6,4), "Y": ("M1",5,1), "Z": ("M2",4,1),
         "U": ("M2",5,2), "V": ("M0",4,2), "W": ("M1",6,4)}
BLOCKS = [(x,focused,order if focused else "B")
          for i,(x,order) in enumerate(zip(CASES,("ABC","BCA","CAB","CBA","ACB","BAC")))
          for focused in ((False,True) if i%2==0 else (True,False))]
FACTS = {}
POSTS = 0
ARMED = False


def check(ok):
    if not ok:
        raise ValueError("P236 invariant")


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
            check(data.startswith(b"POST /chat/completions HTTP/1.1\r\n") and POSTS < 72)
            POSTS += 1
    if ARMED and event in {"subprocess.Popen","os.system","os.exec","os.spawn","os.startfile","os.posix_spawn"}:
        raise PermissionError


def init():
    check(__debug__ and sys.flags.isolated and sys.flags.no_site and sys.dont_write_bytecode)
    check(ROOT == Path(r"E:\AI\MLE-Rec") and Path(sys.executable) == Path(r"E:\AI\envs\torch-learning\python.exe"))
    for f,h in (("live_a","101e276951fb786fc560d1ba315f1c397ccadcb10659ddb3a5bd1adf5c92016c"),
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


def make_view(case,arm,lookups):
    common,episodes=case
    check(arm in ("A","B","C") and len(lookups)<=4 and len(set(lookups))==len(lookups))
    check(arm=="B" or len(lookups)==int(arm=="C"))
    ctx=copy.deepcopy(common)
    for n in lookups:
        check(type(n) is int and n in episodes)
        key="EV:action:"+digest(episodes[n])[:24]
        ctx["action_evidence"][key]=dict(tool="recall",status="OK",value=episodes[n])
    used=len(lookups) if arm=="B" else 0
    tools=dict(submit="one structured proposal",abstain="{}")
    if arm=="B" and used<min(4,len(episodes)):
        tools["recall"]="round"
    ctx.update(tools=tools,step=used+1,remaining_budget=dict(iterations=1,calls=5-used,
        tools=4-used if "recall" in tools else 0,decisions=5-used,steps=5-used,seconds=300,
        tokens=(5-used)*lb.TOKENS,cny=(5-used)*lb.PEAK/lb.SCALE,result_bytes=8192,context_bytes=65536))
    check(actions.size(ctx)<=65536)
    view=egress.outbound(actions.OP,ctx,"LIVE-C","main",True,ctx["training_contract"]["research_space"],"M2")
    check(view["tools"].keys()==tools.keys() and len(view["action_evidence"])==len(lookups))
    return ctx,view


def freeze(cases):
    plan=dict(version="p236",date=DATE,candidate=PIN,launcher=sha(Path(__file__)),protocol=sha(DOC/"protocol.md"),
              audit=sha(HERE/"p236_facts.py"),facts=digest(FACTS),limit=72,price_review=DATE,wall=3600,materials=digest(cases),cells=[])
    for x,focused,order in BLOCKS:
        target=CASES[x][2]
        for arm in order:
            ctx,v=make_view(cases[x],arm,[target] if arm=="C" else [])
            focus=target if focused else None
            plan["cells"].append(dict(id=x+("Q" if focused else "F")+arm,runtime=runtime(focus),
                context=digest(ctx),projection=digest(v),instruction=digest(deepseek.instruction(actions.OP,v,focus))))
    return plan


@contextmanager
def transport(real,view,cell,queries):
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
    if "recall" in view["tools"]:
        reply=dict(name="recall",purpose="Inspect prior evidence",parameters={"round":queries[0]},refs=[1])
    else:
        reply=dict(name="abstain",purpose="Insufficient evidence to justify a new experiment",parameters={},refs=refs)
    focus=cell["runtime"]["decision_probe_round"]
    if focus and reply["name"]=="abstain":
        reply["finding"]=dict(round=focus,parent=None,ref=None,delta=None,direction="UNKNOWN",promotion="UNKNOWN")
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
    label,_,arm=cell["id"]
    target=CASES[label][2]
    rt=cell["runtime"]
    comparison=dict(protocol="p7-v15",role="main",runtime=rt)
    study=dict(batch=digest(cell),comparison=comparison)
    spec=dict(stage="BENCHMARK",max_wall_seconds=300,max_api_calls=6,max_api_tokens_if_supported=6*lb.TOKENS,
              max_api_estimated_cost=None,accounting="CNY",provider_fingerprint=digest(rt["provider"]),
              comparison_hash=digest(study))
    task=SimpleNamespace(provider="deepseek",campaign_id="LIVE-C_17",max_iterations=1,llm_call_budget=6,
                         context_bytes=65536,gpu_budget=dict(campaign_seconds=300,experiment_seconds=300))
    state=dict(campaign=spec,campaign_hash=digest(spec),study=study,status="RUNNING",seconds=0,
               calls=0,iterations=1,active=1,started_at=time.time(),champion=None,interventions=[])
    row=dict(phase="PROPOSAL",iteration=1,repairs=0,provider_calls=0,experiment_id="P236-"+cell["id"],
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
        lookups=[target] if arm=="C" else []
        mock_queries=[target]+[n for n in case[1] if n!=target]
        while True:
            ctx,v=make_view(case,arm,lookups)
            if not row["actions"]:
                check(digest(ctx)==cell["context"] and digest(v)==cell["projection"])
            check(state["calls"]==len(row["actions"]) < (5 if arm=="B" else 1))
            step=dict(id=digest([cell["id"],len(row["actions"]),digest(ctx)])[:24],status="PENDING",input=digest(ctx))
            row["actions"].append(step)
            db.save(state,row,"p236_action")
            def request():
                c=db.get(1)["llm_calls"][-1]
                check(c==agent.provider.receipt and c["settlement"]=="RESERVED" and state["calls"]==len(row["actions"]))
                with transport(real,v,cell,mock_queries[len(row["actions"])-1:]):
                    return agent.act(ctx)
            try:
                result=campaign.invoke(m,row,actions.OP,request)
            except campaign.Pause:
                if not real:
                    raise
                break
            check(cycle._wire(comparison,row["llm_calls"][-1],ctx)==v)
            name=result["name"]
            step.update(status="OK",name=name)
            if name in ("submit","abstain"):
                state.update(status="COMPLETED",active=None,ended_at=time.time())
                db.save(state,row,"p236_decision")
                break
            check(arm=="B" and name=="recall")
            n=result["parameters"]["round"]
            if n in lookups:
                step.update(status="DUPLICATE")
                state.update(status="DUPLICATE",active=None,ended_at=time.time())
                db.save(state,row,"p236_duplicate")
                break
            lookups.append(n)
            db.save(state,row,"p236_recall")
    finally:
        db.db.close()


def audit_cell(base,cell,case):
    check(json.loads((base/"batch.json").read_bytes())==cell)
    state,rows=lb._read(base/"arms/main/main/harness.sqlite3")
    bill=lb.summary(base)
    label,task,arm=cell["id"]
    check(len(rows)==1 and 1<=bill["calls"]<=(5 if arm=="B" else 1))
    check(not any(bill[k] for k in ("overrun","unknown","reserved_calls")))
    row=rows[0]
    target=CASES[label][2]
    delivered=[target] if arm=="C" else []
    queries=[]
    final=None
    cited=[]
    status=state["status"]
    check(len(row["actions"])==bill["calls"])
    for i,call in enumerate(bill["receipts"]):
        ctx,v=make_view(case,arm,delivered)
        check(row["actions"][i]["input"]==digest(ctx))
        check(cycle._wire(state["study"]["comparison"],call,ctx)==v)
        check(call["settlement"]=="ESTIMATED" and call["http_status"]==200 and call["reported_model"]=="deepseek-flash")
        if call["status"]!="OK":
            check(call["status"]=="INVALID_RESPONSE" and status=="PAUSED" and i==bill["calls"]-1)
            break
        out=row["operation_results"][call["key"]]
        actions.validate(out,v)
        raw=deepseek.indexed_reply(out,v["action_index"],v["change_index"],cell["runtime"]["research_space"])
        if "finding" in call:
            check(task=="Q" and out["name"] in ("submit","abstain"))
            raw["finding"]=deepseek.validate_finding(call["finding"])
        check(digest(raw)==call["reply_sha256"])
        if out["name"]=="recall":
            n=out["parameters"]["round"]
            queries.append(n)
            if n in delivered:
                check(i==bill["calls"]-1 and status=="DUPLICATE")
            else:
                delivered.append(n)
        else:
            check(out["name"] in ("submit","abstain") and i==bill["calls"]-1 and status=="COMPLETED")
            final=out
            cited=[int(v["action_evidence"][k]["value"]["id"][-4:]) for k in out["evidence_ids"] if k in v["action_evidence"]]
    check((final is not None)==(status=="COMPLETED"))
    check(not bill["blocked"] or status=="PAUSED")
    review=None
    if task=="Q":
        import p23_audit
        review=facts.audit(FACTS[label][target],p23_audit.BATCHES[CASES[label][0]],target,v,
                           final["evidence_ids"] if final else [],bill["receipts"][-1].get("finding") if final else None)
    return dict(id=cell["id"],status=status,target=target,queries=queries,delivered=delivered,cited=cited,review=review,
                decision=final,receipts=bill["receipts"],database=sha(base/"arms/main/main/harness.sqlite3"))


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
            check((item["target"] in item["cited"])==(cell["id"][-1]!="A"))
        save(base/"result.json",item)
        print(cell["id"],item["status"],len(item["receipts"]),flush=True)
    calls=[c for r in results for c in r["receipts"]]
    check(len({c["cache_partition"] for c in calls})==24 and len(calls)<=72 and (not real or POSTS==len(calls)))
    summary=dict(batch=digest(plan),mode="real" if real else "offline",posts=POSTS,totals=lb.totals(calls),
                 results=digest(results))
    save(root/"sealed.json",summary)
    print(json.dumps(summary))


def main(args):
    init()
    cases=materials()
    plan=freeze(cases)
    pin=digest(plan)
    print("PIN",pin,flush=True)
    mock=ROOT/"runs"/("p236-mock-"+pin[:12])
    if args==["--offline"]:
        for label,case in cases.items():
            target=CASES[label][2]
            a,b=make_view(case,"A",[])[1],make_view(case,"B",[])[1]
            check(set(b["tools"])-set(a["tools"])=={"recall"})
            for n in (0,True,case[0]["turn"],-1,"1"):
                try:
                    make_view(case,"B",[n])
                except ValueError:
                    continue
                raise AssertionError
            check(make_view(case,"B",[target])[1]["action_evidence"]==make_view(case,"C",[target])[1]["action_evidence"])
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
        timer=threading.Timer(3600,os._exit,args=(124,))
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
