"""Sampled temporal research benchmark. Keep the historical prepare.py untouched."""
from __future__ import annotations

import argparse
import csv
import json
import random
from pathlib import Path

import yaml

from ..adapter import TRAIN, SAMPLED
from .amazon import DEFAULT_CSV, MODELS, NEGATIVES, ROOT, SPLIT_SEED, digest, negatives

VERSION = "amazon-user-time-distinct-4way-v1"


def sequences(path: Path, limit: int):
    events = {}
    with path.open(encoding="utf-8-sig",newline="") as f:
        for row in csv.DictReader(f):
            user, item = row["user_id"], row["parent_asin"]
            if limit and len(events)>=limit and user not in events:
                continue
            if not user or not item:
                raise ValueError("missing identifier")
            events.setdefault(user, []).append((int(row["timestamp"]),item))
    histories, excluded, ties = [], 0, 0
    for values in events.values():
        first = {}
        for timestamp,item in sorted(values,key=lambda x:x[0]):
            first.setdefault(item,timestamp)
        if len(first)<5:
            excluded += 1
            continue
        dates=list(first.values())
        if any(dates[k]==dates[k-1] for k in (-3,-2,-1)):
            ties += 1
            continue
        histories.append(list(first))
    return histories, dict(scanned_users=len(events),short_history=excluded,boundary_ties=ties)


def prepare(path: Path, public: Path, vault: Path, model="sasrec", users=1500, epochs=1,
            device="cpu", level="L1") -> Path:
    public,vault=public.resolve(),vault.resolve()
    if public.is_relative_to(vault) or vault.is_relative_to(public):
        raise ValueError("separate private directory required")
    if level not in ("L0","L1") or (model!="sasrec" and level!="L0") or users<0 or epochs<1:
        raise ValueError("invalid benchmark options")
    sha=digest(path)
    rows,audit=sequences(path,users)
    vocab={}
    for row in rows:
        for item in row[:-3]:
            vocab.setdefault(item,len(vocab)+1)
    n=len(vocab)
    if n<NEGATIVES+3:
        raise ValueError("insufficient training vocabulary")
    public.mkdir(exist_ok=False,parents=True)
    vault.mkdir(exist_ok=False,parents=True,mode=0o700)
    with (public/"train.tsv").open("x",encoding="ascii",newline="") as f:
        for uid,row in enumerate(rows):
            print(uid,*(vocab[i] for i in row[:-3]),sep="\t",file=f)
    populations=[]
    for j, dest in enumerate((public/"validation.tsv",public/"confirmation.tsv",vault/"labels.tsv")):
        rng=random.Random(SPLIT_SEED+j)
        valid=cold=sparse=0
        with dest.open("x",encoding="ascii",newline="") as stream:
            for uid,row in enumerate(rows):
                cut=len(row)-3+j
                target=vocab.get(row[cut])
                if target is None:
                    cold+=1
                    continue
                prefix=[vocab[i] for i in row[:cut] if i in vocab]
                excluded={*prefix,target}
                if n-len(excluded)<NEGATIVES:
                    sparse+=1
                    continue
                # Never use future positives to filter candidates at an earlier time.
                print(uid,target,*negatives(n,excluded,rng),*prefix,sep="\t",file=stream)
                valid+=1
        if not valid:
            raise ValueError("no warm users in a split")
        populations.append(dict(count=valid,cold=cold,sparse=sparse,sha256=digest(dest)))
    if digest(path)!=sha:
        raise ValueError("dataset changed")
    search,confirm,final=populations
    protocol=dict(split="validation",ranking="fixed_unique_train_catalog",k=10,negatives=NEGATIVES,
        sampling_seed=SPLIT_SEED,tie_break="item_id",split_rule=VERSION,users=len(rows),items=n,
        train_events=sum(len(r)-3 for r in rows),csv_sha256=sha,train_sha256=digest(public/"train.tsv"),
        validation_users=search["count"],validation_sha256=search["sha256"],
        cold_targets=search["cold"],insufficient_negatives=search["sparse"],
        confirmation_users=confirm["count"],confirmation_sha256=confirm["sha256"],
        confirmation_seed=SPLIT_SEED+1,prepare_sha256=digest(Path(__file__)))
    label,source,bindings=MODELS[model]
    task=dict(campaign_id="research",task_name="Amazon next item",task_type="next_item",
        dataset_name=path.stem+"-"+sha[:12],backbone_name=label,adapter="torch",
        provider="openai_compatible",dataset_path="train.tsv",validation_path="validation.tsv",
        confirmation_path="confirmation.tsv",source_dir=str(ROOT),train_entrypoint=str(TRAIN),
        evaluation_entrypoint=str(SAMPLED),primary_metric="NDCG@10",secondary_metrics=["Hit@10"],
        metric_direction="maximize",random_seeds=[42,43],min_delta=.001,min_seed_wins=2,
        max_iterations=10,experiment_timeout=300,llm_call_budget=30,max_repairs=1,
        gpu_budget=dict(campaign_seconds=3600,experiment_seconds=900),minimum_job_seconds=3,
        peak_gpu_limit_mb=6144,max_parameters=50000000,allowed_modifications={source:list(bindings)},
        protected_files=["amazon.py"],module_bindings={source+":"+k:v for k,v in bindings.items()},
        verification_loss="bce_logits",collect_diagnostics=True,context_mode="ENHANCED_CONTEXT",
        training_config=dict(model=model,n_users=len(rows),n_items=n,train_file=str(public/"train.tsv"),
            max_len=50,device=device,epochs=epochs,batch_size=128 if model=="sasrec" else 1024,
            lr=.001 if model=="sasrec" else .01),protocol=protocol)
    if level=="L1":
        task.update(mutation_mode="CONTROLLED_CODE_EVOLUTION",mutation_policy=dict(level="L1"))
        task["protected_files"].append("modular.py")
        task["training_config"]["modular"]=True
    (vault/"manifest.json").write_text(json.dumps(dict(version=VERSION,dataset=sha,
        sampling_seed=SPLIT_SEED+2,final=final,search=search,confirmation=confirm,
        train=protocol["train_sha256"],**audit),indent=2),encoding="utf-8")
    dest=public/"task.yaml"
    dest.write_text(yaml.safe_dump(task,sort_keys=False),encoding="utf-8")
    return dest


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--csv",type=Path,default=DEFAULT_CSV)
    p.add_argument("--public",required=True,type=Path)
    p.add_argument("--vault",required=True,type=Path)
    p.add_argument("--model",choices=MODELS,default="sasrec")
    p.add_argument("--users",type=int,default=1500)
    p.add_argument("--epochs",type=int,default=1)
    p.add_argument("--device",choices=["cpu","cuda"],default="cpu")
    p.add_argument("--level",choices=["L0","L1"],default="L1")
    a=p.parse_args()
    print(prepare(a.csv,a.public,a.vault,a.model,a.users,a.epochs,a.device,a.level))
