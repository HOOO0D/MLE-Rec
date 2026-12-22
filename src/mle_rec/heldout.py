"""Trusted post-search ranking only. The prediction worker has no label file in its request."""
from __future__ import annotations

from filelock import FileLock
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time

from .execution import HiddenOrder, trusted
from .schemas import dump, fingerprint, require, write
from .skills import digest
from .study_runner import directory, history, load, read


def score(task, row, trial, labels, count):
    import torch
    config=dict(task.training_config)
    config.pop("train_file",None)
    ck=Path(trial["checkpoint"])
    require(fingerprint(ck)==trial["checkpoint_hash"],"checkpoint changed")
    source=Path(row["source"])
    require({p.relative_to(source).as_posix():fingerprint(p) for p in source.rglob("*") if p.is_file()}
            == row["manifest"],"source changed")
    with tempfile.TemporaryDirectory() as tmp:
        folder=Path(tmp)
        features=folder/"features"
        order=HiddenOrder(labels,features,config["max_len"])
        request=dict(stage="predict",seed=trial["seed"],config=config,checkpoint=str(ck),
            architecture=True,reference=False,adapter="torch",source=str(source),
            entry=task.evaluation_entrypoint,features=str(features))
        write(folder/"request.json",dump(request))
        env={k:v for k,v in os.environ.items() if k.upper() in
             ("PATH","SYSTEMROOT","SYSTEMDRIVE","WINDIR","TEMP","TMP","CUDA_VISIBLE_DEVICES")}
        env.update(OMP_NUM_THREADS="1",MKL_NUM_THREADS="1",OPENBLAS_NUM_THREADS="1")
        subprocess.run([sys.executable,"-I","-B",str(Path(__file__).with_name("worker.py").resolve())],
                       env=env,cwd=folder,check=True,timeout=task.experiment_timeout)
        order.read(folder/"scores.bin",count)
        protocol=dict(task.protocol,validation_users=count)
        with torch.inference_mode():
            metrics=trusted(Path(task.evaluation_entrypoint)).evaluate(None,labels,protocol,
                                trial["seed"],predictions=order,persist=False)
        require(order.offset==count,"incomplete scoring")
        return dict(seed=trial["seed"],metrics=metrics)


def evaluate_closed(root: Path, vault: Path, *, authorize_gpu=False):
    with FileLock(root/".batch.lock",timeout=0):
        spec,task=load(root)
        require(spec["version"]!="p7-v15","use independent P7 evaluator")
        require((root/"sealed.json").is_file() and spec["hidden"],"search has not been sealed")
        seal=read(root/"sealed.json")
        require(seal["batch"]==digest(spec) and set(seal["winners"])=={c["id"] for c in spec["cells"]},
                "incomplete freeze")
        require(task.training_config["device"]=="cpu" or authorize_gpu,"GPU authorization required")
        require(fingerprint(vault/"manifest.json")==spec["hidden"]["manifest"],"hidden manifest changed")
        final=read(vault/"manifest.json")["final"]
        labels=vault/"labels.tsv"
        require(fingerprint(labels)==final["sha256"],"hidden split changed")
        frozen={}
        for cell in spec["cells"]:
            name=cell["id"]
            stamp=seal["winners"][name]
            rows=history(directory(root,cell)/name)
            require(digest(rows)==stamp["history"],"sealed history changed")
            row=rows[stamp["index"]] if stamp["index"] is not None else None
            require(digest(row)==stamp["champion"],"winner changed")
            frozen[name]=row
        dest=vault/"outcomes"/digest(spec)
        dest.mkdir(parents=True,exist_ok=False)
        results={}
        for name,row in frozen.items():
            if row is None:
                results[name]=None
                continue
            start=time.monotonic()
            require([t["seed"] for t in row["trials"]]==task.random_seeds,"missing seed")
            measurements=[score(task,row,t,labels,final["count"]) for t in row["trials"]]
            results[name]=dict(trials=measurements,seconds=time.monotonic()-start,version=row["git_commit"])
        require(fingerprint(labels)==final["sha256"],"hidden split changed")
        write(dest/"results.json",dump(dict(seal=digest(seal),results=results)))
        return dest/"results.json"
