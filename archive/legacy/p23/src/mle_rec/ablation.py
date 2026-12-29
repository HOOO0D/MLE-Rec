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


# D5: stable global IDs; filtering a parent menu must never renumber other targets.
BPR_SPACE = "bpr-design-v2"


def generated(change):
    from . import sampling
    return isinstance(change, dict) and change.get("file") == sampling.FILE and change.get("variable") in sampling.DESIGNS


def canonical(change):
    from . import sampling
    require(generated(change) and set(change) == {"file", "variable", "value"}, "unknown design")
    return dict(change, value=sampling.design(change["variable"], change["value"]))


def design_rules():
    spec = scoring.contract(scoring.DOT)
    return dict(score={k:spec[k] for k in ("inputs", "output", "grammar", "limits", "cost")},
                REGULARIZATION="Object {kind,weight}. l1 or l2 with weight in [0.000001,0.1], or none "
                "with weight 0. Add weight times batch mean of sum of absolute or squared coordinates "
                "of user, positive and negative embeddings per triple.",
                LOSS="Object {kind,margin}. softplus, hinge or squared_hinge on margin minus the "
                "positive-negative score gap, averaged over triples. Margin in [0.01,2], "
                "also 0 for softplus. Regularization is additive.")


def transition(change, method, settings, contrast, config):
    """Recheck even inherited designs against the effective dimension before any job."""
    from . import sampling
    parent = sampling.normalize(method)
    numeric = dict(settings[scoring.MODEL])
    if generated(change):
        c = canonical(change)
        child = sampling.normalize(dict(parent, **{c["variable"]: c["value"]}))
        require(child != parent, "unchanged design")
    else:
        choice_id(change)
        require(change in bpr_options(parent, settings, contrast), "unavailable BPR change")
        child = dict(parent)
        if change["file"] == sampling.FILE:
            child["exponent"] = change["value"]
        else:
            numeric[change["variable"]] = change["value"]
    scoring.validate(sampling.score_spec(child), numeric, config)
    return child


def permitted(change, view):
    if not generated(change):
        return change in view["legal_changes"]
    contract = view["training_contract"]
    return (contract.get("research_space") == BPR_SPACE and
            canonical(change) not in contract["attempted_designs"])


def targets():
    from . import sampling
    return {**{(sampling.FILE, key): () for key in sampling.DESIGNS},
            (sampling.FILE, sampling.VARIABLE): sampling.DOMAIN,
            **{(scoring.MODEL, key): tuple(NUMERIC[scoring.MODEL][key]) for key in ("DIM", "INIT_STD")}}


def registry():
    return [dict(file=file, variable=key, value=v)
            for (file, key), values in targets().items() for v in values]


def choice_id(change):
    # Python equality alone aliases True, 1 and 1.0.
    for i, option in enumerate(registry(), 1):
        if change == option and type(change["value"]) is type(option["value"]):
            return i
    raise ValueError("invalid BPR choice")


def bpr_options(method, settings, contrast, config=None):
    from . import sampling
    parent = sampling.normalize(method)
    require(type(contrast) is bool and set(settings) == {scoring.MODEL}
            and set(settings[scoring.MODEL]) == {"DIM", "INIT_STD"}, "invalid BPR parent")
    for key, value in settings[scoring.MODEL].items():
        choice_id(dict(file=scoring.MODEL, variable=key, value=value))
    choices = [c for c in registry() if
            (contrast and c["value"] != parent["exponent"] if c["file"] == sampling.FILE
             else c["value"] != settings[scoring.MODEL][c["variable"]])]
    if config and "score" in parent:
        nodes = scoring.normalize(sampling.score_spec(parent))[1]
        def feasible(c):
            if c["variable"] == "DIM":
                try:
                    scoring.bound(nodes, config["batch_size"], c["value"], True)
                    scoring.bound(nodes, min(64, config["n_users"]) * config["n_items"], c["value"], False)
                except ValueError:
                    return False
            return True
        choices = [c for c in choices if feasible(c)]
    return choices


def bpr_contract(parent, config, attempted=()):
    from . import sampling
    info = sampling.contract(parent)
    settings = info.pop("fixed")
    method = sampling.normalize(parent["method"])
    info.update(score=sampling.score_spec(method)["tree"], loss=method.get("LOSS", sampling.LOSS),
                regularization=method.get("REGULARIZATION", sampling.REG), designs=design_rules(),
                attempted_designs=[canonical(c) for c in attempted if generated(c)],
                dimensions={k:config[k] for k in ("n_users", "n_items", "batch_size")})
    info.update(research_space=BPR_SPACE, settings=settings, contrast=parent["sampling_contrast"],
                intervention="Choose one numbered change OR one new design OR abstain. "
                "DIM is embedding dimension, INIT_STD is initialization standard deviation. "
                "NEGATIVE_SAMPLING_EXPONENT weights unseen items by (training frequency + 1) "
                "raised to the exponent. Zero means uniform. Keep all other parent settings unchanged.")
    return info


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


def _probe_feedback(row):
    gates = row["verification"]
    return dict(mechanism=gates["G1"].get("mechanism_review"),
                diagnostic=gates["G1"].get("diagnostic") or gates["G2"].get("diagnostic"))


def _search_record(r):
    """Only Search trial metrics and public gate tags. Never copy a failed check's detail."""
    from .egress import METRICS, GATES
    scores = {}
    for t in r["trials"]:
        seed = str(t["seed"])
        require(seed not in scores, "duplicate Search trial")
        scores[seed] = {m: t["metrics"][m] for m in METRICS}
    failed = {g: r["verification"][g]["failed_checks"] for g in GATES}
    if "duplicate" in failed["G1"]:
        reason = "DUPLICATE"
    elif "repeated_direction" in failed["G1"]:
        reason = "REPEATED_DIRECTION"
    else:
        reason = next((g + "_FAIL" for g in GATES if failed[g]), None)
    return dict(reason=reason, scores=scores)


def _live_a_feedback(manager, row, view):
    # Bound to the actual, pre-decision parent. A promoted candidate is not its own reference.
    parent_id = view["champion_summary"]["experiment_id"]
    parent = manager.db.get(row["parent_iteration"])
    require(parent["experiment_id"] == parent_id == row["parent_experiment_id"]
            and parent["protocol_hash"] == row["protocol_hash"]
            and parent["git_commit"] == row["parent_commit"], "unbound feedback parent")
    # Use an opaque per-view namespace. The batch, protocol hash and paths stay local.
    turn = row["iteration"]
    tag = digest(["paired-evidence-v1", manager.state["study"]["batch"], parent_id, turn,
                  "outcome" in view, row.get("repairs", 0)])[:20]
    view["search_scope"] = dict(turn=turn, tag=tag)
    view["search_reference"] = dict(parent=parent_id, scores=_search_record(parent)["scores"],
                                    collected=manager.task.collect_diagnostics)
    if "outcome" in view:
        require(view["outcome"]["experiment_id"] == row["experiment_id"], "foreign feedback")
        view["outcome"]["search_check"] = _search_record(row)
        view["outcome"]["evidence_id"] = f"EV:outcome:{row['experiment_id']}:{tag}"
    # Never widen retrieval. Enrich only completed episodes already in the visible recent window.
    for item in view["recent_experiments"]:
        ident = item["experiment_id"]
        index = int(ident.rsplit("-", 1)[1])
        require(0 <= index < row["iteration"], "future feedback")
        previous = manager.db.get(index)
        require(previous["experiment_id"] == ident and previous["phase"] == "COMPLETED"
                and previous["protocol_hash"] == parent["protocol_hash"]
                and previous["promotion_status"] == item["promotion_status"]
                and not previous.get("hidden") and not previous.get("sealed"), "foreign feedback")
        if index and previous["parent_commit"] == parent["git_commit"] and previous["parent_experiment_id"] == parent_id:
            item["search_check"] = _search_record(previous)
            item["evidence_id"] = f"EV:recent:{ident}:{tag}"
            item["gate_feedback"] = _probe_feedback(previous)
            item["change"] = previous.get("change")


def record_search_citations(row, view, evidence):
    """Account for paired evidence without treating an outcome as retrieved memory."""
    if "search_scope" not in view:
        return
    from .context import search_citations
    mapping = search_citations(view)
    trace = row["retrievals"][-1]
    require(trace["view_sha256"] == digest(view), "unbound citation trace")
    cited = {key: mapping[key] for key in evidence if key in mapping}
    recent = {v for k, v in cited.items() if k.startswith("EV:recent:")}
    require(recent <= set(trace["provided"]), "undelivered recent citation")
    trace["search_citations"] = cited
    trace["cited"] = sorted(set(trace["cited"]) | recent)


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
    if arm.get("runtime") and "outcome" in view:
        require(view["outcome"]["experiment_id"] == row["experiment_id"], "foreign probe feedback")
        view["outcome"]["gate_feedback"] = _probe_feedback(row)
    if arm.get("runtime", {}).get("unit") == "LIVE-C":
        from . import live_cycle
        if arm["runtime"].get("memory_condition"):
            view["memory_condition"] = arm["runtime"]["memory_condition"]
        if structure is not None:
            view["history_directory"] = list(live_cycle.past(manager, row))
            if row.get("memory_condition"):
                i = row["iteration"]
                require(view["history_directory"] == [f"{row['campaign_id']}-{k:04d}" for k in range(1,i)],
                        "history cutoff drift")
                view["turn"] = i
                if i > 1:
                    view["previous"] = live_cycle.previous(live_cycle.prior(manager, row, view["history_directory"][-1]))
        else:
            ids = list(live_cycle.past(manager, row))
            if (not row.get("memory_condition") and live_cycle.learned.due(row) and arm["role"] == "main"
                    and (row["trials"] or live_cycle.learned.boundary_abstention(row))):
                for eid in ids:
                    live_cycle.prior(manager, row, eid)
            view["feedback"] = live_cycle.feedback(row, manager.db.get, ids)
    if (arm.get("runtime", {}).get("unit") == "LIVE-A" and arm.get("role") == "main"
            and arm.get("protocol") == "p7-v15"):
        _live_a_feedback(manager, row, view)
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
