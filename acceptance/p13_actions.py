"""CPU-only P13 acceptance. One scripted provider branches on delivered observations."""
import argparse
from copy import deepcopy
from dataclasses import replace
import os
from pathlib import Path
import socket
from unittest.mock import patch

from acceptance.p9_campaign import reply
from acceptance.p11_sources import QUERY, READ, fixture, tiny
from mle_rec import actions, sources, source_http, study_runner as study, scoring
from mle_rec.agent import OfflineReplies
from mle_rec.campaign import CampaignSpec
from mle_rec.harness import Harness
from mle_rec.memory import scope_of
from mle_rec.schemas import dump, fingerprint, require, write

ROOT = study.ROOT
ORIGINAL = OfflineReplies.complete


def fixed_corpus():
    def get(host,path,kind):
        return source_http.checked_get(fixture,host,path,kind,5,{})
    tool = sources.SourceTool(dict(mode="live",version=sources.VERSION),get)
    tool.search(QUERY)
    return sources.capture("fixture",QUERY,tool.docs,READ,tool.read(READ))


def act(name, purpose, params=None, ids=None):
    return dict(name=name,purpose=purpose,parameters=params or {},evidence_ids=ids or ["EV:champion"])


def frozen(mode, *, direct=False, learn=False):
    pair = reply(mode)
    plan = pair.pop("plan_enhanced")
    pair["actions"] = [act("submit","Check ranking against this parent",plan)]
    if not direct:
        pair["actions"].insert(0,act("memory","Look for earlier item scale evidence",{"query":"item scale"}))
    if learn:
        pair["reflect_enhanced"]["request_skill"] = True
        pair["learn_skill_enhanced"] = {"method":None}
    return pair


def branch(self, operation, view):
    if operation != actions.OP or view["step"] == 1:
        return ORIGINAL(self,operation,view)
    last = view["last_observation"]
    internal = view["retrieved_memory"].get("experiments",[])
    external = view.get("external_evidence",[])
    if internal or external:
        result = deepcopy(self.state["replies"][self.state["active"]-1]["actions"][-1])
        item = (internal or external)[0]
        result["evidence_ids"].append(item["evidence_id"])
        hypothesis = result["parameters"]["hypothesis"]
        hypothesis["evidence_ids"] = result["evidence_ids"]
        if external:
            hypothesis["external_claim"] = item["text"][:200]
        return result
    ids = ["EV:champion",last["evidence_id"]]
    if "read" in view["tools"] and view.get("untrusted_hits"):
        hit = view["untrusted_hits"][0]
        return act("read","Check the reported coordinate bound",
                   dict(source_id=hit["source_id"],kind="body",start=1,count=1),ids)
    if "search" in view["tools"]:
        return act("search","Find a bound on item coordinates",
                   dict(query="bounded embedding",source="europepmc",limit=3),ids)
    return act("abstain","No internal scale evidence and no permitted follow-up",ids=ids)


def config(corpus=None, grants=None, *, limited=False, learn=False):
    return CampaignSpec("Check the role of item scale",1200,skill_mode="LEARNED_V1" if learn else "STATIC",
        retrieval=dict(version="memory-v1",mode="legacy",recent=0,grants=grants or {}),
        literature=dict(version=sources.VERSION,mode="snapshot",snapshot=corpus) if corpus else None,
        actions=dict(version=actions.VERSION,steps=2 if limited else 6,tools=1 if limited else 4,
                     skills=learn))


def run_one(base,task,cfg,replies):
    h = Harness.initialize(base,task,config=cfg,replies=replies)
    require(h.run("baseline")["status"]=="READY","baseline failed")
    state = h.run("run",len(replies))
    rows = study.history(h.root)[1:]
    require(len(rows)==len(replies) and h.run("resume")==state,"incomplete or unstable resume")
    return state,rows


def summarize(row):
    audit = [{k:v for k,v in x.items() if k not in ("memory","skills","inspect","history","compare","diagnose")}
             for x in row["actions"]]
    return dict(steps=audit, calls=row["llm_calls"], decision=row["promotion_status"],
                experiment=row["experiment_id"], parent=row["parent_commit"], candidate=row["git_commit"],
                submission=row.get("submission"), score=row["primary_metric"], seconds=row["gpu_seconds"],
                skill_event=row.get("skill_event"), source=row.get("source_link"),
                gates={k:v["status"] for k,v in row["verification"].items()})


def run(root):
    root.mkdir(parents=True,exist_ok=False)
    os.environ["CUDA_VISIBLE_DEVICES"]="-1"
    hashes = study.sources()
    for key in ("acceptance/p13_actions.py","acceptance/p11_sources.py","acceptance/p9_campaign.py",
                "configs/benchmarks/p9_reply.json","benchmarks/recommendation/evaluation/evaluate.py","benchmarks/recommendation/backbones/score.json"):
        hashes[key] = fingerprint(ROOT/key)
    write(root/"sources.json",dump(hashes))
    task = replace(tiny(root),campaign_id="branch",distill_interval=3,llm_call_budget=16)
    corpus = fixed_corpus()
    write(root/"corpus.json",dump(corpus))
    seed = replace(task,campaign_id="chain")
    outputs = {}
    with patch.object(OfflineReplies,"complete",branch), patch.object(
            socket.socket,"connect",side_effect=AssertionError("network denied")) as guard:
        replies = [frozen(scoring.VERSION,direct=True),frozen("fixed"),frozen("fixed",learn=True)]
        replies[2]["actions"][-1]["parameters"]["change"]["value"] = .073
        replies[2]["actions"][-1]["parameters"]["hypothesis"]["proposed_intervention"] = "Set INIT_STD to 0.073."
        state,rows = run_one(root/"A",seed,config(learn=True),replies)
        require(all(r.get("submission") and r["trials"] and r["structured_reflection"] for r in rows),
                "incomplete cross-round experiment")
        require(len(rows[0]["actions"])==1 and rows[1]["actions"][0]["status"]=="OK"
                and rows[-1]["learned_output"]=={"method":None} and not rows[-1]["skill_event"]["versions"],
                "unexpected chain")
        outputs["chain"] = [summarize(r) for r in rows]
        grant = {rows[0]["experiment_id"]:scope_of(seed,state)}
        for label, expected in (("A",["memory","submit"]),("B",["memory","search","read","submit"]),
                                ("C",["memory","abstain"])):
            cfg = config(corpus,grant if label=="A" else None,limited=label=="C")
            _,(r,) = run_one(root/label,task,cfg,[frozen(scoring.VERSION)])
            require([x.get("name") for x in r["actions"]] == expected, "branch mismatch "+label)
            require((not r["trials"] and not r["git_commit"]) if label=="C" else
                    r["trials"] and all(r["verification"][g]["status"]=="PASS" for g in ("G0","G1","G2")),
                    "candidate mismatch "+label)
            require(bool(r.get("source_link")) == (label=="B"),"external binding")
            outputs[label] = summarize(r)
        guard.assert_not_called()
    require(len({outputs[k]["steps"][0]["output"] for k in "ABC"})==1,"different first action")
    require(all(fingerprint(ROOT/k)==v for k,v in hashes.items()),"source drift")
    summary = dict(provider="scripted OfflineReplies",live="NOT_RUN",
                   source_manifest=fingerprint(root/"sources.json"),cases=outputs)
    write(root/"summary.json",dump(summary))
    print(root, fingerprint(root/"summary.json"))


if __name__=="__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("root",type=Path)
    run(parser.parse_args().root.resolve())
