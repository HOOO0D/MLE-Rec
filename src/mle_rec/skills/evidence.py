"""Select and compare scoped evidence for induction."""
from __future__ import annotations

import json
from statistics import fmean

from ..memory import scope_of
from ..schemas import number, require
from .contract import MODE, FIELDS
from .lifecycle import EXTENDED
from .methods import digest


def paired_search(row, parent, seeds, metric="NDCG@10"):
    """Use the same ordered Search pairs and arithmetic as PromotionPolicy. Never read Confirm."""
    def values(record):
        trials = record["trials"]
        require(seeds and [t["seed"] for t in trials] == seeds
                and len(set(seeds)) == len(seeds), "unpaired Search evidence")
        result = [t["metrics"][metric] for t in trials]
        require(all(number(x) and 0 <= x <= 1 for x in result), "invalid Search evidence")
        return result

    scores, reference = values(row), values(parent)
    changes = [a - b for a, b in zip(scores, reference, strict=True)]
    return dict(seeds=list(seeds), value=fmean(scores), delta=fmean(changes),
                wins=sum(x > 0 for x in changes))


def groups(ctx):
    """Return all comparable sets. Never select by score or drop conflicting evidence."""
    buckets = {}
    for x in ctx["experiments"].values():
        f = x["fact"]
        key = (tuple(x["target"]), f["direction"], f["decision"])
        buckets.setdefault(key, []).append(f["iteration"])
    return sorted(sorted(v) for v in buckets.values() if len(set(v)) >= 2)


def compatible(ctx):
    if ctx.get("window") in EXTENDED[1:]:
        return bool(groups(ctx))
    facts = [item["fact"] for item in ctx["experiments"].values()]
    return (sorted(f["iteration"] for f in facts) == [1, 2]
            and len({(f["direction"], f["decision"]) for f in facts}) == 1
            and len({tuple(item["target"]) for item in ctx["experiments"].values()}) == 1)


def evidence(memory, task, state, iteration):
    scope = scope_of(task, state)
    group = (state.get("study") or {}).get("batch")
    require(not state.get("sealed") and not (memory.base/"sealed.json").exists()
            and not (state.get("study") or {}).get("sealed"), "sealed evidence")
    rows = memory.db.execute("""SELECT id,iteration,signature,facts FROM mem.episodes
        WHERE scope=? AND campaign=? AND iteration>0 AND iteration<? ORDER BY iteration DESC LIMIT 12""",
        (scope, task.campaign_id, iteration))
    facts, seen = {}, set()
    for eid, i, signature, raw in rows:
        r = json.loads(raw)
        if (r["phase"] != "COMPLETED" or r.get("sealed") or r.get("hidden")
                or r.get("memory_group") != group or r["protocol_hash"] != state["protocol_hash"]
                or r["duplicate"]["status"] == "EXACT" or signature in seen
                or r["promotion_status"] not in ("PROMOTED", "REJECTED")
                or not r["trials"] or not r.get("change")):
            continue
        require(r["iteration"] == i and r["experiment_id"] == eid and r["scope"] == scope
                and r["metric_name"] == task.primary_metric and r["campaign_id"] == task.campaign_id
                and r["duplicate"]["signature"] == signature, "inconsistent experiment")
        parent = memory.episode(r["parent_experiment_id"])["OBSERVED_FACT"]
        require(parent["iteration"] < i and parent["campaign_id"] == task.campaign_id
                and parent["scope"] == scope and parent["git_commit"] == r["parent_commit"]
                and parent["protocol_hash"] == state["protocol_hash"] and parent["phase"] == "COMPLETED"
                and parent["iteration"] == r["parent_iteration"] and parent["experiment_id"] == r["parent_experiment_id"]
                and parent.get("memory_group") == group and not parent.get("hidden")
                and not parent.get("sealed"), "inconsistent evidence parent")
        from .. import ablation
        runtime = (state.get("study") or {}).get("comparison", {}).get("runtime", {})
        if runtime.get("intent_protocol"):
            from ..decision import intent
            archive = memory.episode(eid)["HYPOTHESIS"]
            trace = archive["research_trace"]
            origin = dict(r, structured_proposal=archive["structured_proposal"])
            receipt = trace["intent_audit"]
            require(r.get("intent_protocol") == intent.VERSION and receipt["execution"] == "VERIFIED"
                    and receipt["measurement"] == intent.measurements(state, origin, parent),
                    "unverified induction measurement")
        change = r["change"]
        direction = digest([scope, parent["manifest"], change["file"], change["variable"]])
        require(signature == digest([direction, change, task.random_seeds]), "signature changed")
        metric = task.primary_metric
        if getattr(task, "provider", None) == "deepseek":
            require(metric == "NDCG@10" and task.metric_direction == "maximize"
                    and task.random_seeds == [42, 43, 44], "wrong LIVE-C Search protocol")
            measurement = paired_search(r, parent, task.random_seeds, metric)
        else:
            current, base = r["trials"][0], parent["trials"][0]
            require(current["seed"] == base["seed"] == task.random_seeds[0], "unpaired evidence")
            score = current["metrics"][metric]
            sign = 1 if task.metric_direction == "maximize" else -1
            measurement = dict(value=score, seed=current["seed"], delta=sign * (score - base["metrics"][metric]))
        delta = measurement["delta"]
        seen.add(signature)
        fact = dict(id=eid, iteration=i, metric=metric, **measurement,
                    direction="better" if delta > 0 else "worse" if delta < 0 else "flat",
                    decision=r["promotion_status"], failure=r.get("failure_type"))
        facts[eid] = dict(fact=fact, target=[change["file"], change["variable"]],
                          setting=(ablation.canonical(change)["value"] if r.get("research_space") == ablation.BPR_SPACE
                                   and ablation.generated(change) else change["value"]
                                   if type(change["value"]) in (float, int) else digest(change)),
                          external=(r.get("source_link") or {}).get("evidence_id"))
    parents = {}
    for s in memory.skills.list(scope):
        if (s.get("strategy") == MODE and s["campaign"] == task.campaign_id
                and s["iteration"] < iteration
                and s["validation_status"] in ("ACTIVE", "CANDIDATE", "VALIDATED")
                and s["group"] == group and set(s["supporting_experiments"]) <= facts.keys()):
            key = f"{s['skill_id']}@{s['version']}"
            parents[key] = dict(procedure=s["procedure"], support=s["supporting_experiments"],
                                target=s["target"], content_hash=s["content_hash"])
    return dict(fields=list(FIELDS), metric_direction=task.metric_direction, scope=scope,
                backbone=task.backbone_name, task=task.task_type, experiments=facts, parents=parents,
                **({"window": iteration} if iteration in EXTENDED[1:] and (state.get("study") or {}).get(
                    "comparison", {}).get("runtime", {}).get("research_space") else {}))
