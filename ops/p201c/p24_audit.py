"""Reproduce P24's public decision and receipt audit locally. Read-only, no provider calls."""
from pathlib import Path
import json
import os
import sys
import hashlib

root = Path(__file__).resolve().parents[2]
assert sys.flags.isolated and sys.flags.no_site and sys.dont_write_bytecode and not sys.flags.optimize
sys.path.insert(0,str(root/"ops/p201c"))
sys.path.append(str(Path(sys.executable).parent/"Lib/site-packages"))
import c2_baseline
import live_a as app
sys.addaudithook(c2_baseline.offline)
os.environ.update(CUDA_VISIBLE_DEVICES="-1",OMP_NUM_THREADS="1",GIT_OPTIONAL_LOCKS="0",
                  HF_HUB_OFFLINE="1",TRANSFORMERS_OFFLINE="1")
run=root/"runs/k24d-0392384ea6"
base=run/"C"
app.SOURCE=run/"source"
app.CANDIDATE="0392384ea6bd3832b3e3dc9485bc068b46e8823f7217a54a15635b6b3bcdabba"
app.ENTRY="232a69cb3d21551512e047e784d570a1262cc27b8bc63db512a86de49db67aa5"
assert run.resolve()==run and app.SOURCE.resolve()==app.SOURCE and base.resolve()==base
os.chdir(app.SOURCE)
app.verify_source()
sys.path[:0]=[str(app.SOURCE/"src"),str(app.SOURCE)]
from mle_rec import live_budget as lb,study_runner as runner,live_cycle as lc
from mle_rec.skills import digest
assert digest(runner.read(base/"batch.json"))=="3275488ad7396eeb89b67985e913e0f765b2e35687cbe160eb328866af4d40a9"
assert digest(runner.read(base/"sealed.json"))=="75f7f1923b2e616d804671f7040ddcb04df514a3f9ead0e5df028de98bfc4d9c"
app.pinned(base/"arms/LIVE-C_17/LIVE-C_17/harness.sqlite3","433540b8a67ae8c4e8e49fa07f87c4f13ee0df8bd9b60dbd4cf2e924fa3a20f8")

from collections import Counter
from statistics import fmean
from mle_rec import actions,egress,research_trace
s,rows=lb._read(base/"arms/LIVE-C_17/LIVE-C_17/harness.sqlite3")
arm=s["study"]["comparison"]
spec=runner.read(base/"batch.json")
bill=lb.summary(base)
assert arm["runtime"]["decision_protocol"]=="p24-evidence-v1"
assert digest(spec)==s["study"]["batch"] and s["status"]=="COMPLETED" and len(rows)==7
assert not (bill["blocked"] or bill["unknown"] or bill["reserved_calls"] or bill["overrun"])
assert not rows[0].get("llm_calls")
totals=lb.totals(bill["receipts"])
items=[]
for r in rows:
    p=r.get("parent_iteration")
    records=r.get("actions",[])
    calls=r.get("llm_calls",[])
    trace=r.get("research_trace",{})
    h=(r.get("structured_proposal") or {}).get("hypothesis") or {}
    ref=r.get("structured_reflection") or {}
    a=trace.get("prediction_audit",{})
    trials={str(t["seed"]):t["metrics"] for t in r["trials"]}
    mean={k:fmean(t[k] for t in trials.values()) for k in egress.METRICS} if len(trials)==3 else None
    info=dict(round=r["iteration"],parent=p,decision=r["promotion_status"],change=r.get("change"),search=trials,
              mean=mean,delta=a.get("mean_delta"),prediction=a.get("verdict"),reported=a.get("reported"),
              consistency=a.get("consistency"),actions=[t["name"] for t in records],calls=len(calls),
              stages=[c["stage"] for c in calls],skills=trace.get("skills"),gates={k:v.get("status") for k,v in r.get("verification",{}).items() if type(v) is dict and k.startswith("G")})
    info.update(settings=r["numeric_settings"],confirm_count=len(r["confirmation"]),
                novelty=(r.get("structured_proposal") or {}).get("novelty_check"),
                per_seed_delta=a.get("paired_delta",{}).get("NDCG@10"))
    if records:
        lc.check_stages(arm,r,rows)
        research_trace.check_calls(s,r)
        inquiry=records[-1]["context"]["inquiry"]
        checks=[dict(c) for c in r['fact_checks']]
        assert len(checks)==len(inquiry["request"]["parameters"]["rounds"])
        final=records[-1]["cited"]
        for res in checks:
            res["terminal_citation"]=res["evidence_id"] in final
        info.update(acquisition=inquiry["request"]["parameters"],question=inquiry["request"]["purpose"],
                    assessment=inquiry["assessment"]["parameters"]["findings"],conclusion=inquiry["assessment"]["purpose"],
                    audit=checks,terminal_citations=final,scientific_goal=records[-1]["purpose"],
                    mechanism=h.get("suspected_mechanism"),predicted_outcomes=h.get("predicted_outcomes"),
                    interpretation=ref.get("INTERPRETATION"),unresolved=ref.get("INCONCLUSIVE"),
                    negative_evidence=trace.get("negative_evidence"),induction=ref.get("skill_decision"),
                    distillation_skip=r.get("distillation_skip"),assessment_errors=ref.get("assessment_errors"))
    items.append(info)
checks=[check for item in items for check in item.get("audit",[])]
calls=bill["receipts"]
tokens={k:sum(c[k] for c in calls) for k in ("cache_hit_tokens","cache_miss_tokens","input_tokens","output_tokens")}
assert tokens["input_tokens"]==tokens["cache_hit_tokens"]+tokens["cache_miss_tokens"]
assert totals["known_tokens"]==tokens["input_tokens"]+tokens["output_tokens"]
summary=dict(cell=spec["cells"][0]["id"],batch=digest(spec),protocol=arm["runtime"]["decision_protocol"],
             live=spec["live"],status=s["status"],champion=s["champion"],cpu_seconds=s["seconds"],
             wall_seconds=s["ended_at"]-s["started_at"],models=Counter(c["reported_model"] for c in calls),
             bands=Counter(c["band"] for c in calls),requests=Counter(c["role"] for c in calls),
             statuses=Counter(c["status"] for c in calls),total=totals,tokens=tokens,checks=len(checks),
             full=sum(x["correct"] for x in checks),terminal_citations=sum(x["terminal_citation"] for x in checks),
             multiple_rounds=[t["round"] for t in items if len(t.get("audit",[]))>1],
             tools=Counter(k for t in items for k in t["actions"]))

result=dict(summary=summary,rounds=items)
assert summary["live"]
result["candidate"]=app.CANDIDATE
result["seal"]=digest(runner.read(base/"sealed.json"))
if __name__=="__main__":
    if sys.argv[1:]==["--verify"]:
        assert digest(runner.read(root/"docs/p24/results.json"))==digest(result)
        print("VERIFIED",digest(result))
    elif len(sys.argv)==1:
        print(json.dumps(result,ensure_ascii=True,indent=2,allow_nan=False))
    else:
        raise SystemExit("expected --verify or no arguments")
