"""Explicit study operations. No default matrix or implicit live provider."""
from argparse import ArgumentParser
from dataclasses import replace
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0,str(Path(__file__).resolve().parent/"src"))
from mle_rec.ablation import TRANSFER
from mle_rec.study_runner import GROUPS, TaskSpec, freeze, read, run_cell, seal
from mle_rec.heldout import evaluate_closed
from mle_rec.llm import load_settings_file
from mle_rec.statistical_analysis import generate


def main():
    p=ArgumentParser(description=__doc__)
    p.add_argument("--root",type=Path)
    sub=p.add_subparsers(dest="cmd",required=True)
    preview = sub.add_parser("plan", allow_abbrev=False)
    preview.add_argument("--experiment", type=Path, required=True)
    f=sub.add_parser("freeze",allow_abbrev=False)
    f.add_argument("--experiment", type=Path)
    f.add_argument("task",type=Path)
    f.add_argument("--groups",nargs="+")
    f.add_argument("--protocol",choices=["legacy","p7-v15","p201-a"])
    f.add_argument("--unit",choices=["LIVE-A","LIVE-B","LIVE-C"])
    f.add_argument("--diagnostics", choices=["p7-observe-v1"])
    f.add_argument("--memory-condition", choices=["M0","M1","M2"])
    f.add_argument("--research-space", choices=["bpr-design-v2"])
    f.add_argument("--training-method", choices=["p7-sampler-v1"])
    f.add_argument("--skill-cycle", choices=["bootstrap-v1"])
    f.add_argument("--request-window", choices=["compact-v1"])
    f.add_argument("--decision-policy", choices=["manual-v1", "fixed-v1", "adaptive-v1"])
    f.add_argument("--manual-intent", choices=["favor-frequent", "favor-rare"])
    f.add_argument("--method-evidence", choices=["sampler-evidence-v1"])
    f.add_argument("--corpus-sha256")
    f.add_argument("--price-calendar", choices=("regular", "cn-holiday"),
                   help="p201-a live only: reviewed China statutory holiday status of price date")
    f.add_argument("--price-date",help="p201-a live only: reviewed unchanged rates and model on this Beijing date")
    f.add_argument("--strict-replay", action="store_true")
    f.add_argument("--commitment",type=Path)
    f.add_argument("--corpus",type=Path)
    f.add_argument("--scripted",action="store_true")
    f.add_argument("--encoder",type=Path)
    f.add_argument("--seeds",nargs="+",type=int)
    f.add_argument("--rounds",type=int)
    f.add_argument("--wall",type=int)
    f.add_argument("--vault",type=Path)
    f.add_argument("--snapshot",type=Path)
    f.add_argument("--skill-sha256")
    f.add_argument("--variants",nargs="+",choices=TRANSFER)
    r=sub.add_parser("run",allow_abbrev=False)
    r.add_argument("cell")
    r.add_argument("--resume",action="store_true")
    r.add_argument("--baseline-only",action="store_true")
    r.add_argument("--approve-batch",help="P20.1 live: independently reviewed freeze SHA-256")
    r.add_argument("--price-date",help="P20.1 live: verified unchanged rates on this Beijing date (YYYY-MM-DD)")
    for parser in (f,r):
        parser.add_argument("--live",action="store_true")
        parser.add_argument("--simulate",action="store_true",help="P20.1 synthetic only; transport injected in process")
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
    if args.cmd == "plan":
        from mle_rec.experiment.config import read_config
        from mle_rec.schemas import dump
        from mle_rec.skills import digest
        config = read_config(args.experiment)
        print(dump(dict(experiment=config, experiment_sha256=digest(config))))
        return
    if not args.root:
        p.error("--root is required for study operations")
    if args.cmd == "freeze":
        if args.experiment:
            from mle_rec.experiment.config import apply
            apply(args)
        elif args.protocol is None:
            args.protocol = "legacy"
    # Route the new protocol before any legacy credential loader can be reached.
    if args.cmd=="freeze":
        if args.protocol=="p201-a":
            from mle_rec.experiment.freeze import freeze_batch
            from mle_rec.skills import digest
            spec=freeze_batch(args)
            print(spec["cells"][0]["id"],digest(spec))
            return
        if (args.research_space or args.price_calendar is not None or args.price_date is not None or args.simulate or args.unit
                or not args.groups or not args.seeds or args.rounds is None):
            p.error("select --groups --seeds --rounds; --unit and --simulate require --protocol p201-a")
        if args.wall is None:
            args.wall=3600
    if args.cmd=="run":
        batch=read(args.root/"batch.json")
        if "runtime" in batch or args.cell.startswith("LIVE-"):
            if "runtime" not in batch or args.env_file or args.simulate==args.live:
                p.error("P20.1 requires exactly one of --live or --simulate and no credential file")
        elif args.simulate or args.approve_batch is not None or args.price_date is not None:
            p.error("P20.1 controls require a P20.1 batch")
    if getattr(args, "request_window", None) and (args.protocol != "p7-v15" or not args.live or args.env_file):
        p.error("compact requests require an explicitly authorized P7 live study without an env file")
    if args.cmd == "run" and args.env_file and "request_window" in read(args.root/"batch.json"):
        p.error("compact requests do not accept credential files")
    if getattr(args,"decision_policy",None) or getattr(args,"manual_intent",None):
        if args.live or args.env_file or not args.scripted or not args.decision_policy:
            p.error("P20 decisions require explicit offline scripted policy")
    if args.cmd=="run" and (args.live or args.env_file) and "decision" in read(args.root/"batch.json"):
        p.error("P20 decisions do not accept live providers or credentials")
    if getattr(args,"skill_cycle",None) and (args.live or args.env_file):
        p.error("bootstrap-v1 requires offline scripted replies")
    if args.cmd=="run" and args.env_file and read(args.root/"batch.json").get("skill_cycle"):
        p.error("bootstrap-v1 does not accept credentials")
    if getattr(args,"live",False) and args.env_file:
        load_settings_file(args.env_file)
    if args.cmd=="freeze":
        if args.protocol=="p7-v15":
            from mle_rec.experiment.freeze import freeze_batch
            print([c["id"] for c in freeze_batch(args)["cells"]])
            return
        if (args.commitment or args.scripted or args.encoder or args.corpus or args.skill_sha256
                or args.diagnostics or args.training_method or args.method_evidence or args.corpus_sha256
                or args.strict_replay or args.skill_cycle or args.decision_policy or args.manual_intent):
            p.error("P7 options require --protocol p7-v15")
        task=replace(TaskSpec.load(args.task),max_iterations=args.rounds,context_mode="ENHANCED_CONTEXT")
        batch=freeze(args.root,task,args.groups,args.seeds,vault=args.vault,live=args.live,wall=args.wall,
                     agent_snapshot=read(args.snapshot) if args.snapshot else None,transport=args.variants)
        print([cell["id"] for cell in batch["cells"]])
    elif args.cmd=="run":
        state=run_cell(args.root,args.cell,authorize_live=args.live,resume=args.resume,
                       baseline_only=args.baseline_only,simulate=args.simulate,
                       approve_batch=args.approve_batch,price_date=args.price_date)
        print(state["status"],state["reason"],state["iterations"],state["calls"])
    elif args.cmd=="seal":
        receipt=seal(args.root)
        if receipt:
            print(receipt)
    elif args.cmd=="final":
        if read(args.root/"batch.json")["version"]=="p7-v15":
            p.error("use the independent p7_final.py entry")
        print(evaluate_closed(args.root,args.vault,authorize_gpu=args.gpu))
    else:
        if read(args.root/"batch.json")["version"]=="p7-v15":
            if args.outcomes or args.gpu_hour_usd is not None:
                p.error("development report only")
            from mle_rec.v15_report import report
            return report(args.root,args.output)
        generate(args.root,args.output,outcomes=args.outcomes,gpu_price=args.gpu_hour_usd)


if __name__=="__main__":
    main()
