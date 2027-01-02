"""Check and summarize the complete P6.8 matrix without reopening the dataset."""
import argparse
import csv
import json
import math
from pathlib import Path
from statistics import mean, stdev

import numpy as np

from calibration.audit import save_csv, save_json
from calibration.reliability import random_reference
from mle_rec.experiment.recommendation.datasets.amazon import digest
from .probe import METHODS
from .run import POINTS, REFERENCE, check_stream

COLORS = dict(zip(METHODS,["#293b56","#207dbe","#d4581c","#8470bc","#008478","#a6306c"]))
NDCG = "NDCG@10"


def read(path):
    with path.open(encoding="utf-8") as f:
        return list(csv.DictReader(f))


def key(r):
    return r["method"],int(r["seed"] or -1),int(r["epoch"])


def check(src):
    m = json.loads((src/"manifest.json").read_text())
    hist = json.loads((src/"histograms.json").read_text())
    seeds = m["seeds"]
    if set(m["methods"])!=set(METHODS) or seeds!=list(range(42,47)) or m["points"]!=list(POINTS):
        raise ValueError("expected the full paired matrix")
    checks = {(r["method"],r["seed"]):r for r in m["checks"]}
    for seed in seeds:
        for method in METHODS[:-1]:
            check_stream(checks[method,seed],checks["I0",seed])
    dy, val, epochs, modules, strata = [read(src/(t+".csv")) for t in
                                        ("dynamics","validation","epochs","modules","strata")]
    for table in (dy,val,epochs,modules,strata):
        for r in table:
            for k,v in r.items():
                if k not in ("method","module","bucket","stage") and v and not math.isfinite(float(v)):
                    raise ValueError("nonfinite "+k)
    expected = {(method,s,e) for method in METHODS for s in seeds for e in POINTS}
    for table in (dy,hist["rows"]):
        if len(table)!=len(expected) or set(map(key,table))!=expected:
            raise ValueError("missing or duplicate checkpoints")
    if any(sum(r[k])!=m["eligible"] for r in hist["rows"] for k in ("positive","negative")):
        raise ValueError("incomplete logit distribution")
    if len(modules)!=35*(5*6+2) or len(strata)!=4*len(val):
        raise ValueError("missing module or stratum")
    for row in dy:
        method,s,e = key(row)
        if int(row["optimizer_steps"])!=e*(9 if method=="bpr-mf" else 12):
            raise ValueError("optimizer step mismatch")
    observed = {(*key(r),r["stage"]):r for r in val}
    if len(epochs)!=1500 or len(observed)!=len(val) or len(val)!=432:
        raise ValueError("incomplete training or validation")
    diffs = []
    for old in read(REFERENCE/"measurements.csv"):
        if old["method"]=="weak_position":
            continue
        method,s,e = key(old)
        row = observed["I0" if method=="sasrec" else method,s,e,old["stage"]]
        diffs.append(max(abs(float(old[k])-float(row[k])) for k in (NDCG,"Hit@10")))
    return m,hist,dy,observed,epochs,modules,strata,dict(p66_rows=len(diffs),max_metric_error=max(diffs),
        checks=len(checks),seed_streams_matched=True,inputs={p.name:digest(p) for p in sorted(src.iterdir()) if p.is_file()})


def summary(m, val):
    rows = []
    seeds = m["seeds"]
    for stage in m["protocols"]:
        pop = float(val["mostpop",-1,0,stage][NDCG])
        mu = random_reference(m["protocols"][stage]["validation_users"])[NDCG]
        for method in METHODS:
            for epoch in POINTS:
                def scores(name,e):
                    return np.array([float(val[name,s,e,stage][NDCG]) for s in seeds])
                x = scores(method,epoch)
                delta = x-scores("I0",epoch)
                gain = x-scores(method,0)
                rows.append(dict(method=method,epoch=epoch,stage=stage,n=len(x),mean=x.mean(),sd=x.std(ddof=1),
                    minimum=x.min(),maximum=x.max(),wins_random=int(sum(x>mu)),wins_pop=int(sum(x>pop)),
                    mean_delta_i0=delta.mean(),sd_delta_i0=delta.std(ddof=1),wins_i0=int(sum(delta>0)),
                    mean_gain_from_start=gain.mean(),wins_from_start=int(sum(gain>0))))
    return rows


def summarize_strata(strata):
    groups = {}
    for row in strata:
        key = tuple(row[k] for k in ("method","stage","epoch","bucket","n"))
        groups.setdefault(key,[]).append(float(row["ndcg"]))
    for (method,stage,epoch,bucket,n),values in groups.items():
        yield dict(method=method,stage=stage,epoch=epoch,bucket=bucket,users=n,
                   ndcg=mean(values),sd=stdev(values) if len(values)>1 else None)


def panels(title, subtitle, shape=(2,2)):
    from matplotlib import pyplot as plt
    fig, ax = plt.subplots(*shape,figsize=(13,8.5))
    fig.subplots_adjust(top=.81,hspace=.43,wspace=.25,left=.08,right=.97,bottom=.07)
    fig.text(.055,.938,title,color="#162f4b",fontsize=20,weight="bold")
    fig.text(.055,.89,subtitle,color="#485b71",fontsize=11)
    for a in ax.flat:
        a.spines[:].set_visible(False)
        a.grid(axis="y",color="#d8e3eb",lw=.8)
        a.tick_params(length=0,pad=5,colors="#44556a")
        a.set_axisbelow(True)
    return fig,ax.flatten()


def line(ax, table, field, epochs, title, methods=METHODS):
    ax.set_title(title,loc="left",fontweight="bold",fontsize=11)
    for method in methods:
        group = [r for r in table if r["method"]==method]
        points = [mean(float(r[field]) for r in group if int(r["epoch"])==e) for e in epochs]
        ax.plot(range(len(epochs)),points,color=COLORS[method],label=method,lw=2,
                marker="o" if len(epochs)<10 else None,ms=4)
    ticks = [0,9,19,29,39,49] if len(epochs)==50 else range(len(epochs))
    ax.set_xticks(ticks,[epochs[i] for i in ticks])


def plot(out, hist, dy, val, epochs, modules):
    import matplotlib
    matplotlib.use("Agg")
    from matplotlib import pyplot as plt
    def save(fig, ax, name, n=6):
        fig.legend(*ax.get_legend_handles_labels(),loc="upper center",bbox_to_anchor=(.5,.878),
                   ncol=n,frameon=False,fontsize=10)
        fig.savefig(out/f"{name}.png",dpi=135)
        plt.close(fig)

    fig,ax = panels("Fitting training pairs vs ranking unseen targets",
        "Five-seed means   /   epoch on x-axis   /   spaced by checkpoint except loss   /   training probe is in-sample")
    line(ax[0],epochs,"loss",list(range(1,51)),"Online loss  ·  SASRec BCE and BPR pair loss")
    line(ax[1],dy,"probe_ndcg",POINTS,"Train probe  ·  NDCG@10")
    for a,stage in zip(ax[2:],("search","confirmation")):
        line(a,[r for r in val.values() if r["stage"]==stage],NDCG,POINTS,stage.title()+"  ·  NDCG@10")
        pop = float(val["mostpop",-1,0,stage][NDCG])
        a.axhline(pop,color="#566575",ls="--",lw=1.2)
        a.text(0,pop+.003,f"MostPop {pop:.3f}",fontsize=9)
        a.axhline(.044985736,color="#999",ls=":",lw=1.5)
        a.set_ylim(0,max(a.get_ylim()[1],pop+.024))
    save(fig,ax[0],"learning")

    fig,ax = panels("How the score distributions separate",
        "Train probe   /   pooled over five seeds   /   share per bin   /   common asinh axis expands the area around zero",
        (2,3))
    x = np.linspace(-8.05,8.05,len(hist["inner_edges"])+1)
    for a,method in zip(ax,METHODS):
        for epoch,style in ((0,"--"),(50,"-")):
            for kind,c in (("positive","#087e78"),("negative","#c65423")):
                counts = np.sum([r[kind] for r in hist["rows"] if r["method"]==method and r["epoch"]==epoch],axis=0)
                a.plot(x,counts/counts.sum(),color=c,ls=style,lw=1.7,label=f"{kind}  E{epoch}")
        ticks = np.array([-20,-2,-.2,0,.2,2,20])
        a.set_xticks(np.arcsinh(ticks/.03),[f"{t:g}" for t in ticks])
        a.set_title(method,loc="left",weight="bold")
    save(fig,ax[0],"logits",4)

    fig,ax = panels("Gradient scale and displacement from initialization",
        "Five-seed means   /   epoch on x-axis   /   gradient norm on the same 128 training pairs   /   log y-axes")
    for i,(module,label) in enumerate([("item_embedding","Item table"),("attention","Attention")]):
        group = [r for r in modules if r["module"]==module]
        methods = METHODS if not i else METHODS[:-1]
        line(ax[i],group,"probe_gradient",POINTS,label+"  ·  probe gradient L2",methods)
        line(ax[i+2],group,"relative_update",POINTS[1:],label+"  ·  relative displacement",methods)
    for a in ax:
        a.set_yscale("log")
    save(fig,ax[0],"updates")


def generate(src,out):
    m,hist,dy,val,epochs,modules,strata,checks = check(src)
    out.mkdir(parents=True,exist_ok=False)
    save_csv(out/"summary.csv",summary(m,val))
    save_csv(out/"strata_summary.csv",list(summarize_strata(strata)))
    save_json(out/"checks.json",checks)
    plot(out,hist,dy,val,epochs,modules)


if __name__=="__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("src",type=Path)
    p.add_argument("out",type=Path)
    a = p.parse_args()
    generate(a.src,a.out)
