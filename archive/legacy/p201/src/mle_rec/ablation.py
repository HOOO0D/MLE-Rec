"""Ablate research advice only. Validation, safety, archives and feedback stay on."""
from __future__ import annotations

import ast
import json
from pathlib import Path
import random

from .context import PROPOSAL
from . import scoring, sources
from .mutation import FILE, VARIANTS, target
from .schemas import dump, require
from .skills import METHODS, digest

CONFIG = Path(__file__).resolve().parents[2]/"configs"/"studies"
GROUPS = json.loads((CONFIG/"ablation.json").read_text(encoding="utf-8"))
TRANSFER = json.loads((CONFIG/"transfer.json").read_text(encoding="utf-8"))
NUMERIC = {"sasrec.py":{"DIM":[32,50,64,96],"BLOCKS":[1,2,3],"DROPOUT":[.1,.2,.3,.4,.5]},
           "bpr_mf.py":{"DIM":[16,32,64,96],"INIT_STD":[.01,.03,.05,.1]},
           "model.py":{"STEP_SIZE":[.15,.25,.35,.45,.55,.65,.75,.85,.95]}}
PROMPT="p65-finite-v1"


def static_skills():
    return [dict(skill_id="static-"+cat.lower(),version=1,category=cat,
                 procedure=METHODS[cat][1],preconditions=["single controlled validation comparison"],
                 expected_outcome=METHODS[cat][2],confidence=None)
            for cat in ("RESEARCH","EXPERIMENT_DESIGN","REFLECTION")]


def options(task, structure):
    level=task.mutation_policy.get("level","L0")
    if level=="L1":
        code=structure[FILE]["source"]
        for symbol in task.mutation_policy.get("components",list(VARIANTS)):
            fn,_=target(code,symbol)
            current=ast.dump(fn.body[0].value)
            for name,expr in VARIANTS[symbol].items():
                if ast.dump(ast.parse(expr,mode="eval").body)!=current:
                    yield dict(file=FILE,variable=symbol,value=name)
    else:
        require(level=="L0","open code evolution is a separate benchmark")
        for file,spec in structure.items():
            for field,values in NUMERIC[file].items():
                if field in spec["editable"]:
                    for v in values:
                        if v!=spec["editable"][field]:
                            yield dict(file=file,variable=field,value=v)


def prepare_view(manager,row,view,structure=None):
    state=manager.state
    arm=state["study"]["comparison"]
    if not arm["memory"]:
        view.update(recent_experiments=[],stagnation_review=None)
        if not arm.get("references"):
            view["retrieved_memory"]={}
    # Even a Champion can carry historical comparisons. Keep only the current parent contrast.
    if structure is not None:
        view["experiment_comparison"]=[]
        if manager.task.mutation_mode != scoring.VERSION and "training_contract" not in view:
            view["legal_changes"]=list(options(manager.task,structure))
            require(view["legal_changes"],"empty search space")
        if row["iteration"]>1 and state.get("campaign", {}).get("retrieval") is None:
            previous=manager.db.get(row["iteration"]-1)
            view["immediate_feedback"]={k:previous.get(k) for k in
                ("change","promotion_status","failure_type","delta","primary_metric")}
    else:
        parent=row["parent_experiment_id"]
        view["experiment_comparison"]=[e for e in view["experiment_comparison"]
            if e.get("value",{}).get("reference")==parent]
        view.get("outcome",{}).pop("novelty",None)
    while len(dump(view).encode())>manager.task.context_bytes:
        require("runtime" not in arm, "runtime comparison exceeds evidence budget")
        if view["retrieved_memory"]:
            view["retrieved_memory"].popitem()
        elif view["recent_experiments"]:
            view["recent_experiments"].pop()
        else:
            raise ValueError("comparison context overflow")
    if structure is not None:
        row["injection"]=dict(skills=[[s["skill_id"],s["version"]] for s in view["active_skills"]],
            retrieved=sorted(view["retrieved_memory"]),recent=len(view["recent_experiments"]),
            legal_changes=view.get("legal_changes"),prompt=view.get("training_contract",{}).get(
                "version",scoring.VERSION if "score_contract" in view else PROMPT))
        row["memory_retrieval"]["provided"]=[a["experiment_id"] for a in view["recent_experiments"]]


class LocalPolicy:
    """No credentials or network. Uniform control or explicitly labelled plumbing fixture."""
    def __init__(self, arm):
        self.arm=arm
        self.draw=0

    def complete(self, op, ctx):
        if op == "research_action_enhanced":
            from .actions import direct
            return direct(self, ctx)
        if op == "learn_skill_enhanced":
            return {"method": None}
        if op in ("source_query_enhanced", "source_read_enhanced"):
            return sources.local_action(op, ctx)
        if op=="reflect_enhanced":
            return dict(OBSERVED_FACT=["EV:champion"],INTERPRETATION="Local control.",
                        HYPOTHESIS="None inferred.",INCONCLUSIVE="No agent quality evaluation.")
        if op=="distill_skill":
            category="REFLECTION"
            candidate=dict(ctx["methods"][category],supporting_experiment_ids=list(ctx["experiments"])[:2],
                           counter_evidence=[])
            return dict(ctx["schema"],new_skill_candidates=[candidate],evidence_summary="Offline fixture")
        require(op in ("plan_architecture","plan_enhanced"),"unknown local operation")
        legal=ctx["legal_changes"]
        index=(random.Random(digest([self.arm["search_seed"],self.draw])).randrange(len(legal))
               if self.arm["policy"]=="uniform" else self.draw%len(legal))
        edit=legal[index]
        proposal=json.loads(dump(PROPOSAL))
        proposal["change"]=edit
        proposal["hypothesis"].update(observation="Frozen parent",target_component=edit["variable"],
            evidence_ids=["EV:champion"],proposed_intervention=dump(edit),
            suspected_mechanism="Uniform control" if self.arm["policy"]=="uniform" else "Offline interface fixture")
        task=ctx["task_specification"]
        proposal["experiment_plan"].update(primary_metric=task["primary_metric"],
                                           secondary_metrics=task["secondary_metrics"])
        proposal["novelty_check"]["related_experiment_ids"]=[]
        sources.local_citation(ctx, proposal)
        return proposal


def snapshot(task, state, rows, skills):
    """Only scoped, validation-derived projections. No paths, prompts, or evaluation vault."""
    require("runtime" not in state["study"]["comparison"], "runtime batches cannot export agent snapshots")
    items=[dict(id=r["experiment_id"],hypothesis=r["hypothesis"][:240],
                modification=r["modification_summary"][:160],decision=r["promotion_status"],
                validation_delta=r.get("delta")) for r in rows if r["iteration"] and r["trials"]]
    active=[s for s in skills if s.get("validation_status")=="ACTIVE" and s.get("validation_ids")]
    payload=dict(provider=state["campaign"]["provider_fingerprint"],prompt=PROMPT,
        initial_skills=state["study"]["skills"],source_batch=state["study"]["batch"],
        research_policy=state["study"]["comparison"],source_backbone=task.backbone_name,
        source_dataset=task.protocol.get("csv_sha256",task.dataset_name),memory=items,skills=active)
    return dict(payload=payload,sha256=digest(payload))


def transfer(snapshot, task, variant, provider):
    src=snapshot["payload"]
    require("runtime" not in src["research_policy"], "runtime batches cannot transfer memory or skills")
    require(snapshot["sha256"]==digest(src) and src["provider"]==provider and src["prompt"]==PROMPT,
            "snapshot incompatible")
    policy=TRANSFER[variant]
    other=task.backbone_name!=src["source_backbone"]
    changed=task.protocol.get("csv_sha256",task.dataset_name)!=src["source_dataset"]
    require(other!=changed and "source" not in src["research_policy"],"change exactly one transfer axis")
    tag="CROSS_BACKBONE_REFERENCE" if other else "CROSS_DATASET_REFERENCE"
    refs=[dict(item,applicability=tag) for item in src["memory"]] if policy["memory"] else []
    eligible,excluded=[],[]
    for skill in src["skills"]:
        category=skill["category"]
        # Only generic validated method templates transfer, never source-specific instructions.
        if (policy["skills"] and skill["validation_status"]=="ACTIVE" and skill["validation_ids"]
                and category in ("RESEARCH","EXPERIMENT_DESIGN","REFLECTION")
                and skill["procedure"]==METHODS[category][1]):
            eligible.append(dict(skill_id=skill["skill_id"],version=skill["version"],
                category=category,procedure=skill["procedure"],preconditions=[tag,"requires local confirmation"],
                expected_outcome=METHODS[category][2],confidence=skill["confidence"]))
        else:
            excluded.append([skill["skill_id"],skill["version"]])
    return dict(axis=tag,variant=variant,references=refs,skills=eligible,
                excluded=excluded,source=snapshot["sha256"])
