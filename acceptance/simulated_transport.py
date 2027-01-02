"""Scripted HTTP responses for synthetic campaigns and transport regression."""
from collections import Counter
import json

from acceptance.p13_actions import act
from acceptance.p9_campaign import reply
from mle_rec import cycle_policy, paper_evidence, v15
from mle_rec.schemas import dump


class Wire:
    """Test double at the transport boundary only. One predeclared decision per input."""
    def __init__(self, unit, skip=False):
        self.skip = skip
        self.offset = 0
        self.unit, self.rounds, self.calls = unit, Counter(), []
        self.partitions = set()

    def decide(self, v):
        op = v['operation']
        if op == 'learn_skill_enhanced':
            # The frozen legacy fixture expects a seed identity. Use the complete seed vector.
            for entry in v['experiments'].values():
                entry['fact']['seed'] = entry['fact'].pop('seeds')
            result = cycle_policy.induce(v)
            if result['method']:
                result['method']['observations'] = [1, 2]
            return result
        if op == 'reflect_enhanced':
            reflection = reply('fixed')[op]
            reflection.update(OBSERVED_FACT=[int(next(iter(v['evidence_index'])))],
                              INTERPRETATION='Check the observed gate separately from the hypothesis.')
            if "prediction_audit" in v.get("feedback", {}):
                assert "verdict" not in v["feedback"]["prediction_audit"]
                reflection["prediction_verdict"] = "CONTRADICTED"
                reflection["INTERPRETATION"] = "SUPPORTED describes the engineering checks only."
            if v.get("feedback", {}).get("negative_iterations"):
                reflection["negative_evidence"] = dict(scope="LOCAL_ONLY",
                    reason="The observed effects may depend on these training conditions.")
            if v.get('may_learn'):
                assert 2 <= len(v['feedback']['prior']) <= (5 if v['feedback'].get('binding') else 4)
                if self.skip:
                    assert v['feedback']['abstention_reason'] == 'Prior contrasts do not justify a new trial.'
                    assert not v['feedback']['current']['measured'] and not v['verification']
                    reflection['OBSERVED_FACT'] = [int(i) for i,k in v['evidence_index'].items()
                                                  if k.endswith(':all:search')]
                reflection['skill_decision'] = dict(choice='REQUEST_INDUCTION', reason='Review matched prior outcomes.')
            return reflection
        owner = v['champion_summary']['experiment_id'].rsplit('-', 1)[0]
        phase = v.get("decision_stage")
        if phase == "acquire":
            self.rounds[owner] += 1
            n = len(v["history_directory"])
            return act("acquire", "Check the historical parent and paired measurements.",
                       dict(sufficiency="UNSURE", missing=["parent","delta"], rounds=list(range(1,min(n,2)+1))))
        if phase == "assess":
            findings = []
            ids = ["EV:champion"]
            for k,e in v["action_evidence"].items():
                data = e["value"]
                ref, = [int(j) for j,id_ in v["action_index"].items() if id_==k]
                ids.append(k)
                d = data["paired_delta"]
                findings.append(dict(round=int(data["id"][-1]), parent=int(data["detail"]["parent"][-1]),
                    delta=d, direction="UP" if d>0 else "DOWN" if d<0 else "FLAT", ref=ref,
                    prediction=data["prediction_status"], promotion=data["decision"]))
            return act("assess","Summarize the observed paired directions.",dict(findings=findings),ids)
        if v.get('step', 1) == 1:
            self.rounds[owner] += 1
        n = self.rounds[owner]
        if op == 'plan_enhanced':
            if n == 1:
                return reply('generated')[op]
            if n in (2, 3):
                plan = reply('fixed')[op]
                plan['change']['value'] = .03 if n == 2 else .05
                plan['hypothesis']['proposed_intervention'] = 'Test a distinct initialization scale.'
                options = v['evidence_index']
                assert options['1'] == 'EV:champion'
                recent = [int(i) for i, k in options.items() if k.startswith("EV:recent:")]
                plan['hypothesis']['evidence_ids'] = [1, *recent]
                return plan
            return dict(status='INSUFFICIENT_EVIDENCE', reason='No new predicted contrast beyond the observed settings.')
        assert op == 'research_action_enhanced'
        tools, step = v['tools'], v['step']
        past = v['action_evidence']
        if phase == "design":
            assert len(v["inquiry"]["assessment"]["parameters"]["findings"]) == min(2,n-1)
            if step == 3:
                return act('skills', 'Check applicable local knowledge', dict(query='negative sampling'))
        if not phase and self.unit == 'LIVE-C' and owner == 'LIVE-C_17' and n == 2:
            assert v['history_directory'] == ['LIVE-C_17-0001']
            if step == 2:
                return act('memory', 'Check previous outcomes', dict(query='sampling'))
            if step == 3:
                eid = v['retrieved_memory']['experiments'][0]['evidence_id']
                return act('history', 'Review previous prediction', dict(id=eid), [eid])
            if step == 4:
                detail, = [x['value']['detail'] for x in past.values() if x['tool'] == 'history']
                assert detail['unresolved'] and detail['original']['predicted_outcomes'] and len(detail['scores']) == 3
        if self.unit == 'LIVE-C' and step == 1:
            return act('skills', 'Look for relevant local advice', dict(query='negative sampling'))
        if self.skip and owner == 'LIVE-C_17' and n == 3:
            return act('abstain', 'Prior contrasts do not justify a new trial.', {})
        if n > 3:
            if self.unit == 'LIVE-B' and step == 1:
                return act('memory', 'Check previous interventions', dict(query='negative sampling'))
            return act('abstain', 'No new supported exponent contrast remains for the parent.', {},
                       ['EV:champion', *past.keys()])
        if self.unit == 'LIVE-B' and step == 1 and n > 1:
            return act('memory', 'Check previous interventions', dict(query='negative sampling'))
        diag = next((k for k,x in past.items() if x['tool']=='diagnose'), None)
        if not diag:
            return act('diagnose', 'Inspect training and Search subgroups', dict(id='EV:champion'))
        if 'search' in tools:
            return act('search', 'Identify public negative sampling methods',
                       dict(query='negative sampling', source=paper_evidence.SOURCE, limit=1))
        if 'read' in tools:
            hit, = v['untrusted_hits']
            return act('read', 'Read the selected method paragraph',
                       dict(source_id=hit['source_id'], kind='body', start=hit['line'], count=1))
        pair = reply('fixed')
        v15.sampling_plan(pair, n - 1)
        plan = pair['plan_enhanced']
        h = plan['hypothesis']
        ids = h['evidence_ids']
        ids.append(diag)
        if phase == "design":
            for key, entry in past.items():
                if entry["tool"] == "episode":
                    ids.append(key)
                    plan["novelty_check"].setdefault("related_experiment_ids", []).append(entry["value"]["id"])
        if self.unit == 'LIVE-B':
            item, = v['external_evidence']
            ids.append(item['evidence_id'])
            h.update(external_claim='The exponent is selected locally.',
                     paper_method='Sampling weights depend on item frequency.',
                     paper_conditions='Implicit pairwise ranking uses unseen negatives.',
                     parameter_choice='Use a local exponent to test the direction of the frequency effect.',
                     replication_gap='Local smoothing and the optimizer are not specified by the source.')
        return act('submit', 'Test the single proposed intervention', plan, ids)

    def __call__(self, body):
        assert not {'seed','tools','web_search','reasoning_effort'} & body.keys()
        self.partitions.add(body['user_id'])
        view = json.loads(body['messages'][1]['content'])
        self.calls.append(view)
        value = self.decide(view)
        if view.get("feedback", {}).get("assessment") == "component-assessment-v2":
            if "negative_evidence" in value:
                obj = value.pop("negative_evidence")
                value.update(negative_scope=obj["scope"], negative_reason=obj["reason"])
                if view["feedback"].get("binding"):
                    value["negative_rounds"] = view["feedback"]["negative_iterations"][:1]
                    if view["feedback"]["binding"] == "bound-limit-v1":
                        value["negative_reason"] = "MECHANISM_UNTESTED"
            if "skill_decision" in value:
                obj = value.pop("skill_decision")
                value.update(induction_choice=obj["choice"], induction_reason=obj["reason"])
        if self.unit == 'LIVE-C' and view['operation'] == 'research_action_enhanced':
            assert view['action_format'] == 'live-c-refs-v2'
            ids = {eid:int(k) for k,eid in view['action_index'].items()}
            value['refs'] = [ids[e] for e in value.pop('evidence_ids')]
            params = value['parameters']
            if value['name'] == 'submit':
                del params['hypothesis']['evidence_ids']
                if view["training_contract"].get("research_space"):
                    del params["hypothesis"]["target_component"]
                change = params.pop('change')
                if view.get("intent_protocol"):
                    params["hypothesis"]["proposed_intervention"] = dict(
                        variable=change["variable"], value=change["value"])
                if change["variable"] in ("score","REGULARIZATION","LOSS"):
                    params["design"] = dict(variable=change["variable"], value=change["value"])
                else:
                    params['change_id'], = [int(i) for i, c in view['change_index'].items() if c == change]
            elif value['name'] in ('diagnose', 'compare', 'history'):
                params['id'] = ids[params['id']]
        return dict(model='deepseek-flash', id=f'synthetic-{self.offset + len(self.calls)}',
                    usage=dict(prompt_tokens=1800, prompt_cache_hit_tokens=800,
                               prompt_cache_miss_tokens=1000, completion_tokens=250, total_tokens=2050),
                    choices=[dict(finish_reason='stop', message=dict(role='assistant', content=dump(value),
                                                                      reasoning_content='NEVER_PERSIST'))])


class DesignWire(Wire):
    def decide(self, view):
        answer = super().decide(view)
        if answer.get("name") == "submit":
            key, value = [("score", ["sum",["tanh",["mul","u","i"]]]),
                          ("REGULARIZATION", dict(kind="l2",weight=0.001)),
                          ("LOSS", dict(kind="squared_hinge",margin=1))][self.rounds["LIVE-C_17"]-1]
            p = answer["parameters"]
            p["change"] = dict(file="sampler.json",variable=key,value=value)
            p["hypothesis"].update(target_component=key, proposed_intervention="Change only " + key,
                predicted_outcomes=["NDCG@10 MEAN_DELTA_GE 0.001","Training loss changes."])
        return answer


class MemoryWire(Wire):
    def __init__(self, condition):
        super().__init__("LIVE-C")
        self.condition = condition

    def decide(self, v):
        if v["operation"] == "reflect_enhanced":
            assert not v.get("may_learn") and not v["feedback"]["prior"]
            return super().decide(v)
        i = len(v["history_directory"])+1
        assert "skills" not in v["tools"]
        assert ("memory" in v["tools"]) == (self.condition!="M0" and i>1)
        assert ("recall" in v["tools"]) == (self.condition=="M2" and i>1)
        refs = ["EV:champion"]
        if i>1:
            assert v["previous"]["id"].endswith(str(i-1))
            refs.append("EV:previous")
        if i==2 and v["step"]==1 and self.condition!="M0":
            return act("memory","Inspect earlier outcomes",dict(query="ranking"))
        if i==3 and self.condition=="M2":
            if v["step"]==1:
                return act("recall","Check specific prior evidence",dict(round=1))
            evidence, = v["action_evidence"].items()
            assert evidence[1]["value"]["id"].endswith("0001")
            assert len(evidence[1]["value"]["detail"]["scores"])==3
            refs.append(evidence[0])
        if i>3:
            return act("abstain","No additional hypothesis justified by these measurements.",{},refs)
        pair=reply("fixed")
        v15.sampling_plan(pair,i-1)
        plan=pair["plan_enhanced"]
        plan["change"]=v["change_index"][str([5,10,3][i-1])]
        plan["hypothesis"].update(target_component=plan["change"]["variable"],evidence_ids=refs,
            predicted_outcomes=["NDCG@10 MEAN_DELTA_GE 0.001"])
        return act("submit","Test a single contrast",plan,refs)
