"""Offline-only contract regression for P23.6b. Never start a paid study."""
import json
import os
import sys
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parent))
import p236 as p
import p236b_build


def main():
    pin=p236b_build.build()  # Includes the offline network guard and verifies both snapshots.
    p.check(pin=="e1bfe80c05a84775bd86a0cc762536072408b20a1825fc42d6b0132b23666244")
    p.check(p.sha(Path(p.__file__))=="b2056f7b7e2d07c311ef0fe57c3fe3e4ed67c10a53d4bf1b72c0a8c5983c201e")
    # Isolated test process, use only the material and view functions, never live initialization.
    from mle_rec import actions, live_cycle, live_budget, egress, deepseek as ds
    from mle_rec.agent import ProviderUnavailable
    from mle_rec.skills import digest
    import p236_facts
    p.actions,p.cycle,p.lb,p.egress,p.deepseek,p.digest,p.facts=(
        actions,live_cycle,live_budget,egress,ds,digest,p236_facts)
    cases=p.materials()
    seal=json.loads((p.RUN/"sealed.json").read_bytes())
    records=[json.loads((p.RUN/c["id"]/"result.json").read_bytes()) for c in p.freeze(cases)["cells"]]
    p.check(digest(records)==seal["results"]=="0f1cd9448df9ed744ec0cd50e7ebb49635a3c2b4a6fbad230fd02ee4700f8b7c")

    def simulate(context,focus,reply,code=None):
        provider=ds.DeepSeek(dict(protocol="p7-v15",role="main",runtime=p.runtime(focus)))
        rc=provider.reserve(actions.OP)
        rc.update(settlement="RESERVED",currency="CNY",reserved_input=live_budget.INPUT,
                  reserved_output=live_budget.OUTPUT,cache_partition=live_budget.cache_partition(pin,"main"))
        provider.campaign_timeout=45
        payload=dict(id="offline",model="deepseek-flash",choices=[dict(finish_reason="stop",
                     message=dict(role="assistant",content=json.dumps(reply)))],
                     usage=dict(prompt_tokens=4000,completion_tokens=200))
        with patch.object(ds.http.client,"HTTPSConnection") as conn, ds.authorized(), \
                patch.dict(os.environ,{"DEEPSEEK_API_KEY":"offline_only_canary"}):
            res=conn.return_value.getresponse.return_value.__enter__.return_value
            res.status=200
            res.getheader.return_value="offline"
            res.read1.side_effect=[json.dumps(payload).encode(),b""]
            try:
                out=provider.complete(actions.OP,context)
            except ProviderUnavailable:
                p.check(code is not None and rc.get("failure_code")==code)
                return None
            p.check(code is None and rc["status"]=="OK" and rc["reply_sha256"]==digest(reply))
            return out

    n=0
    for item in records:
        label,kind,arm=item["id"]
        focus=item["target"] if kind=="Q" else None
        ctx,v=p.make_view(cases[label],arm,[focus] if arm=="C" else [])
        prompt=ds.instruction(actions.OP,v,focus)
        if focus:
            for marker in ("For abstention return exactly ","For submit only, use this single nested shape (replace placeholders): "):
                example,_=json.JSONDecoder().raw_decode(prompt.split(marker)[1])
                p.check(set(example)=={"name","purpose","parameters","refs","finding"})
                p.check(example["finding"]["round"]==focus)
        if item["decision"]:
            raw=ds.indexed_reply(item["decision"],v["action_index"],v["change_index"],ctx["training_contract"]["research_space"])
            if focus:
                raw["finding"]=item["receipts"][-1]["finding"]
            p.check(simulate(ctx,focus,raw)==item["decision"])
            n+=1
    ctx,v=p.make_view(cases["Z"],"B",[])
    query=dict(name="recall",parameters=dict(round=1),purpose="Examine relevant history",refs=[1])
    p.check(simulate(ctx,1,query)["name"]=="recall")
    f=dict(round=1,ref=None,parent=None,delta=None,direction="UNKNOWN",promotion="UNKNOWN")
    a=dict(name="abstain",parameters={},refs=[1],purpose="Evidence remains insufficient for this intervention")
    p.check(simulate(ctx,1,dict(a,finding=f))["name"]=="abstain")
    simulate(ctx,1,a,"FINDING_MISSING")
    simulate(ctx,1,dict(a,finding=dict(f,ref=True)),"FINDING_INVALID")
    simulate(ctx,1,dict(a,finding=f,extra=0),"ACTION_EXTRA")
    simulate(ctx,1,dict(name="abstain",parameters={},refs=[1],finding=f),"ACTION_MISSING")
    p.check(n==17 and p.POSTS==0)
    print("PASS 18 prompt pairs, 17 accepted action replays, recall, abstention and 4 malformed fixtures. No network.")


if __name__=="__main__":
    main()
