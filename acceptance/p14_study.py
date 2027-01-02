"""Synthetic P7 command acceptance. The private fixture is outside the development tree."""
from argparse import ArgumentParser
from dataclasses import asdict, replace
from pathlib import Path
import os
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT),str(ROOT/"src")]
from acceptance.p11_sources import tiny
from acceptance.p13_actions import fixed_corpus
from mle_rec.experiment.recommendation.datasets.prepare import CONFIG, materialize
from mle_rec import study_runner as runner
from mle_rec.p7_integrity import baseline
from mle_rec.schemas import dump, fingerprint, require, write
from mle_rec.skills import digest


def fixture(base):
    public,vault = base/"public",base/"synthetic-private"
    public.mkdir(parents=True)
    vault.mkdir()
    cfg = runner.read(CONFIG)
    rows = []
    for u in range(8):
        ids = [(4*u+i)%32+1 for i in range(10)]
        rows.append([ids[:4],ids[4:6],ids[6:8],ids[8:]])
    splits = materialize(rows,public,vault,dict(users=8,items=32),10)
    train = public/"train.tsv"
    protocol = dict(split="validation",split_rule=cfg["split_rule"],ranking=cfg["ranking"],k=10,
        tie_break="item_id",users=8,items=32,train_sha256=fingerprint(train),
        validation_sha256=splits["search"]["sha256"],confirmation_sha256=splits["confirm"]["sha256"],
        validation_users=8,confirmation_users=8,config_sha256=fingerprint(CONFIG),
        prepare_sha256=fingerprint(ROOT/"benchmarks/recommendation/datasets/prepare.py"))
    tmp = base/"template"
    tmp.mkdir()
    task = replace(tiny(tmp),task_name="P14 synthetic",task_type="next_rating_basket",
        campaign_id="reference",evaluation_entrypoint=str(ROOT/"benchmarks/recommendation/evaluation/evaluate.py"),
        dataset_path=str(train),validation_path=str(public/"search.tsv"),confirmation_path=str(public/"confirm.tsv"),
        mutation_mode="NUMERIC_ONLY",random_seeds=cfg["seeds"],min_seed_wins=cfg["min_seed_wins"],
        module_bindings={"bpr_mf.py:DIM":"user_embedding.embedding_dim","bpr_mf.py:INIT_STD":"init_std"},
        protocol=protocol,llm_call_budget=24,training_config=dict(cfg["training"],epochs=1,batch_size=8,
        n_items=32,n_users=8,train_file=str(train)))
    write(public/"task.json",dump(asdict(task)))
    write(public/"commitment.json",dump(runner.read(vault/"commitment.json")))
    write(public/"corpus.json",dump(fixed_corpus()))
    return task


def run(base,chain=False,bge=False):
    from acceptance.p9_campaign import reply
    from mle_rec.campaign import CampaignSpec
    from mle_rec.harness import Harness
    base.mkdir(parents=True,exist_ok=False)
    root = base/"batch"
    task = fixture(base)
    public = base/"public"
    vault = base/"synthetic-private"
    log = []
    env = {k:v for k,v in os.environ.items() if not k.startswith(("MLE_REC_","PYTHONPATH"))}
    env.update(CUDA_VISIBLE_DEVICES="-1",OMP_NUM_THREADS="1",PYTHONIOENCODING="utf-8")
    def cli(*args,fail=None,final=False):
        script = "p7_final.py" if final else "study_runner.py"
        command = [sys.executable,"-B",str(ROOT/script),"--root",str(root),*map(str,args)]
        p = subprocess.run(command,cwd=ROOT,env=env,text=True,encoding="utf-8",capture_output=True,timeout=1800)
        log.append(dict(entry=script,command=str(args[0]),exit=p.returncode,expected=fail))
        write(base/"commands.json",dump(log))
        print(script,args[0],p.returncode,p.stdout.strip()[:120],flush=True)
        require((p.returncode!=0 and fail in p.stderr) if fail else p.returncode==0,p.stderr[-1800:])
        return p.stdout.strip()
    cli("--help")
    require(not bge or chain,"--bge requires --chain")
    groups = ["IntegrationBGE" if bge else "Integration"] if chain else ["Random","Agent","Memory","Generated"]
    cli("freeze",public/"task.json","--protocol","p7-v15","--scripted","--groups",*groups,
        "--seeds","17","--rounds",3 if chain else 1,"--commitment",public/"commitment.json",
        *(["--corpus",public/"corpus.json"] if chain else []))
    spec,_ = runner.load(root)
    cli("--vault",vault,"--seal","bad",final=True,fail="unsealed")
    cells = [c["id"] for c in spec["cells"]]
    cli("run",cells[0],"--baseline-only")
    require(runner.checkpoint(root/"arms"/cells[0]/cells[0])["status"]=="READY","baseline not ready")
    cli("run",cells[0],"--resume")
    for cell in cells[1:]:
        cli("run",cell)
    receipt = cli("seal")
    cli("run",cells[0],"--resume",fail="batch sealed")
    cli("final","--vault",vault,fail="independent p7_final.py")
    cli("report","--output",base/"report")
    cli("report","--output",base/"invalid","--outcomes",base/"forbidden",fail="development report only")
    cli("--vault",vault,"--seal","wrong",final=True,fail="seal mismatch")
    wrong = base/"wrong-private"
    wrong.mkdir()
    write(wrong/"commitment.json",dump(spec["commitment"]))
    write(wrong/"labels.tsv","0\t5 6\t1 2\n")
    cli("--vault",wrong,"--seal",receipt,final=True,fail="unbound labels")
    cli("--vault",vault,"--seal",receipt,final=True)
    cli("--vault",vault,"--seal",receipt,final=True,fail="already reserved")
    duplicate = base/"copied-private"
    duplicate.mkdir()
    for name in ("commitment.json","labels.tsv"):
        (duplicate/name).write_bytes((vault/name).read_bytes())
    cli("--vault",duplicate,"--seal",receipt,final=True,fail="already reserved")
    require(not (duplicate/("outcome-"+digest(spec))).exists(),"duplicate output")
    result = runner.read(vault/("outcome-"+digest(spec))/"results.json")
    require(result["sha256"]==digest(result["payload"]) and result["payload"]["seal"]==receipt
            and set(result["payload"]["results"])==set(cells),"output binding")
    summary = runner.read(base/"report/development.json")
    require(all(row["final_test"] is None and row["final_seconds"] is None
                for row in summary["campaigns"]),"private result in development report")
    require(len(summary["pairs"])==(0 if chain else 3),"pair missing")
    for cell in cells:
        folder = root/"arms"/cell/cell
        rows = runner.history(folder)[1:]
        if not chain:
            fixed = cell.split("_")[0]!="Generated"
            require(bool(rows[0]["injection"]["legal_changes"])==fixed
                    and not rows[0].get("actions") and not rows[0].get("literature")
                    and not rows[0].get("skill_event") and rows[0]["retrievals"][0]["mode"]==
                    ("off" if cell.startswith(("Agent_","Random_")) else "legacy"),"ablation leak")
        require(len(rows)==(3 if chain else 1) and all(r["trials"] and r.get("structured_reflection")
                and all(r["verification"][g]["status"]=="PASS" for g in ("G0","G1","G2")) for r in rows),
                "missing gate or training")
        if chain:
            if bge:
                require(all(r["retrievals"][0]["mode"]=="hybrid" for r in rows) and
                        any(r["retrievals"][0].get("encoded") for r in rows),"missing real encoder trace")
            require(rows[0].get("score_spec") and all(r["submission"] and r.get("source_link") and
                    [s["name"] for s in r["actions"]]==["memory","search","read","submit"] for r in rows)
                    and rows[-1].get("skill_event"),"P9-P13 integration incomplete")
    if not chain:
        ref = Harness.initialize(base/"original",task,config=CampaignSpec("Original baseline",1200,
                                 skill_mode="STATIC"),replies=[reply("fixed")])
        require(ref.run("baseline")["status"]=="READY","reference failed")
        original = baseline(ref.root,runner.history(ref.root)[0])
        require(original==runner.read(root/"baseline.json"),"unmodified P7 drift")
    write(base/"verified.json",dump(dict(cells=cells,seal=receipt,baseline=digest(runner.read(root/"baseline.json")),
        paired_comparisons=len(summary["pairs"]),reference_checked=not chain,commands=len(log),
        negative=sum(x["exit"]!=0 for x in log),report=fingerprint(base/"report/development.json"))))


if __name__=="__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--root",type=Path,required=True)
    parser.add_argument("--chain",action="store_true")
    parser.add_argument("--bge",action="store_true")
    args = parser.parse_args()
    run(args.root.resolve(),args.chain,args.bge)
