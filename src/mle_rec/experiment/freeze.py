"""Validate the requested study and write its immutable batch inputs once."""
from dataclasses import asdict, replace
import random
import re

from acceptance.p14_rc import candidate, copy_code

from .. import method_evidence, sampling, scoring, sources
from ..ablation import NUMERIC, static_skills
from ..diagnostics import P7_VERSION
from ..embedding import DEFAULT
from ..llm import settings
from ..schemas import dump, fingerprint, require, write
from ..skills import digest
from ..study_runner import read
from .assignment import resolve
from .design import PLAN, VERSION, advice, arms, encoder, validate_task


def freeze_batch(args):
    if getattr(args,"protocol",None)=="p201-a":
        from .. import live_protocol
        return live_protocol.freeze_batch(args)
    require(not getattr(args,"simulate",False) and not getattr(args,"unit",None),"runtime requires p201-a")
    require(args.scripted!=args.live and not args.vault and not args.variants and args.commitment
            and args.commitment.name=="commitment.json","select --scripted or --live and public commitment")
    cycle = getattr(args, "skill_cycle", None)
    window = getattr(args, "request_window", None)
    if window is not None:
        from ..campaign import WINDOW
        require(window == WINDOW and args.live and not getattr(args, "env_file", None) and
                args.groups == ["Active"] and args.seeds == [17] and args.rounds == 2 and
                0 < args.wall <= 1200 and getattr(args, "method_evidence", None) == method_evidence.VERSION,
                "request window requires an explicitly authorized two-round Active study")
    policy = getattr(args, "decision_policy", None)
    intent = getattr(args, "manual_intent", None)
    if policy is not None or intent is not None:
        from .. import p20_decision
        require(args.scripted is True and args.live is False and cycle is None
                and not getattr(args, "env_file", None) and args.groups == ["Active"]
                and args.seeds == [17] and args.rounds == 2 and not getattr(args, "strict_replay", False)
                and getattr(args, "training_method", None) == sampling.VERSION
                and getattr(args, "diagnostics", None) == P7_VERSION, "invalid P20 decision scope")
        decision = p20_decision.config(policy, intent)
    if cycle is not None:
        from .. import paired_cycle
        require(cycle == paired_cycle.VERSION and args.scripted is True and args.live is False
                and args.groups == ["Active"] and args.seeds == [17] and args.rounds == 4
                and getattr(args,"diagnostics",None) == P7_VERSION
                and getattr(args,"training_method",None) == sampling.VERSION
                and not any(getattr(args,k,None) for k in ("env_file","snapshot","skill_sha256","corpus",
                        "encoder","method_evidence","corpus_sha256","strict_replay")),
                "bootstrap-v1 requires only the scripted Active_17 sampler and observations for four rounds")
    commitment = read(args.commitment)
    require(set(commitment)=={"labels_sha256"} and re.fullmatch("[0-9a-f]{64}",commitment["labels_sha256"]),
            "invalid public commitment")
    task = validate_task(args.task,commitment,args.scripted)
    plan = read(PLAN)
    all_groups = arms(plan)
    require(args.groups and len(set(args.groups))==len(args.groups) and set(args.groups)<=all_groups.keys()
            and args.seeds and len(set(args.seeds))==len(args.seeds) and all(0<=i<2**31 for i in args.seeds)
            and 0<args.rounds<=task.max_iterations and args.wall>0,"invalid P7 design")
    groups = {g:all_groups[g] for g in args.groups}
    diagnostics = getattr(args, "diagnostics", None)
    require(not task.collect_diagnostics and (diagnostics is None or
            diagnostics == P7_VERSION and set(groups) == {"Active"}), "use Active with explicit P7 diagnostics")
    require(not args.scripted or args.rounds<=3 or cycle is not None,"scripted fixture supports up to three rounds")
    require("Evolve" not in groups or args.live and args.rounds>3,
            "evolution requires a live study with a post-validation round")
    provider = settings() if args.live else dict(model="scripted-development")
    require(not args.live or provider.get("usd_per_million"),"priced model required")
    validated = []
    proof = None
    if any(a["skills"]=="validated" for a in groups.values()):
        require(args.snapshot and args.skill_sha256 and fingerprint(args.snapshot)==args.skill_sha256,
                "independently pinned validated skill required")
        proof = args.skill_sha256
        validated = advice(read(args.snapshot),task)
    else:
        require(not args.snapshot and not args.skill_sha256,"unused skill input")
    corpus = None
    evidence = getattr(args,"method_evidence",None)
    pin = getattr(args,"corpus_sha256",None)
    replay = getattr(args,"strict_replay",False)
    require(evidence or not (pin or replay),"unused source approval")
    if evidence:
        require(evidence==method_evidence.VERSION and args.corpus and pin and set(groups)=={"Active"}
                and args.training_method==sampling.VERSION and diagnostics==P7_VERSION
                and args.corpus.stat().st_size<=70000, "invalid method evidence scope")
        corpus = read(args.corpus)
        method_evidence.approve(corpus,pin,args.live)
    elif any(a["snapshot"] for a in groups.values()):
        require(args.corpus,"fixed corpus required")
        corpus = read(args.corpus)
        data = sources.open_snapshot(corpus)
        require(data["documents"] and data["fragment"] and data["fragment"]["status"]=="AVAILABLE"
                and data["origin"]==("live" if args.live else "fixture"),
                "empty or incompatible corpus")
    else:
        require(not args.corpus,"unused corpus")
    model = str(args.encoder.resolve()) if args.encoder else DEFAULT
    model_hash = encoder(groups,model)
    require(not args.encoder or model_hash,"unused encoder")
    task = replace(task,max_iterations=args.rounds,distill_interval=3)
    cells = []
    for seed in args.seeds:
        block = [dict(id=f"{g}_{seed}",group=g,seed=seed,variant=None) for g in args.groups]
        random.Random(seed).shuffle(block)
        cells.extend(block)
    v = plan["validation"]
    spec = dict(version=VERSION,plan=plan,task=asdict(task),inputs=task.inputs(),groups=groups,cells=cells,
        provider=provider,live=args.live,wall=args.wall,commitment=commitment,code=candidate(),
        static=static_skills(),validated=validated,proof=proof,corpus=corpus,encoder=model_hash,model_dir=model,
        fixed=NUMERIC[scoring.MODEL],generated=scoring.contract(scoring.DOT),initial_memory=[],
        study_training_seeds=v["seeds"],study_rounds=v["rounds"],study_boundary=task.distill_interval)
    if cycle is not None:
        spec.update(skill_cycle=cycle, static=[])
    if window is not None:
        spec["request_window"] = window
    if policy is not None:
        spec.update(decision=decision, static=[])
    if diagnostics:
        spec["diagnostics"] = diagnostics
    if evidence:
        spec["method_evidence"] = dict(version=evidence,pin=pin,mode="replay" if replay else "snapshot")
    method = getattr(args,"training_method",None)
    if method is not None:
        require(method==sampling.VERSION and diagnostics==P7_VERSION, "sampling requires Active P7 observations")
        spec["training_method"] = dict(version=method,source_sha256=sampling.source_hash())
    for c in cells:
        resolve(spec,task,c)
    return persist(args.root,spec)


def persist(root,spec):
    root.mkdir(parents=True,exist_ok=False)
    copy_code(root/"frozen-code",spec["code"])
    if "experiment" in spec:
        from .config import lock_bytes
        with (root / "experiment.lock.json").open("xb") as lock:
            lock.write(lock_bytes(spec))
    write(root/"batch.json",dump(spec))
    write(root/"freeze.json",dump(dict(sha256=digest(spec))))
    return spec
