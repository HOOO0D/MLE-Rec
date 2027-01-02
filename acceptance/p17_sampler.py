"""Fixed offline P7 sampler acceptance, no selection or external provider."""
from argparse import ArgumentParser
from contextlib import redirect_stdout
from dataclasses import asdict, replace
from io import StringIO
from pathlib import Path
import sys
from unittest.mock import patch

import study_runner as cli
from acceptance.p11_sources import tiny
from acceptance.p9_campaign import reply
from mle_rec import sampling as S, v15
from mle_rec.campaign import CampaignSpec
from mle_rec.diagnostics import P7_VERSION
from mle_rec.harness import Harness
from mle_rec.p7_integrity import baseline, sampling_integrity
from mle_rec.schemas import dump, fingerprint, require, write
from mle_rec.skills import digest
from mle_rec.storage import Store
from mle_rec.study_runner import ROOT, read, history, checkpoint


def fixture(base):
    public, tmp = base/"public", base/"template"
    public.mkdir()
    tmp.mkdir()
    cfg = read(v15.CONFIG)
    # 32 warm items. Alternate users also saw four shared items in their training prefix.
    lines = {key:[] for key in ("train","search","confirm")}
    for u in range(8):
        ids = [(4*u+i)%32+1 for i in range(8)]
        seen = ids[:4]+([1,2,3,4] if u in (1,3,5) else [])
        lines["train"].append(" ".join(map(str,[u,*seen])))
        for key,pos in (("search",ids[4:6]),("confirm",ids[6:])):
            lines[key].append(f"{u}\t"+ " ".join(map(str,pos))+"\t"+" ".join(map(str,seen)))
            seen.extend(pos)
    files = {}
    for key,rows in lines.items():
        files[key] = public/(key+".tsv")
        files[key].write_text("\n".join(rows)+"\n",encoding="ascii")
    protocol = dict(split="validation",split_rule=cfg["split_rule"],ranking=cfg["ranking"],k=10,
        tie_break="item_id",users=8,items=32,train_sha256=fingerprint(files["train"]),
        validation_sha256=fingerprint(files["search"]),confirmation_sha256=fingerprint(files["confirm"]),
        validation_users=8,confirmation_users=8,config_sha256=fingerprint(v15.CONFIG),
        prepare_sha256=fingerprint(ROOT/"benchmarks/recommendation/datasets/prepare.py"))
    task = replace(tiny(tmp),task_name="P17 CPU synthetic",task_type="next_rating_basket",
        campaign_id="reference",evaluation_entrypoint=str(ROOT/"benchmarks/recommendation/evaluation/evaluate.py"),
        dataset_path=str(files["train"]),validation_path=str(files["search"]),confirmation_path=str(files["confirm"]),
        mutation_mode="NUMERIC_ONLY",random_seeds=cfg["seeds"],min_seed_wins=cfg["min_seed_wins"],
        module_bindings={"bpr_mf.py:DIM":"user_embedding.embedding_dim","bpr_mf.py:INIT_STD":"init_std"},
        protocol=protocol,llm_call_budget=24,training_config=dict(cfg["training"],epochs=1,batch_size=8,
        n_items=32,n_users=8,train_file=str(files["train"])))
    write(public/"task.json",dump(asdict(task)))
    # Development-only placeholder. No final data exists for this synthetic task.
    write(public/"commitment.json",dump(dict(labels_sha256=digest("P17 synthetic, no final data"))))
    return task


def ordinary(base, task, enabled):
    task = replace(task, campaign_id="ordinary" if enabled else "legacy",max_iterations=1,
                   mutation_mode=S.VERSION if enabled else "NUMERIC_ONLY")
    config = CampaignSpec("Study Search under paired seeds.",1800,stage="OFFLINE",skill_mode="STATIC")
    pair = reply("fixed")
    if enabled:
        v15.sampling_plan(pair,0)
        pair["plan_enhanced"]["hypothesis"]["observation"]="Champion supplies paired Search metrics."
    h = Harness.initialize(base/task.campaign_id,task,config=config,replies=[pair])
    require(h.run("baseline")["status"]=="READY","ordinary baseline failed")
    if enabled:
        require(h.run("run")["status"]=="COMPLETED","ordinary failed")
    rows = history(h.root)
    if enabled:
        require(rows[1]["trials"] and rows[1]["method"]["exponent"]==1., "ordinary method failed")
        sampling_integrity(h.root,task,rows[1],rows[0])
    return [baseline(h.root,r) for r in rows]


def study(base, enabled):
    root = base/("on" if enabled else "off")
    public = base/"public"
    cell = "Active_17"
    folder = root/"arms"/cell/cell

    def invoke(*args):
        buf = StringIO()
        with patch.object(sys,"argv",["study_runner.py","--root",str(root),*map(str,args)]), redirect_stdout(buf):
            cli.main()
        print(root.name,args[0],buf.getvalue().strip()[:120],flush=True)
        return buf.getvalue().strip()

    invoke("freeze",public/"task.json","--protocol","p7-v15","--scripted","--groups","Active",
           "--seeds",17,"--rounds",2 if enabled else 1,"--commitment",public/"commitment.json",
           "--diagnostics",P7_VERSION,*(["--training-method",S.VERSION] if enabled else []))
    save = Store.save

    class Interrupt(KeyboardInterrupt):
        pass

    def interrupt(db,state,row,event,**kwargs):
        save(db,state,row,event,**kwargs)
        if row and row["iteration"]==1 and row["phase"]=="EVALUATION":
            raise Interrupt

    if enabled:
        try:
            with patch.object(Store,"save",interrupt):
                invoke("run",cell)
        except Interrupt:
            prior = history(folder)
            write(root/"interruption.json",dump(dict(calls=checkpoint(folder)["calls"],
                submission=prior[1]["submission"],attempts=digest(prior[1]["attempts"]))))
        else:
            raise AssertionError("training interruption not reached")
        invoke("run",cell,"--resume")
    else:
        invoke("run",cell)
    rows = history(folder)
    state = checkpoint(folder)
    require(state["status"]=="COMPLETED" and len(rows)==(3 if enabled else 2)
            and all(r["trials"] for r in rows),"incomplete campaign")
    if enabled:
        require(prior[0]==rows[0] and prior[1]["attempts"]==rows[1]["attempts"][:2]
                and prior[1]["submission"]==rows[1]["submission"] and
                prior[1]["llm_calls"]==rows[1]["llm_calls"][:3], "replayed submission")
        champion = rows[0]
        for i,r in enumerate(rows):
            jobs = [(j["stage"],j["seed"]) for j in r["attempts"]]
            require(len(jobs)==len(set(jobs)) and r["method"]["exponent"]==(0.,1.,-1.)[i],
                    "unexpected intervention or duplicate job")
            if i:
                view = read(folder/r["experiment_id"]/"research_context_actions.json")
                obs = r["actions"][-2]["delivered"][0]
                require(r["parent_commit"]==champion["git_commit"] and
                        view["training_contract"]["parent"]==champion["method"]
                        and view["training_contract"]["parent_sha256"]==r["parent_method_sha256"]==champion["method_sha256"]
                        and obs in r["actions"][-1]["cited"] and view["action_evidence"][obs]["status"]=="OK"
                        and sum(a["name"]=="submit" for a in r["actions"])==1, "missing lineage or citation")
                if r["promotion_status"]=="PROMOTED":
                    champion=r
        require(state["champion"]==champion["iteration"],"wrong champion")
        ref, treatment = [r["sampling_witnesses"]["42"] for r in rows[:2]]
        require(ref["initial"]==treatment["initial"] and ref["samples"]==treatment["uniform"]
                and ref["samples"]!=treatment["samples"] and ref["final"]!=treatment["final"]
                and treatment["changed"]>0 and not ref["changed"], "no computational contrast")
    else:
        require(not any("method" in r or S.FILE in r["manifest"] for r in rows),"implicit sampler")
    seal = invoke("seal")
    v15.sealed(root,seal)
    invoke("report","--output",base/(root.name+"-report"))
    try:
        invoke("run",cell,"--resume")
    except ValueError as exc:
        require("seal" in str(exc).lower(),str(exc))
    else:
        raise AssertionError("sealed run resumed")
    records = [baseline(folder,r) for r in rows]
    write(root/"records.json",dump(records))
    return records,dict(seal=seal,protocol=state["protocol_hash"],calls=state["calls"],seconds=state["seconds"],
        rows=[dict(decision=r["promotion_status"], parent=r["parent_iteration"], trials=len(r["trials"]),
                   confirm=len(r["confirmation"]), gates={k:v["status"] for k,v in r["verification"].items()},
                   method=r.get("method"),method_sha256=r.get("method_sha256"),
                   seed42=r.get("sampling_witnesses",{}).get("42")) for r in rows])


def run(base):
    base.mkdir(parents=True,exist_ok=False)
    task = fixture(base)
    write(base/"criteria.json",dump(dict(exponents=[1.,-1.],seeds=task.random_seeds,
            baseline_tolerance=0,frequency_tolerance=.01,draws=50000)))
    on,a = study(base,True)
    off,b = study(base,False)
    legacy = ordinary(base,task,False)
    direct = ordinary(base,task,True)
    require(legacy[0]==off[0]==on[0]==direct[0] and on[1]==direct[1],"control or replay mismatch")
    evidence = dict(on=a,off=b,baseline=digest(legacy[0]),ordinary_replay=digest(direct[1]),
                    source=S.source_hash(),criteria=read(base/"criteria.json"))
    write(base/"evidence.json",dump(evidence))
    print("PASS",digest(evidence))


def verify(base, pin):
    """Replay Search only from sealed tensor envelopes, using the original trusted dot model."""
    import torch
    from mle_rec.experiment.recommendation.evaluation.evaluate import measure, model_scores
    from mle_rec.experiment.recommendation.backbones.bpr_mf import BPRMF
    from mle_rec.p7_integrity import weights
    evidence = read(base/"evidence.json")
    require(digest(evidence)==pin and S.source_hash()==evidence["source"],"evidence drift")
    for name in ("on","off"):
        root = base/name
        spec, task, _ = v15.sealed(root,evidence[name]["seal"])
        cell, = spec["cells"]
        folder = root/"arms"/cell["id"]/cell["id"]
        rows = history(folder)
        report = read(base/(name+"-report")/"development.json")
        require(report["seal"]==evidence[name]["seal"] and digest(baseline(folder,rows[0]))==evidence["baseline"],
                "report or baseline drift")
        if name=="on":
            for entry,row in zip(report["campaigns"][0]["training_methods"],rows,strict=True):
                require(all(row.get(k)==v for k,v in entry.items()),"reported method drift")
        for row in rows:
            if name=="on":
                for trial in row["trials"]:
                    model = BPRMF(task.training_config)
                    model.load_state_dict(weights(folder,row,trial),strict=True)
                    model.eval()
                    with torch.inference_mode():
                        actual,_ = measure(Path(task.validation_path),task.protocol,model_scores(model))
                    require(actual==trial["metrics"],"independent Search drift")
            for job in row["attempts"]:
                req = read(Path(job["directory"])/"request.json")
                require(("sampling" in req)==(name=="on"),"dispatch drift")
                if job["stage"] in ("train","verify"):
                    require("validation_path" not in req and "protocol" not in req,"future input")
                else:
                    require("prefix_sha256" not in req, "sampler in ranking")
        print(name,"verified",len(rows),"rows",sum(len(r["trials"]) for r in rows),"trials")


if __name__=="__main__":
    parser=ArgumentParser()
    parser.add_argument("root",type=Path)
    parser.add_argument("--verify",metavar="PIN")
    args=parser.parse_args()
    if args.verify:
        verify(args.root.resolve(),args.verify)
    else:
        run(args.root.resolve())
