"""Explicit study operations. No default matrix or implicit live provider."""
from argparse import ArgumentParser
from dataclasses import replace
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent/"src"))
from mle_rec.study_runner import GROUPS, TRANSFER, TaskSpec, freeze, read, run_cell, seal
from mle_rec.heldout import evaluate_closed
from mle_rec.llm import load_settings_file
from mle_rec.statistical_analysis import generate


def main():
    p=ArgumentParser(description=__doc__)
    p.add_argument("--root",type=Path,required=True)
    sub=p.add_subparsers(dest="cmd",required=True)
    f=sub.add_parser("freeze")
    f.add_argument("task",type=Path)
    f.add_argument("--groups",nargs="+",choices=GROUPS,required=True)
    f.add_argument("--seeds",nargs="+",type=int,required=True)
    f.add_argument("--rounds",type=int,required=True)
    f.add_argument("--wall",type=int,default=3600)
    f.add_argument("--vault",type=Path)
    f.add_argument("--snapshot",type=Path)
    f.add_argument("--variants",nargs="+",choices=TRANSFER)
    r=sub.add_parser("run")
    r.add_argument("cell")
    r.add_argument("--resume",action="store_true")
    for parser in (f,r):
        parser.add_argument("--live",action="store_true")
        parser.add_argument("--env-file",type=Path)
    sub.add_parser("seal")
    t=sub.add_parser("final")
    t.add_argument("--vault",type=Path,required=True)
    t.add_argument("--gpu",action="store_true")
    a=sub.add_parser("report")
    a.add_argument("--output",type=Path,required=True)
    a.add_argument("--outcomes",type=Path)
    a.add_argument("--gpu-hour-usd",type=float)
    args=p.parse_args()
    if getattr(args,"live",False) and args.env_file:
        load_settings_file(args.env_file)
    if args.cmd=="freeze":
        task=replace(TaskSpec.load(args.task),max_iterations=args.rounds,context_mode="ENHANCED_CONTEXT")
        batch=freeze(args.root,task,args.groups,args.seeds,vault=args.vault,live=args.live,wall=args.wall,
                     agent_snapshot=read(args.snapshot) if args.snapshot else None,transport=args.variants)
        print([cell["id"] for cell in batch["cells"]])
    elif args.cmd=="run":
        state=run_cell(args.root,args.cell,authorize_live=args.live,resume=args.resume)
        print(state["status"],state["reason"],state["iterations"],state["calls"])
    elif args.cmd=="seal":
        seal(args.root)
    elif args.cmd=="final":
        print(evaluate_closed(args.root,args.vault,authorize_gpu=args.gpu))
    else:
        generate(args.root,args.output,outcomes=args.outcomes,gpu_price=args.gpu_hour_usd)


if __name__=="__main__":
    main()
