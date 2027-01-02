"""Scripted P7 responses for offline assignments only."""
from .. import method_evidence, sampling, scoring, sources
from ..memory import retrieval


def sampling_plan(pair, index):
    plan = pair["plan_enhanced"]
    value = (1.0,-1.0,0.5)[index]
    plan["change"] = dict(file=sampling.FILE,variable=sampling.VARIABLE,value=value)
    plan["hypothesis"].update(target_component=sampling.VARIABLE,
        observation="The parent supplies Search subgroup support and training negative frequency.",
        suspected_mechanism="Exposure to popular negatives may affect head and tail ranking differently.",
        proposed_intervention=f"Set the training negative frequency exponent to {value}.",
        predicted_outcomes=["Mean sampled train frequency shifts and paired Search NDCG improves."],
        assumptions=["Training prefix popularity is informative."],
        uncertainty="Tail coverage could deteriorate.")
    plan["experiment_plan"].update(controlled_variables=["optimizer","scorer","seeds","protocol"],
        diagnostic_targets=["mean sampled train frequency","tail Recall@10"])
    plan["novelty_check"].update(difference_from_prior_attempts=f"Predeclared exponent {value}.",
                                justification="Isolate sampling weights.")
    pair["reflect_enhanced"]["HYPOTHESIS"]="Negative exposure may affect ranking."


def replies_for(task,arm,corpus):
    if "decision" in arm:
        from ..p20_decision import script
        return script(arm["decision"])
    if "skill_cycle" in arm:
        from ..cycle_policy import script
        return script(task)
    from acceptance.p9_campaign import reply
    from acceptance.p11_sources import QUERY, READ
    from acceptance.p13_actions import act
    sequence = []
    for i in range(task.max_iterations):
        if arm.get("method_evidence"):
            sequence.append(method_evidence.script())
            continue
        generated = arm["space"]=="generated"
        pair = reply(scoring.VERSION if generated and not i else "fixed")
        plan = pair["plan_enhanced"]
        if i:
            value = (.05,.03,.01)[i]
            plan["change"]["value"]=value
            plan["hypothesis"]["proposed_intervention"]=f"Set INIT_STD to {value}."
        if arm.get("training_method"):
            sampling_plan(pair,i)
        ids = plan["hypothesis"]["evidence_ids"]
        if arm["snapshot"]:
            fragment = sources.open_snapshot(corpus)["fragment"]
            ids.append(fragment["evidence_id"])
            plan["hypothesis"]["external_claim"]=fragment["text"][:200]
        if arm["active"]:
            steps = ([act("memory","Check prior sampling experiments",dict(query="negative frequency"))]
                     if arm.get("training_method") else
                     [act("memory","Check prior scale experiments",dict(query="item scale"))])
            if arm.get("diagnostics"):
                if i:
                    previous = retrieval.Document("experiments", f"{task.campaign_id}-{i:04d}", {}, "").evidence_id
                    steps.append(act("compare","Check paired Search differences",dict(id=previous),[previous]))
                steps.append(act("diagnose","Inspect parent training and Search groups",dict(id="EV:champion")))
                ids.append("EV:last-diagnostic")
            if arm["snapshot"]:
                steps.extend([act("search", QUERY["purpose"],{k:v for k,v in QUERY.items() if k!="purpose"}),
                              act("read","Inspect the coordinate bound",READ)])
            purpose = "Test the sampling hypothesis" if arm.get("training_method") else "Test the scale hypothesis"
            steps.append(act("submit",purpose,pair.pop("plan_enhanced"),ids))
            pair["actions"]=steps
            if arm["evolve"] and (i+1)%task.distill_interval==0:
                pair["reflect_enhanced"]["request_skill"]=True
                pair["learn_skill_enhanced"]=dict(method=None)
        elif arm["snapshot"]:
            pair.update(source_query_enhanced=QUERY,source_read_enhanced=READ)
        sequence.append(pair)
    return sequence
