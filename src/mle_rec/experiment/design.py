"""Frozen P7 design, treatment eligibility and task validation."""
from pathlib import Path

from ..embedding import BGE
from ..memory import scope_of
from ..schemas import dump, require
from ..skills import SkillLibrary, digest
from ..study_runner import ROOT, read
from ..workspace import Workspace
from .recommendation.protocols.p7 import validate_task as validate_p7

VERSION = "p7-v15"
PLAN = ROOT / "configs/studies/v15.json"
CONFIG = ROOT / "configs/benchmarks/p7.json"


def arms(plan):
    require(plan["version"]==VERSION,"wrong plan")
    groups = {name:dict(plan["defaults"],**changes) for name,changes in plan["arms"].items()}
    for a,b in plan["pairs"]:
        require(sum(groups[a][k]!=groups[b][k] for k in plan["defaults"])==1,"confounded pair")
    return groups


def validate_task(path,commitment,scripted,*,runtime_live=None):
    return validate_p7(path, commitment, scripted, runtime_live=runtime_live, root=ROOT, read=read)


def advice(bundle,task):
    from ..study import passes
    require(bundle and set(bundle)=={"skill","report"},"qualified skill required")
    skill, report = bundle["skill"],bundle["report"]
    checked = SkillLibrary._decode(dump(skill))
    scope = scope_of(task,dict(original=Workspace(ROOT,task).manifest(Path(task.source_dir)),inputs=task.inputs()))
    # P12 records allocation before promotion raises confidence from ..25 to .75.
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
