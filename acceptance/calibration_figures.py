"""Plot P6.6 aggregate evidence without reading the source dataset."""
import argparse
import csv
import json
from pathlib import Path
from statistics import mean, stdev

import matplotlib
matplotlib.use("Agg")
from matplotlib import pyplot as plt
from matplotlib.ticker import PercentFormatter

BLUE, TEAL, ORANGE, GRAY = "#215796", "#087e78", "#bd4b24", "#596b83"


def read(path):
    with path.open(encoding="utf-8") as f:
        return list(csv.DictReader(f))


def panels(title, subtitle):
    fig, axes = plt.subplots(1, 2, figsize=(12, 4.8))
    fig.subplots_adjust(left=.07, right=.975, wspace=.23, bottom=.15, top=.73)
    fig.text(.045, .895, title, fontsize=18, weight="bold", color="#142e49")
    fig.text(.045, .826, subtitle, fontsize=11, color=GRAY)
    for ax in axes:
        ax.spines[:].set_visible(False)
        ax.tick_params(length=0, pad=6, colors=GRAY)
        ax.grid(axis="y", color="#e0e6ec")
        ax.set_axisbelow(True)
        ax.margins(x=.06)
    return fig, axes


def coverage(folder):
    rows = read(folder/"coverage.csv")
    sizes = sorted({int(r["selected"]) for r in rows if r["protocol"]=="dev"})
    fig, (a,b) = panels("How many users can the benchmark score?",
        "Warm target and 100 available negatives   /   Amazon Sports and Outdoors   /   selected users on x-axis")
    for proto, stage, label, color in [("legacy","search","First N · search",GRAY),
            ("dev","search","Dev · search",BLUE), ("dev","confirmation","Dev · confirm",TEAL),
            ("dev","final_coverage_only","Dev · last target",ORANGE)]:
        series = {int(r["selected"]):float(r["coverage"]) for r in rows if
                  (r["protocol"],r["stage"],r["axis"]) == (proto,stage,"all")}
        if series:
            a.plot([x for x,n in enumerate(sizes) if n in series], [series[n] for n in sizes if n in series],
                   "o--" if proto=="legacy" else "o-", color=color, label=label, lw=2)
    for idx, (bucket, color) in enumerate(zip(["1-10","11-50","51+"], [ORANGE,TEAL,BLUE])):
        series = {int(r["selected"]):float(r["coverage"]) for r in rows if
                  (r["protocol"],r["stage"],r["axis"],r["bucket"]) == ("dev","search","raw_frequency",bucket)}
        b.bar([x+.24*(idx-1) for x in range(len(sizes))], [series.get(n,float("nan")) for n in sizes],
              color=color, width=.22, label=bucket)
    for ax, title in ((a, "Coverage by split"), (b, "Dev search by raw item frequency")):
        ax.set_title(title, loc="left", pad=12)
        ax.set_xticks(range(len(sizes)), [f"{n:,}" for n in sizes])
        ax.set_ylim(0,1.25)
        ax.set_yticks([0,.25,.5,.75,1])
        ax.yaxis.set_major_formatter(PercentFormatter(1))
        ax.legend(frameon=False, ncol=2 if ax is a else 3, loc="upper left", fontsize=9)
    return fig


def curves(folder):
    rows = read(folder/"measurements.csv")
    meta = json.loads((folder/"manifest.json").read_text())
    epochs, seeds = meta["epochs"], meta["seeds"]
    fig, (a,b) = panels("Training loss and ranking tell different stories",
        f"Dev search   /   {meta['selected']:,} selected   /   {meta['protocols']['search']['validation_users']:,} scored"
        f"   /   {len(seeds)} seeds   /   shaded bands show ±1 seed SD   /   epoch on x-axis")
    scores = {(r["method"],int(r["epoch"]),r["seed"]):r for r in rows if r["stage"]=="search"}
    x = list(range(len(epochs)))
    for method, label, color in [("sasrec","SASRec",BLUE), ("bpr-mf","BPR-MF",TEAL)]:
        for ax, metric in ((a,"loss"), (b,"NDCG@10")):
            data = [[float(scores[method,e,str(s)][metric]) for s in seeds] for e in epochs]
            ax.plot(x,list(map(mean,data)), "o-", lw=2, color=color, label=label)
            if len(seeds)>1:
                ax.fill_between(x,[mean(d)-stdev(d) for d in data],[mean(d)+stdev(d) for d in data],
                                color=color, alpha=.12)
    for label, value, color in [("Random",meta["random_theory"]["search"]["NDCG@10"],GRAY),
                                ("MostPop",float(scores["mostpop",0,""]["NDCG@10"]),ORANGE)]:
        b.axhline(value, color=color, ls="--", label=f"{label}  {value:.4f}")
    for ax, title in [(a, "Train loss · distinct objectives"),(b,"Validation NDCG@10")]:
        ax.set_title(title, loc="left", pad=12)
        ax.set_xticks(x,epochs)
        ax.set_ylim(0, ax.get_ylim()[1]*1.28)
        ax.legend(frameon=False, loc="upper left", ncol=2, fontsize=9)
    return fig


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("audit", type=Path)
    p.add_argument("curves", type=Path)
    p.add_argument("out", type=Path)
    args = p.parse_args()
    args.out.mkdir(parents=True, exist_ok=False)
    for name, draw, folder in [("coverage", coverage, args.audit), ("learning", curves, args.curves)]:
        draw(folder).savefig(args.out/f"{name}.png", dpi=145)
