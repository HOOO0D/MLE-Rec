"""One explicitly requested, budget-limited P6.4 stage. Never chains paid stages."""
from argparse import ArgumentParser
from dataclasses import replace
import json
import os
from pathlib import Path
import sys
from urllib.parse import urlsplit

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"src"))
from mle_rec.campaign import CampaignSpec
from mle_rec.harness import Harness
from mle_rec.llm import load_settings_file,settings
from mle_rec.schemas import TaskSpec, require
from mle_rec.storage import Store

STAGES = {"PREFLIGHT":(1,4,300,None),"PILOT":(5,17,1950,"p64_preflight"),
          "FULL":(10,33,4050,"p64_pilot")}


def main():
    p=ArgumentParser(description=__doc__)
    p.add_argument("stage",choices=STAGES)
    p.add_argument("--root",type=Path,default=Path("runs/p64-v6"))
    p.add_argument("--task",type=Path,default=Path("data/p64/task.yaml"))
    p.add_argument("--live",action="store_true",required=True)
    p.add_argument("--resume",action="store_true")
    args=p.parse_args()
    stage=args.stage
    rounds,calls,wall,previous=STAGES[stage]
    name="p64_"+stage.lower()
    root=args.root/name
    require(root.exists()==args.resume, "use --resume only for existing campaign")
    load_settings_file(Path(".env"))
    settings()
    base=os.environ["MLE_REC_ENDPOINT"].rstrip("/")
    path=urlsplit(base).path
    if path in ("","/v1","/api/v1"):
        os.environ["MLE_REC_ENDPOINT"]=base+("/v1/chat/completions" if not path else "/chat/completions")
    source=TaskSpec.load(args.task)
    task=replace(source,campaign_id=name,max_iterations=rounds,llm_call_budget=calls,
                 gpu_budget=dict(experiment_seconds=min(500,wall),campaign_seconds=wall),
                 experiment_timeout=150)
    config=CampaignSpec("Improve paired validation NDCG@10 of SASRec within the frozen protocol. "
                        "Choose one new falsifiable local mechanism per iteration.",wall,
                        stage=stage,predecessor=previous)
    if not args.resume:
        h=Harness.initialize(args.root,task,config=config)
        state=h.run("baseline")
    else:
        h=Harness(root)
        db=Store(root)
        try:
            saved,state=db.load()
            require(saved==task and state["campaign"]["stage"]==stage,"configuration mismatch")
        finally:
            db.db.close()
        state=h.run("resume")
    while state["status"]=="READY" and state["iterations"]<rounds:
        if stage=="PILOT" and state["iterations"]==2 and not state["interventions"]:
            h.pause()
            state=Harness(root).run("resume")
            require(state["status"]=="READY","resume failed")
        state=h.run("run")
        summary=json.loads((root/"campaign_summary.json").read_text(encoding="utf-8"))
        print(stage,state["status"],state["iterations"],state["calls"],summary["measured"],
              summary["failures"], flush=True)
    print(stage,state["status"],state["calls"],state["reason"],flush=True)
    if state["status"]!="COMPLETED":
        sys.exit(1)


if __name__=="__main__":
    main()
