"""Prepare independent score sheets or verify two blind human reviews."""
import argparse
import csv
import json
from pathlib import Path
from statistics import mean

DIMS="grounding mechanism falsifiability alternatives control novelty".split()


def load_scores(path):
    rows={}
    with path.open(encoding="utf-8-sig") as stream:
        for row in csv.DictReader(stream):
            if not row["id"] or row["id"] in rows or not row["rationale"].strip():
                raise ValueError("duplicate ID or missing review rationale")
            if any(row[key] not in ("0","1","2") for key in DIMS):
                raise ValueError("each rating must be 0, 1 or 2")
            rows[row["id"]]=[int(row[key]) for key in DIMS]
    return rows


def compare(cards,one,two):
    if not cards or set(one)!=set(two) or set(one)!={c["id"] for c in cards}:
        raise ValueError("expected complete paired reviews")
    report={}
    for i,key in enumerate(DIMS):
        pairs=[(one[k][i],two[k][i]) for k in one]
        observed=mean(x==y for x,y in pairs)
        expected=sum(mean(x==j for x,y in pairs)*mean(y==j for x,y in pairs) for j in range(3))
        report[key]=dict(agreement=observed,kappa=(observed-expected)/(1-expected) if expected<1 else None,
            mean_absolute_difference=mean(abs(x-y) for x,y in pairs),
            adjudicate=[k for k in one if abs(one[k][i]-two[k][i])==2])
    return report


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("cards",type=Path)
    p.add_argument("--out",type=Path,required=True)
    p.add_argument("--reviews",type=Path,nargs=2)
    args=p.parse_args()
    cards=json.loads(args.cards.read_text(encoding="utf-8"))
    if args.reviews:
        report=compare(cards,*map(load_scores,args.reviews))
        with args.out.open("x",encoding="utf-8") as f:
            json.dump(report,f,indent=2)
    else:
        with args.out.open("x",encoding="utf-8",newline="") as f:
            writer=csv.writer(f)
            writer.writerow(["id",*DIMS,"rationale"])
            writer.writerows([[c["id"]]+[""]*7 for c in cards])
