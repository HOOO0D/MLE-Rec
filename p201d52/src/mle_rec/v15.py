"""Versioned P7 Study dispatch. P6.5 groups and their input contract stay separate."""
from dataclasses import asdict, replace
from pathlib import Path
import random
import re

from acceptance.p14_rc import candidate, copy_code
from . import actions, retrieval, sampling, scoring, sources, study_runner as runner
from .ablation import NUMERIC, static_skills
from .campaign import CampaignSpec
from .diagnostics import P7_VERSION
from . import method_evidence
from .embedding import BGE, DEFAULT
from .harness import Harness
from .llm import settings
from .memory import scope_of
from .p7_integrity import baseline, integrity, public
from .schemas import TaskSpec, dump, fingerprint, require, write
from .skills import SkillLibrary, digest
from .study_runner import ROOT, read
from .workspace import Workspace

VERSION = "p7-v15"
PLAN = ROOT/"configs/studies/v15.json"
CONFIG = ROOT/"configs/benchmarks/p7.json"


def arms(plan):
    require(plan["version"]==VERSION,"wrong plan")
    groups = {name:dict(plan["defaults"],**changes) for name,changes in plan["arms"].items()}
    for a,b in plan["pairs"]:
        require(sum(groups[a][k]!=groups[b][k] for k in plan["defaults"])==1,"confounded pair")
    return groups


def validate_task(path,commitment,scripted,*,runtime_live=None):
    task = TaskSpec.load(path)
    if runtime_live is not None:
        expected = ("MovieLens-100K", "openai_compatible") if runtime_live else ("synthetic", "offline_reply")
        require((task.dataset_name,task.provider)==expected and not task.collect_diagnostics
                and task.training_config.get("device")=="cpu", "wrong P20.1 task or transport")
    p, cfg = task.protocol,read(CONFIG)
    require(path.resolve().parent==Path(task.dataset_path).parent and
            [Path(x) for x in (task.dataset_path,task.validation_path,task.confirmation_path)]==
            [path.resolve().parent/name for name in ("train.tsv","search.tsv","confirm.tsv")]
            and Path(task.source_dir)==ROOT/"backbone" and Path(task.train_entrypoint)==ROOT/"backbone/train.py"
            and Path(task.evaluation_entrypoint)==ROOT/"benchmark_p7/evaluate.py","unexpected P7 paths")
    require(task.context_mode=="ENHANCED_CONTEXT" and task.adapter=="torch"
            and task.task_type=="next_rating_basket" and task.mutation_mode=="NUMERIC_ONLY"
            and not task.mutation_policy and task.protected_files==["amazon.py"]
            and task.allowed_modifications=={scoring.MODEL:["DIM","INIT_STD"]}
            and task.verification_loss=="bce_logits" and task.metric_direction=="maximize"
            and [task.primary_metric,*task.secondary_metrics]==["NDCG@10","Recall@10","Hit@10"]
            and task.random_seeds==cfg["seeds"] and task.min_seed_wins==cfg["min_seed_wins"]
            and task.min_delta==cfg["min_delta"] and p["split"]=="validation"
            and p["tie_break"]=="item_id" and all(p[k]==cfg[k] for k in ("split_rule","ranking","k"))
            and p["config_sha256"]==fingerprint(CONFIG)
            and p["prepare_sha256"]==fingerprint(ROOT/"benchmark_p7/prepare.py"),"P7 rules mismatch")
    if task.dataset_name=="synthetic":
        require(scripted and task.training_config==dict(cfg["training"],epochs=1,batch_size=8,
                n_users=p["users"],n_items=p["items"],train_file=task.dataset_path),"synthetic CPU only")
    else:
        from acceptance.p8_campaign import check_contract, MANIFEST
        from benchmark_p7.calibrate import check_task
        check_contract(task)
        check_task(path)
        frozen = read(MANIFEST)
        original = frozen["primary"]
        require(frozen["status"]=="PASS" and original["config"]==cfg and original["protocol"]==p
                and original["final"]["commitment"]==commitment
                and fingerprint(MANIFEST.with_name("baseline_results.csv"))==frozen["results_sha256"]
                and all(fingerprint(ROOT/name)==sha for name,sha in original["source_sha256"].items()),
                "P7 anchor mismatch")
    public(task)
    return task


def advice(bundle,task):
    from .study import passes
    require(bundle and set(bundle)=={"skill","report"},"qualified skill required")
    skill, report = bundle["skill"],bundle["report"]
    checked = SkillLibrary._decode(dump(skill))
    scope = scope_of(task,dict(original=Workspace(ROOT,task).manifest(Path(task.source_dir)),inputs=task.inputs()))
    # P12 records allocation before promotion raises confidence from .25 to .75.
    treatment = SkillLibrary.advice(dict(checked, confidence=.25))
    a,b = report["arms"]["A"], report["arms"]["B"]
    rounds = report["budgets"]["iterations"]
    exposure = [[checked["skill_id"],checked["version"]]]
    experiments = set(a["experiments"] + b["experiments"])
    require(checked["validation_status"]=="ACTIVE" and checked["strategy"]=="LEARNED_V1"
            and checked["origin"]=="AGENT" and checked["scope"]==scope==report["scope"]
            and report["study_id"] in checked["validation_ids"] and report["decision"]=="VALIDATED"
            and report["rule"]=="paired-passes-v1" and report["held_out_seeds"]
            and report["protocol"]==digest(task.protocol) and report["provider"]=="openai_compatible"
            and len(set(report["seeds"]))==len(report["seeds"])>=2
            and set(report["seeds"]).isdisjoint(task.random_seeds)
            and report["evidence"]==checked["supporting_experiments"]+checked["counter_evidence"]
            and len(set(checked["supporting_experiments"]))>=2 and checked["confidence"]==.75
            and rounds>=3 and len(a["experiments"])==len(b["experiments"])==rounds
            and len(experiments)==2*rounds and experiments.isdisjoint(report["evidence"])
            and a["baseline"]==b["baseline"] and a["agent_fingerprint"]==b["agent_fingerprint"]
            and a["skills_per_iteration"]==[[]]*rounds and b["skills_per_iteration"]==[exposure]*rounds
            and all(checked[k]==report[k] for k in ("version","skill_id","content_hash"))
            and report["allocation"]=={"A":[],"B":[treatment]} and passes(a,b),
            "unqualified skill")
    return [SkillLibrary.advice(checked)]


def encoder(groups, model):
    if any(a["retrieval"] in ("dense","hybrid") for a in groups.values()):
        BGE(model)
        return BGE.fingerprint


def freeze_batch(args):
    if getattr(args,"protocol",None)=="p201-a":
        from . import live_protocol
        return live_protocol.freeze_batch(args)
    require(not getattr(args,"simulate",False) and not getattr(args,"unit",None),"runtime requires p201-a")
    require(args.scripted!=args.live and not args.vault and not args.variants and args.commitment
            and args.commitment.name=="commitment.json","select --scripted or --live and public commitment")
    cycle = getattr(args, "skill_cycle", None)
    window = getattr(args, "request_window", None)
    if window is not None:
        from .campaign import WINDOW
        require(window == WINDOW and args.live and not getattr(args, "env_file", None) and
                args.groups == ["Active"] and args.seeds == [17] and args.rounds == 2 and
                0 < args.wall <= 1200 and getattr(args, "method_evidence", None) == method_evidence.VERSION,
                "request window requires an explicitly authorized two-round Active study")
    policy = getattr(args, "decision_policy", None)
    intent = getattr(args, "manual_intent", None)
    if policy is not None or intent is not None:
        from . import p20_decision
        require(args.scripted is True and args.live is False and cycle is None
                and not getattr(args, "env_file", None) and args.groups == ["Active"]
                and args.seeds == [17] and args.rounds == 2 and not getattr(args, "strict_replay", False)
                and getattr(args, "training_method", None) == sampling.VERSION
                and getattr(args, "diagnostics", None) == P7_VERSION, "invalid P20 decision scope")
        decision = p20_decision.config(policy, intent)
    if cycle is not None:
        from . import paired_cycle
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
    write(root/"batch.json",dump(spec))
    write(root/"freeze.json",dump(dict(sha256=digest(spec))))
    return spec


def verify(root,spec):
    if "runtime" in spec:
        from . import live_protocol
        live_protocol.isolated_environment()
    task = TaskSpec(**spec["task"])
    if "runtime" in spec:
        require(spec.get("root_sha256")==digest(str(root.resolve())) and len(spec["cells"])==1,
                "foreign P20.1 batch root or roster")
        resolve(spec,task,spec["cells"][0])
    else:
        require(task.provider!="deepseek" and not any(g.startswith("LIVE-") for g in spec["groups"]),
                "missing runtime")
    require(spec["inputs"]==task.inputs() and spec["code"]==candidate()==candidate(root/"frozen-code")
            and spec["encoder"]==encoder(spec["groups"],spec["model_dir"]),"P7 input or source drift")
    return spec,task


def sampling_plan(pair, index):
    plan = pair["plan_enhanced"]
    value = (1.0,-1.0,0.5)[index]
    plan["change"] = dict(file=sampling.FILE,variable=sampling.VARIABLE,value=value)
    plan["hypothesis"].update(target_component=sampling.VARIABLE,
        observation="The parent supplies Search subgroup support and training negative frequency.",
        suspected_mechanism="Exposure to popular negatives may affect head and tail ranking differently.",
        proposed_intervention=f"Set the training negative frequency exponent to {value}.",
        predicted_outcomes=["Mean sampled train frequency shifts and paired Search NDCG improves."],
        assumptions=["Training prefix popularity is informative."],
        uncertainty="Tail coverage could deteriorate.")
    plan["experiment_plan"].update(controlled_variables=["optimizer","scorer","seeds","protocol"],
        diagnostic_targets=["mean sampled train frequency","tail Recall@10"])
    plan["novelty_check"].update(difference_from_prior_attempts=f"Predeclared exponent {value}.",
                                justification="Isolate sampling weights.")
    pair["reflect_enhanced"]["HYPOTHESIS"]="Negative exposure may affect ranking."


def replies_for(task,arm,corpus):
    if "decision" in arm:
        from .p20_decision import script
        return script(arm["decision"])
    if "skill_cycle" in arm:
        from .cycle_policy import script
        return script(task)
    from acceptance.p9_campaign import reply
    from acceptance.p11_sources import QUERY, READ
    from acceptance.p13_actions import act
    sequence = []
    for i in range(task.max_iterations):
        if arm.get("method_evidence"):
            sequence.append(method_evidence.script())
            continue
        generated = arm["space"]=="generated"
        pair = reply(scoring.VERSION if generated and not i else "fixed")
        plan = pair["plan_enhanced"]
        if i:
            value = (.05,.03,.01)[i]
            plan["change"]["value"]=value
            plan["hypothesis"]["proposed_intervention"]=f"Set INIT_STD to {value}."
        if arm.get("training_method"):
            sampling_plan(pair,i)
        ids = plan["hypothesis"]["evidence_ids"]
        if arm["snapshot"]:
            fragment = sources.open_snapshot(corpus)["fragment"]
            ids.append(fragment["evidence_id"])
            plan["hypothesis"]["external_claim"]=fragment["text"][:200]
        if arm["active"]:
            steps = ([act("memory","Check prior sampling experiments",dict(query="negative frequency"))]
                     if arm.get("training_method") else
                     [act("memory","Check prior scale experiments",dict(query="item scale"))])
            if arm.get("diagnostics"):
                if i:
                    previous = retrieval.Document("experiments", f"{task.campaign_id}-{i:04d}", {}, "").evidence_id
                    steps.append(act("compare","Check paired Search differences",dict(id=previous),[previous]))
                steps.append(act("diagnose","Inspect parent training and Search groups",dict(id="EV:champion")))
                ids.append("EV:last-diagnostic")
            if arm["snapshot"]:
                steps.extend([act("search", QUERY["purpose"],{k:v for k,v in QUERY.items() if k!="purpose"}),
                              act("read","Inspect the coordinate bound",READ)])
            purpose = "Test the sampling hypothesis" if arm.get("training_method") else "Test the scale hypothesis"
            steps.append(act("submit",purpose,pair.pop("plan_enhanced"),ids))
            pair["actions"]=steps
            if arm["evolve"] and (i+1)%task.distill_interval==0:
                pair["reflect_enhanced"]["request_skill"]=True
                pair["learn_skill_enhanced"]=dict(method=None)
        elif arm["snapshot"]:
            pair.update(source_query_enhanced=QUERY,source_read_enhanced=READ)
        sequence.append(pair)
    return sequence


def resolve(spec,task,cell):
    if "runtime" in spec:
        from . import live_protocol
        return live_protocol.resolve(spec,task,cell)
    require(not cell["group"].startswith("LIVE-") and task.provider!="deepseek", "missing runtime")
    g = spec["groups"][cell["group"]]
    cycle = "skill_cycle" in spec
    if cycle:
        from . import paired_cycle
        require(spec["skill_cycle"] == paired_cycle.VERSION and spec["version"] == VERSION
                and spec["live"] is False and spec["provider"] == dict(model="scripted-development")
                and cell == paired_cycle.CELL and spec["cells"] == [cell]
                and spec["groups"] == {"Active":arms(read(PLAN))["Active"]}
                and task.dataset_name == "synthetic" and task.training_config["device"] == "cpu"
                and task.random_seeds == read(CONFIG)["seeds"] and task.max_iterations == 4
                and task.distill_interval == spec["study_boundary"] == spec["study_rounds"] == 3
                and spec["study_training_seeds"] == paired_cycle.SEEDS
                and spec["plan"]["validation"] == read(PLAN)["validation"]
                and spec.get("diagnostics") == P7_VERSION and "training_method" in spec
                and "method_evidence" not in spec and not any(spec[k] for k in
                        ("corpus","encoder","proof","validated","initial_memory","static")),
                "invalid bootstrap-v1 study")
    seed = cell["seed"]
    uniform = g["policy"]=="uniform"
    provider = "local_policy" if uniform else ("openai_compatible" if spec["live"] else "offline_reply")
    t = replace(task,campaign_id=cell["id"],provider=provider,
                mutation_mode=scoring.VERSION if g["space"]=="generated" else "NUMERIC_ONLY")
    skills = {"none":[],"manual":spec["static"],"validated":spec["validated"]}[g["skills"]]
    require(g["skills"]=="none" or skills,"empty skill treatment")
    mode = "LEARNED_V1" if g["evolve"] or cycle else "STATIC"
    arm = dict(g,protocol=VERSION,search_seed=seed,memory=g["retrieval"]!="off",
               static=bool(skills or g["evolve"]),distill=mode,
               sampling=dict(temperature=.5,remote_seed=seed,max_tokens=2048))
    if "decision" in spec:
        require(not cycle and spec["version"] == VERSION and spec["live"] is False
                and spec["provider"] == dict(model="scripted-development")
                and cell == dict(id="Active_17", group="Active", seed=17, variant=None) and spec["cells"] == [cell]
                and spec["groups"] == {"Active":arms(read(PLAN))["Active"]} and spec["plan"] == read(PLAN)
                and task.dataset_name == "synthetic" and task.training_config["device"] == "cpu"
                and task.random_seeds == read(CONFIG)["seeds"] and task.max_iterations == 2
                and spec.get("diagnostics") == P7_VERSION and "training_method" in spec
                and not any(spec[k] for k in ("encoder", "proof", "validated", "static", "initial_memory"))
                and ((spec["corpus"] is None and "method_evidence" not in spec) or
                     (spec["corpus"] and spec.get("method_evidence", {}).get("mode") == "snapshot")),
                "invalid P20 decision study")
        arm["decision"] = spec["decision"]
    if cycle:
        arm.update(skill_cycle=spec["skill_cycle"], static=True)
    literature = sources.policy(dict(version=sources.VERSION,mode="snapshot",snapshot=spec["corpus"]),
                                study=True) if g["snapshot"] else None
    tools = dict(version=actions.VERSION,steps=6,tools=4,skills=arm["static"]) if g["active"] else None
    if "diagnostics" in spec:
        require(spec["diagnostics"]==P7_VERSION and cell["group"]=="Active" and tools,
                "invalid diagnostic arm")
        arm.update(diagnostics=P7_VERSION)
        tools.update(diagnostics=P7_VERSION, result_bytes=8192)
        t = replace(t,collect_diagnostics=True)
    if "training_method" in spec:
        require(arm.get("diagnostics")==P7_VERSION and spec["training_method"]==
                dict(version=sampling.VERSION,source_sha256=sampling.source_hash()), "sampling version integrity")
        arm.update(training_method=sampling.VERSION)
        t = replace(t,mutation_mode=sampling.VERSION)
    if "method_evidence" in spec:
        approved = spec["method_evidence"]
        require(approved["version"]==method_evidence.VERSION and approved["mode"] in ("snapshot","replay")
                and arm.get("training_method")==sampling.VERSION and cell["group"]=="Active"
                and set(spec["groups"])=={"Active"} and not g["snapshot"],"method evidence not granted")
        src = method_evidence.approve(spec["corpus"],approved["pin"],spec["live"])
        arm["method_evidence"] = approved["version"]
        literature = sources.policy(dict(version=sources.VERSION,mode=approved["mode"],
            sources=[src],snapshot=spec["corpus"]),study=True)
    if "request_window" in spec:
        from .campaign import WINDOW
        require(spec["request_window"] == WINDOW and provider == "openai_compatible" and
                spec["cells"] == [dict(id="Active_17", group="Active", seed=17, variant=None)] and
                cell == spec["cells"][0] and spec["plan"] == read(PLAN) and task.max_iterations == 2 and
                arm.get("method_evidence") == method_evidence.VERSION and 0 < spec["wall"] <= 1200,
                "request window scope drift")
        arm.update(window=WINDOW)
        tools.update(window=WINDOW, usd=1)
    config = CampaignSpec("Improve paired Search NDCG@10 under frozen confirmation gates.",spec["wall"],
            stage="BENCHMARK",skill_mode=mode,api_retries=0,invalid_retries=0,
            retrieval=retrieval.policy(dict(version=retrieval.VERSION,mode=g["retrieval"],model_dir=spec["model_dir"])),
            actions=tools,literature=literature,
            **(spec["plan"]["live_limits"] if provider=="openai_compatible" else {}))
    replies = replies_for(t,arm,spec["corpus"]) if provider=="offline_reply" else None
    return t,dict(skills=skills,comparison=arm,batch=digest(spec)),config,replies


def authorize(folder,t,study,config,replies):
    base = next((p for p in folder.parents if (p/"batch.json").is_file()),None)
    require(base and not (base/"sealed.json").exists(),"inactive P7 study")
    spec,task = runner.load(base)
    require(spec["version"]==VERSION and study["batch"]==digest(spec) and config.stage=="BENCHMARK",
            "unauthorized benchmark")
    cell = next((c for c in spec["cells"] if folder.is_relative_to(runner.directory(base,c))),None)
    require(cell,"unknown arm")
    expected = resolve(spec,task,cell)
    if folder==runner.directory(base,cell)/cell["id"]:
        require(expected==(t,study,config,replies),"changed P7 campaign")
    else:
        original,initial,_,_ = expected
        if "runtime" in spec:
            from . import live_cycle
            require(spec["runtime"]["unit"]=="LIVE-C" and study["comparison"].get("role") in ("A","B")
                    and study["comparison"].get("runtime")==spec["runtime"] and config.skill_mode=="STATIC"
                    and t.provider=="deepseek" and replies is None, "invalid LIVE-C assignment")
            live_cycle.authorize(folder,t,study,config,replies,spec,cell,original,initial)
            return live_cycle.VERSION
        if "skill_cycle" in spec:
            from . import paired_cycle
            paired_cycle.authorize(folder,t,study,config,replies,spec,cell,original,initial)
            return paired_cycle.VERSION
        require(folder.is_relative_to(runner.directory(base,cell)/"studies")
                and initial["comparison"]==study["comparison"] and config.skill_mode=="STATIC"
                and spec["live"] and initial["comparison"]["evolve"]
                and t==replace(original,campaign_id=t.campaign_id,random_seeds=spec["study_training_seeds"],
                    min_seed_wins=2,max_iterations=spec["study_rounds"],llm_call_budget=3*spec["study_rounds"]),
                "invalid independent validation")


def check_start(root,t,folder,row):
    if t.dataset_name!="synthetic":
        from acceptance.p8_campaign import check_baseline
        check_baseline(row,t)
    stamp = baseline(folder,row)
    anchor = root/"baseline.json"
    if not anchor.exists():
        write(anchor,dump(stamp))
    require(read(anchor)==stamp,"unpaired baseline")


def execute(root,spec,task,cell,authorize_live,resume,baseline_only,*,simulate=None,approve_batch=None,price_date=None):
    if "runtime" in spec:
        from . import live_protocol
        live_protocol.controls(spec,authorize_live,simulate,approve_batch,price_date)
        assignment = resolve(spec,task,cell)
        if authorize_live:
            from . import deepseek
            with deepseek.authorized():
                return _execute(root,spec,cell,assignment,resume,baseline_only,price_date)
    else:
        require(not simulate and approve_batch is None and price_date is None and authorize_live==spec["live"]
                and (not authorize_live or settings()==spec["provider"]),"explicit matching provider required")
        assignment = resolve(spec,task,cell)
    return _execute(root,spec,cell,assignment,resume,baseline_only,None)


def _execute(root,spec,cell,assignment,resume,baseline_only,price_date):
    t,study,cfg,replies = assignment
    base = runner.directory(root,cell)
    folder = base/t.campaign_id
    if "runtime" in spec:
        from . import live_protocol
        live_protocol.check_root(root,folder)
    if resume:
        saved = runner.checkpoint(folder)
        require(saved["study"]==study,"study drift")
        if "runtime" in spec:
            live_protocol.check_resume(folder,t,study,cfg)
            require(not baseline_only or saved["iterations"]==0, "baseline-only cannot resume an active search")
            if saved["baseline"] and saved["iterations"]:
                check_start(root,t,folder,runner.history(folder)[0])
        h = Harness(folder)
        state = h.run("resume")
    else:
        base.mkdir(parents=True,exist_ok=False)
        h = Harness.initialize(base,t,study=study,config=cfg,replies=replies)
        state = h.run("baseline")
    if state["status"]=="CREATED":
        state = h.run("baseline")
    if state["baseline"]:
        check_start(root,t,folder,runner.history(folder)[0])
    if baseline_only:
        return state
    while state["status"]=="READY":
        if price_date is not None:
            live_protocol.check_date(price_date)
        from .learned import cutoff
        boundary = cutoff(runner.history(folder)) if spec.get("runtime", {}).get("research_space") else spec["study_boundary"]
        if cfg.skill_mode=="LEARNED_V1" and state["iterations"]==boundary:
            runner.validate_boundary(base,folder,t,study["comparison"],spec,state)
            if price_date is not None:
                live_protocol.check_date(price_date)
        state = h.run("run")
    return state


def closure(root,spec,task):
    from copy import deepcopy
    from .policy import PromotionPolicy
    from .verification import confirmation, preliminary
    from .storage import Store
    winners = {}
    for cell in spec["cells"]:
        t,study,cfg,replies = resolve(spec,task,cell)
        folder = runner.directory(root,cell)/cell["id"]
        if "runtime" in spec:
            from . import live_protocol
            live_protocol.check_root(root,folder)
            preliminary, confirmation = live_protocol.complete_search, live_protocol.full_confirmation
        store = Store(folder)
        try:
            actual,state = store.load()
            rows = store.history()
        finally:
            store.db.close()
        require(actual==t and state["study"]==study and state.get("replies")==replies
                and state["inputs"]==spec["inputs"] and state["environment"]==spec["code"]["environment"]
                and state["protocol_hash"]==digest([state["inputs"],asdict(t),state["environment"]])
                and state["status"] in ("COMPLETED","FAILED") and state["active"] is None
                and state["campaign"]==read(folder/"campaign_spec.json")
                and digest(state["campaign"])==state["campaign_hash"]
                and state["campaign"]["comparison_hash"]==digest(study)
                and rows and len(rows)==state["iterations"]+1,"incomplete or changed campaign")
        champion = None
        stamps = []
        for i,row in enumerate(rows):
            require(row["iteration"]==i and row["experiment_id"]==f"{t.campaign_id}-{i:04d}"
                    and row["protocol_hash"]==state["protocol_hash"] and row["phase"]=="COMPLETED"
                    and row["parent_iteration"]==(champion["iteration"] if champion else None)
                    and row["parent_commit"]==(champion["git_commit"] if champion else None),"broken lineage")
            if spec.get("diagnostics"):
                from .observations import verify
                verify(folder, state, row)
            if spec.get("training_method"):
                from .p7_integrity import sampling_integrity
                sampling_integrity(folder,t,row,champion)
            if spec.get("method_evidence") and i:
                if "runtime" in spec:
                    from . import paper_evidence
                    paper_evidence.verify(folder,row,spec)
                else:
                    method_evidence.verify(folder,row,spec)
            if "runtime" in spec:
                live_protocol.audit_rejection(t, row, champion, rows[:i])
            if row["promotion_status"] in ("BASELINE","PROMOTED"):
                require(bool(i)==bool(champion),"missing baseline")
                require(all(row["verification"][g]["status"]=="PASS" for g in ("G0","G1","G2","G3","G4")),
                        "incomplete promotion gates")
                copy = deepcopy(row)
                preliminary(t,copy,champion)
                decision,_ = PromotionPolicy(t).decide(copy,champion)
                require(decision==row["promotion_status"] and copy["primary_metric"]==row["primary_metric"],
                        "invalid promotion")
                confirmation(t,copy,champion,decision)
                stamps.append(integrity(folder,t,row,champion))
                if not i:
                    require(read(root/"baseline.json")==baseline(folder,row),"starting point changed")
                champion=row
        index = champion["iteration"] if champion else None
        require(state["champion"]==index and (champion or state["status"]=="FAILED"),"invalid winner")
        summary = read(folder/"campaign_summary.json")
        if spec.get("training_method"):
            require(summary["training_methods"]==[{k:r.get(k) for k in ("experiment_id","parent_method_sha256",
                    "method","method_sha256")} for r in rows], "sampling report integrity")
        require(summary["status"]==state["status"] and summary["fingerprint"]==state["campaign_hash"]
                and summary["champion"]["primary_metric"]==(champion or {}).get("primary_metric")
                and summary["champion"]["experiment_id"]==(champion or {}).get("experiment_id"),
                "campaign report drift")
        base = folder.parent
        reports = [folder/"campaign_summary.json",folder/"budget_ledger.json"]
        reports.extend(p for p in (base/"study_result.json",base/"study_reservation.json") if p.exists())
        evidence = {p.relative_to(base).as_posix():fingerprint(p) for p in reports}
        for db in sorted((base/"studies").glob("*/*/*/harness.sqlite3")):
            evidence[db.relative_to(base).as_posix()] = digest(runner.history(db.parent))
        winners[cell["id"]]=dict(index=index,history=digest(rows),champion=digest(champion),
                                 state=digest(state),lineage=digest(stamps),reports=digest(evidence))
        if "runtime" in spec:
            winners[cell["id"]].update(live_protocol.closure(folder,t,study,cfg,spec,cell,state,rows))
        if "decision" in spec:
            from . import research_trace
            require(not state["skill_snapshot"] and not state["used_studies"] and not (base/"studies").exists()
                    and not (base/"study_result.json").exists() and not (base/"study_reservation.json").exists(),
                    "unexpected P20 skill treatment")
            winners[cell["id"]]["research_trace"] = digest(research_trace.report(base, cell, rows))
        if "skill_cycle" in spec:
            from . import paired_cycle
            from .cycle_policy import verify_followup
            outcome = paired_cycle.verify(base,folder,t,study["comparison"],spec,state)
            verify_followup(rows,state)
            winners[cell["id"]]["skill_cycle"] = digest(outcome)
    return dict(version=VERSION,batch=digest(spec),winners=winners)


def sealed(root,expected):
    spec,task = runner.load(root)
    require(spec["version"]==VERSION and (root/"sealed.json").is_file(),"unsealed P7 batch")
    receipt = read(root/"sealed.json")
    require(digest(receipt)==expected and receipt==closure(root,spec,task),"seal mismatch")
    return spec,task,receipt
