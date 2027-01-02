"""P6.8 paired local experiments on the exact P6.6 development sample."""
import argparse
from collections import Counter, defaultdict
import contextlib
import csv
import gc
import hashlib
import json
import math
from pathlib import Path
import platform
import random
import sys
import tempfile
import time

import numpy as np
import torch

from mle_rec.experiment.recommendation.adapter import PROJECT, BASE
from mle_rec.experiment.recommendation.training import train
from mle_rec.experiment.recommendation.datasets.amazon import DEFAULT_CSV, ROOT, digest
from calibration.audit import load, save_csv, save_json, split
from calibration.curves import materialize, measure, MostPop
from .probe import (EDGES, METHODS, PROBE_SEED, TrainProbe, Updates, grouped_norm,
                    initialize, observing, tensors_hash)

REFERENCE = PROJECT/"docs/p66/dev1500"
POINTS = (0,1,3,5,10,20,50)


def fingerprint(model):
    return tensors_hash(model.state_dict().values())


def synchronize(gpu):
    if gpu:
        torch.cuda.synchronize()


def rng_hash(gpu):
    states = [torch.get_rng_state()]
    if gpu:
        states.append(torch.cuda.get_rng_state())
    return tensors_hash(states)


def strata(folder, rows, protocols):
    counts = Counter(i for row in rows for i in row)
    groups = {}
    for stage in protocols:
        bins = defaultdict(list)
        with (folder/f"{stage}.tsv").open(encoding="ascii") as f:
            for idx,line in enumerate(f):
                u,i = map(int,line.split()[:2])
                bins["target_singleton" if counts[i]==1 else "target_repeated"].append(idx)
                shared = any(counts[x]>1 for x in rows[u])
                bins["shared_history" if shared else "unique_history"].append(idx)
        groups[stage] = bins
    return groups


def stratify(groups, previous, method, seed, epoch):
    for stage,bins in groups.items():
        ranks = np.array(previous[stage].ranks)
        for bucket,indices in bins.items():
            r = ranks[indices]
            yield dict(method=method,seed=seed,epoch=epoch,stage=stage,bucket=bucket,n=len(r),
                       ndcg=float(np.mean((r<=10)/np.log2(1+r))),hit=float(np.mean(r<=10)))


class Observer:
    def __init__(self, model, cfg, folder, protocols, probe, groups, method, seed, points):
        self.model, self.cfg, self.folder = model, cfg, folder
        self.protocols, self.probe, self.groups = protocols, probe, groups
        self.method, self.seed, self.points = method, seed, points
        self.gpu = cfg["device"]=="cuda"
        self.elapsed = self.steps = 0
        self.updates = Updates(model)
        self.previous, self.grads = {}, defaultdict(list)
        self.records = defaultdict(list)

    def backward_done(self):
        if len(self.records["epochs"])+1 in self.points:
            norms = grouped_norm(self.updates.names,[p.grad for p in self.updates.params])
            for k,v in norms.items():
                self.grads[k].append(v)

    def epoch(self, loss, start, steps, lr):
        if loss is None:
            raise ValueError("nonfinite loss")
        synchronize(self.gpu)
        self.elapsed += time.perf_counter()-start
        self.steps += steps
        epoch = len(self.records["epochs"])+1
        self.records["epochs"].append(dict(method=self.method,seed=self.seed,epoch=epoch,
            steps=steps,loss=loss,train_seconds=self.elapsed))
        if epoch in self.points:
            self.checkpoint(epoch,loss)
        return {}

    def checkpoint(self, epoch, loss):
        started = time.perf_counter()
        key = dict(method=self.method, seed=self.seed, epoch=epoch)
        train.smoke_test(self.model,self.cfg)
        with observing(self.model):
            results = list(measure(self.folder,self.protocols,self.model,self.method,self.seed,epoch,self.previous))
            self.records["validation"].extend(results)
            self.records["strata"].extend(stratify(self.groups,self.previous,self.method,self.seed,epoch))
            val_time = sum(r["eval_seconds"] for r in results)
            data, grad, hist = self.probe.evaluate(self.model)
            actual = {k:torch.stack(v).mean().item() for k,v in self.grads.items()}
            self.grads.clear()
            update, modules = self.updates.record(key,grad,actual)
            self.records["modules"].extend(modules)
            self.records["histograms"].append(dict(**key,**hist))
        synchronize(self.gpu)
        self.records["dynamics"].append(dict(**key,loss=loss,optimizer_steps=self.steps,
            train_seconds=self.elapsed,validation_seconds=val_time,
            diagnostics_seconds=time.perf_counter()-started-val_time,
            peak_mib=torch.cuda.max_memory_allocated()/2**20 if self.gpu else None,**update,**data))


def fit(folder, protocols, probe, groups, method, seed, points, device, diagnostics=True):
    gc.collect()
    random.seed(seed)
    np.random.seed(seed)
    torch.manual_seed(seed)
    gpu = device=="cuda"
    if gpu:
        torch.cuda.reset_peak_memory_stats()
    sas = method!="bpr-mf"
    path = folder/"train.tsv"
    cfg = dict(model="sasrec" if sas else "bpr-mf", modular=sas, train_file=str(path),
               n_items=protocols["search"]["items"], n_users=protocols["search"]["users"],
               device=device, max_len=50, lr=.001 if sas else .01, batch_size=128 if sas else 1024,
               epochs=max(points))
    model = train.build_model(ROOT,cfg)
    try:
        initialize(model,method,seed)
        audit = dict(method=method, seed=seed, initial=fingerprint(model),
            non_item=tensors_hash(p for name,p in model.named_parameters() if name!="item_embedding.weight"),
            initial_rng=rng_hash(gpu))
        # Hash the actual trainer inputs in order, including all sampled negatives.
        stream = hashlib.sha256()
        def on_forward(module, args):
            stream.update(tensors_hash(args).encode())
            stream.update(rng_hash(gpu).encode())
        hook = model.register_forward_pre_hook(on_forward)
        if diagnostics:
            obs = Observer(model,cfg,folder,protocols,probe,groups,method,seed,points)
            obs.checkpoint(0,None)
        else:
            obs = None
        with tempfile.TemporaryDirectory(dir=folder) as work, contextlib.chdir(work):
            train.train(model,path,cfg,seed,observer=obs)
            logs = [json.loads(x) for x in Path("epochs.jsonl").read_text().splitlines()]
        hook.remove()
        audit.update(final=fingerprint(model), final_rng=rng_hash(gpu), batch_rng_sha256=stream.hexdigest(),
                     loss_trace=[r["loss"] for r in logs])
        if not diagnostics:
            return audit, {}
        positions = 0
        for row,log in zip(obs.records["epochs"],logs,strict=True):
            positions += log["positions"]
            row.update(positions=log["positions"], cumulative_positions=positions)
        for row in obs.records["dynamics"]:
            e = row["epoch"]
            row["cumulative_positions"] = obs.records["epochs"][e-1]["cumulative_positions"] if e else 0
        return audit, obs.records
    finally:
        sys.path.pop(0)


def check_stream(audit, reference):
    for k in ("non_item","initial_rng","final_rng","batch_rng_sha256"):
        if audit[k]!=reference[k]:
            raise ValueError(f"unpaired stream or initialization: {k}")


def verify_data(part, meta, folder, protocols, expected):
    if (meta["csv_sha256"]!=expected["csv_sha256"] or part.info["selection_sha256"]!=expected["selection_sha256"]
            or digest(folder/"train.tsv")!=expected["train_sha256"] or protocols!=expected["protocols"]):
        raise ValueError("P6.6 development fingerprint mismatch")


def controls(part, folder, protocols, groups, seeds, records):
    sys.path.insert(0,str(ROOT))
    try:
        for name,seed in [("mostpop",None)]+[("random",s) for s in seeds]:
            prev = {}
            model = MostPop(part).eval() if name=="mostpop" else None
            records["validation"].extend(measure(folder,protocols,model,name,seed,0,prev))
            records["strata"].extend(stratify(groups,prev,name,seed,0))
    finally:
        sys.path.pop(0)


def write_table(path, rows):
    keys = dict.fromkeys(k for r in rows for k in r)
    for row in rows:
        if any(isinstance(v,float) and not math.isfinite(v) for v in row.values()):
            raise ValueError(f"nonfinite {path.name}")
    save_csv(path,[{k:r.get(k) for k in keys} for r in rows])


def run(src, out, device, mode, methods):
    started = time.perf_counter()
    expected = json.loads((REFERENCE/"manifest.json").read_text())
    seeds = [42] if mode=="smoke" else expected["seeds"]
    points = POINTS[:3] if mode=="smoke" else POINTS
    out.mkdir(parents=True,exist_ok=False)
    groups, histories, meta, _, _ = load(src,expected["sampling_seed"],expected["selected"])
    part = split(groups["dev"],histories)
    records = defaultdict(list)
    checks = []
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp).resolve()
        protocols = materialize(part,folder)
        verify_data(part,meta,folder,protocols,expected)
        # No subsequent model or probe operation needs any raw held-back item.
        del histories, groups
        part.rows.clear()
        probe = TrainProbe(part.train,len(part.vocab),50)
        buckets = strata(folder,part.train,protocols)
        controls(part,folder,protocols,buckets,seeds,records)
        for seed in seeds:
            reference = None
            for method in methods:
                args = (folder,protocols,probe,buckets,method,seed,points,device)
                audit, data = fit(*args)
                if method!="bpr-mf":
                    if reference is None:
                        reference = audit
                    check_stream(audit,reference)
                if mode=="smoke":
                    off, _ = fit(*args,diagnostics=False)
                    check_stream(audit,off)
                    audit["without_probe_final"] = off["final"]
                    audit["paired_exact"] = audit["final"]==off["final"] and audit["loss_trace"]==off["loss_trace"]
                    if not audit["paired_exact"]:
                        raise ValueError(f"probe changed training for {method}")
                audit.pop("loss_trace")
                checks.append(audit)
                for table,values in data.items():
                    records[table].extend(values)
                print(seed,method,"steps",data["dynamics"][-1]["optimizer_steps"],
                      "seconds",round(data["dynamics"][-1]["train_seconds"],2),flush=True)
    save_json(out/"histograms.json",dict(inner_edges=EDGES.tolist(),rows=records.pop("histograms")))
    for table, rows in records.items():
        write_table(out/f"{table}.csv",rows)
    files = [*BASE.rglob("*.py"), *(PROJECT/"calibration").glob("*.py"),
             Path(__file__),Path(__file__).with_name("probe.py")]
    save_json(out/"manifest.json",dict(mode=mode,device=device,python=platform.python_version(),
        torch=torch.__version__,numpy=np.__version__,cuda=torch.version.cuda,
        gpu=torch.cuda.get_device_name() if device=="cuda" else None,**meta,**part.info,
        protocols=protocols,train_sha256=expected["train_sha256"],probe_seed=PROBE_SEED,
        probe_sha256=probe.sha256,points=points,seeds=seeds,methods=methods,checks=checks,
        elapsed_seconds=time.perf_counter()-started,
        source={p.resolve().relative_to(PROJECT).as_posix():digest(p) for p in files}))


if __name__=="__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--csv",type=Path,default=DEFAULT_CSV)
    p.add_argument("--out",type=Path,required=True)
    p.add_argument("--device",choices=("cpu","cuda"),default="cpu")
    p.add_argument("--mode",choices=("smoke","matrix"),required=True)
    p.add_argument("--methods",nargs="+",choices=METHODS,required=True)
    a = p.parse_args()
    if len(set(a.methods))!=len(a.methods):
        p.error("duplicate methods")
    if a.device=="cuda" and not torch.cuda.is_available():
        p.error("CUDA unavailable")
    run(a.csv,a.out,a.device,a.mode,a.methods)
