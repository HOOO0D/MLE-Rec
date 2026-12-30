"""Synthetic HTTP decisions through the actual CLI, ResearchAgent, SQLite and CPU jobs."""
from collections import Counter
import json
import sys

import pytest

import study_runner as cli
from acceptance.p13_actions import act
from acceptance.p17_sampler import fixture
from acceptance.p9_campaign import reply
from mle_rec import cycle_policy, deepseek, live_budget, paired_cycle, paper_evidence, v15
from mle_rec.storage import Store
from mle_rec.schemas import dump, write
from mle_rec.study_runner import checkpoint, history, read


class Wire:
    """Test double at the transport boundary only. One predeclared decision per input."""
    def __init__(self, unit, skip=False):
        self.skip = skip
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
        return dict(model='deepseek-flash', id=f'synthetic-{len(self.calls)}',
                    usage=dict(prompt_tokens=1800, prompt_cache_hit_tokens=800,
                               prompt_cache_miss_tokens=1000, completion_tokens=250, total_tokens=2050),
                    choices=[dict(finish_reason='stop', message=dict(role='assistant', content=dump(value),
                                                                      reasoning_content='NEVER_PERSIST'))])


def setup(tmp_path, monkeypatch, unit, space=None, condition=None):
    fixture(tmp_path)
    root, public = tmp_path/'b', tmp_path/'public'
    def run(*args):
        monkeypatch.setattr(sys, 'argv', ['study_runner.py', '--root', str(root), *map(str,args)])
        cli.main()
    args = ["--research-space",space] if space else []
    if condition:
        args += ["--memory-condition",condition]
    if unit == 'LIVE-B':
        corpus, pin = paper_evidence.fixture()
        write(tmp_path/'paper.json', dump(corpus))
        args = ['--corpus',tmp_path/'paper.json','--corpus-sha256',pin]
    run('freeze', public/'task.json', '--commitment', public/'commitment.json', '--protocol','p201-a',
        '--unit',unit,'--simulate',*args)
    cell = unit+'_17'
    return root, cell, root/'arms'/cell/cell, run


@pytest.mark.parametrize('unit',['LIVE-A','LIVE-B','LIVE-C','LIVE-C-skip'])
def test_simulated_cli(tmp_path, monkeypatch, unit):
    skip = unit == 'LIVE-C-skip'
    if skip:
        unit = 'LIVE-C'
    root, cell, folder, run = setup(tmp_path, monkeypatch, unit)
    wire = Wire(unit, skip)
    with deepseek.simulated(wire):
        run('run', cell, '--simulate', '--baseline-only')
        assert not wire.calls and checkpoint(folder)['status'] == 'READY'
        # Interrupt after durable transactions, not just at a preflight callback.
        breaks = {'LIVE-A':['plan_enhanced', 'partial_search', 'reflect_enhanced'],
                  'LIVE-B':['research_action_enhanced'],
                  'LIVE-C':['research_action_enhanced','learn_skill_enhanced','reserved','a_done','b_running','decided','activated']}[unit]
        if skip:
            breaks[1:1] = ['abstain_saved', 'review_saved']
        original = Store.save
        def stop(stage):
            if breaks and breaks[0] == stage:
                breaks.pop(0)
                raise KeyboardInterrupt
        def after_commit(store, state, row, action, **details):
            original(store, state, row, action, **details)
            if action == 'transition' and row['phase'] == 'CONFIRMATION' and len(row['trials']) == 1:
                assert row['verification']['G3']['status'] == 'NOT_VERIFIABLE' and not row['confirmation']
                stop('partial_search')
            if action == 'operation_result':
                if skip and row['iteration']==3 and row['campaign_id']==cell:
                    if details['operation']=='research_action_enhanced' and len(row['actions'])==2:
                        stop('abstain_saved')
                    if details['operation']=='reflect_enhanced':
                        stop('review_saved')
                stop(details['operation'])
        monkeypatch.setattr(Store, 'save', after_commit)
        monkeypatch.setattr(paired_cycle, 'checkpoint', stop)
        while breaks:
            with pytest.raises(KeyboardInterrupt):
                run('run', cell, '--simulate', '--resume')
            saved = live_budget.summary(root)
            assert not saved['blocked'] and len(wire.calls) == saved['calls']
        run('run', cell, '--simulate', '--resume')
    rows, state = history(folder), checkpoint(folder)
    assert state['status']=='COMPLETED', (state['reason'],rows[-1].get('llm_calls', [])[-1:])
    stopped = unit == 'LIVE-C' and state['reason'] == 'SEARCH_SPACE_EXHAUSTED'
    if stopped:
        from mle_rec.live_cycle import available
        assert not available(rows)
    if skip:
        assert state['reason'] == 'CONSECUTIVE_UNINFORMATIVE'
        assert state['iterations'] == 5 and state['campaign']['max_uninformative'] == 3
        assert [r['actions'][-1]['status'] for r in rows[3:]] == ['ABSTAINED'] * 3
        assert not rows[3].get('sampling_witnesses')
    else:
        assert state['iterations'] == ((3 if stopped else 6) if unit == 'LIVE-C' else 5)
    end = 3 if skip else 4
    assert all(r['trials'] and r['structured_reflection'] for r in rows[1:end])
    if skip:
        assert not stopped and rows[3]['promotion_status']=='SKIPPED'
        assert not rows[3]['trials'] and not rows[3]['attempts'] and not rows[3].get('submission')
        assert rows[3]['structured_reflection']['request_skill']
        assert rows[3]['research_trace']['abstention_reason']==rows[3]['plan']
        assert rows[3]['research_trace']['next_step']=='INDEPENDENT_VALIDATION'
    assert all(not r['git_commit'] and not r['trials'] for r in rows[4:])
    for row in rows[:end]:
        assert [t['seed'] for t in row['trials']] == [42, 43, 44]
        assert row['verification']['G3']['status'] == 'PASS'
        assert 'minimum_improvement' not in row['verification']['G3']['checks']
        assert 'paired_seeds' not in row['verification']['G4']['checks']
        assert all(a['gate'] == ('G2' if a['stage']=='verify' else 'G4' if a['stage']=='confirm' else 'G3')
                   for a in row['attempts'])
        eligible = not row['iteration'] or row['delta'] >= .001 and row['seed_wins'] >= 2
        assert len(row['confirmation']) == (3 if eligible else 0)
    assert 'NEVER_PERSIST' not in dump(rows)
    run('seal')
    run('report', '--output', tmp_path/'report')
    report, = read(tmp_path/'report'/'development.json')['campaigns']
    bill = report['budget']
    assert report['synthetic'] and bill['currency']=='CNY' and bill['actual_cny'] is None
    assert bill['calls'] == len(wire.calls) == report['total']['llm_calls'] and not bill['blocked']
    partitions = {live_budget.cache_partition(read(root/'freeze.json')['sha256'], role) for role in bill['roles']}
    assert wire.partitions == partitions == {c['cache_partition'] for c in bill['receipts']}
    assert len(partitions) == len(bill['roles'])
    final = {(c['role'], c['id']):c for c in bill['receipts']}
    assert len(final) == len(wire.calls) == {'LIVE-A':8, 'LIVE-B':21, 'LIVE-C':42 if skip else 39 if stopped else 45}[unit]
    assert all(final[c['role'], c['id']] == c for c in saved['receipts'])
    if unit == 'LIVE-A':
        assert rows[1]['change']['variable']=='score' and rows[1]['score_witnesses']
        for row in rows[2:4]:
            ids = row['structured_proposal']['hypothesis']['evidence_ids']
            assert ids[0] == 'EV:champion' and all(isinstance(k, str) for k in ids)
            trace = row['retrievals'][0]
            assert set(ids[1:]) == set(trace['search_citations'])
            assert set(trace['search_citations'].values()) <= set(trace['cited'])
    else:
        assert len(report['research_trace'])==state['iterations']
        assert all(r['sampling_witnesses'] for r in rows[1:end])
    if unit == 'LIVE-B':
        assert rows[1]['source_link'] and any(v.get('retrieved_memory',{}).get('experiments') for v in wire.calls)
    if unit == 'LIVE-C':
        from copy import deepcopy
        from mle_rec import research_trace
        assert report['induction_decision']['choice'] == 'REQUEST_INDUCTION'
        assert report['induction_basis'] == ('VOLUNTARY_ABSTENTION' if skip else 'MEASURED')
        assert len([v for v in wire.calls if v.get('may_learn')]) == 1
        assert all('feedback' in v and v['feedback']['current']['complete']
                   for v in wire.calls if v['operation']=='reflect_enhanced' and v['outcome']['scores_by_seed'])
        for field in ('reply_sha256', 'action_index_sha256', 'change_index_sha256', 'result_sha256'):
            changed = deepcopy(rows[1])
            changed['llm_calls'][0][field] = '0' * 64
            with pytest.raises(ValueError):
                research_trace.check_calls(state, changed)
        for receipt in bill['receipts']:
            if receipt['operation'] == 'research_action_enhanced':
                assert receipt['action_format'] == 'live-c-refs-v2'
                assert receipt['prompt_version'].endswith('/d4.2') and receipt['change_index_sha256']
                assert receipt['reply_sha256'] != receipt['result_sha256']
        assert set(bill['roles'])=={'main','A','B'} and sorted(wire.rounds.values())==[3,3,state['iterations']]
        assert report['study_decision'] in ('REJECTED','VALIDATED','INCONCLUSIVE')
        assert len(report['followup'])==state['iterations']-3 and report['validation_phase']=='PUBLISHED'
    with pytest.raises(ValueError, match='sealed'):
        run('run', cell, '--simulate', '--resume')


@pytest.mark.parametrize('unit', ['LIVE-A','LIVE-C'])
def test_unknown_never_repeated(tmp_path, monkeypatch, unit):
    root, cell, folder, run = setup(tmp_path, monkeypatch, unit)
    calls = []
    def interrupt(body):
        calls.append(True)
        raise KeyboardInterrupt
    with deepseek.simulated(interrupt):
        with pytest.raises(KeyboardInterrupt):
            run('run',cell,'--simulate')
        for _ in range(2):
            try:
                run('run',cell,'--simulate','--resume')
            except (ValueError,RuntimeError):
                pass
    assert calls==[True] and checkpoint(folder)['status']=='PAUSED'
    bill = live_budget.summary(root)
    assert bill['blocked'] and bill['reserved_calls']==1 and bill['estimated_cny'] is None


def test_p24_settled_then_unknown(tmp_path, monkeypatch):
    """Resume a settled acquisition, then lose the assessment response."""
    from mle_rec import ablation
    root, cell, folder, run = setup(tmp_path, monkeypatch, 'LIVE-C', ablation.BPR_SPACE)
    wire = Wire("LIVE-C")
    save = Store.save
    sent = []
    def crash(store,state,row,action,**details):
        save(store,state,row,action,**details)
        if action == "operation_result":
            raise KeyboardInterrupt
    def transport(body):
        phase = json.loads(body["messages"][1]["content"])["decision_stage"]
        sent.append(phase)
        if phase == "assess":
            raise KeyboardInterrupt
        return wire(body)
    with deepseek.simulated(transport):
        run("run",cell,"--simulate","--baseline-only")
        with monkeypatch.context() as patch:
            patch.setattr(Store,"save",crash)
            with pytest.raises(KeyboardInterrupt):
                run("run",cell,"--simulate","--resume")
        assert sent == ["acquire"] and not live_budget.summary(root)["blocked"]
        with pytest.raises(KeyboardInterrupt):
            run("run",cell,"--simulate","--resume")
        for _ in range(2):
            try:
                run("run",cell,"--simulate","--resume")
            except (RuntimeError,ValueError):
                pass
    assert sent == ["acquire","assess"] and checkpoint(folder)["status"]=="PAUSED"
    bill = live_budget.summary(root)
    assert bill["blocked"] and bill["reserved_calls"]==1 and bill["estimated_cny"] is None
    assert not history(folder)[-1]["trials"]


def test_p24_catalog_without_delivery_is_not_citable():
    from mle_rec.context import delivered_episodes
    a,b = "LIVE-C_17-0001", "LIVE-C_17-0002"
    entry = dict(tool="episode",status="OK",value=dict(id=a))
    ctx = dict(history_directory=[a,b],inquiry=dict(request=dict(parameters=dict(rounds=[1]))),
               action_evidence={"k":entry})
    assert delivered_episodes(ctx)=={a}
    assert not delivered_episodes(dict(ctx,action_evidence={}))
    entry["status"]="CLIPPED"
    assert not delivered_episodes(ctx)
    entry.update(status="OK",value=dict(id=b))
    assert not delivered_episodes(ctx)


def test_p24_inquiry_limits():
    from mle_rec import actions
    directory = ["LIVE-C_17-0001","LIVE-C_17-0002"]
    for bad in ([True],[0],[3],[1,1],[1,2,1],["1"]):
        with pytest.raises(ValueError):
            actions.check_inquiry("acquire",dict(rounds=bad,sufficiency="UNSURE",missing=[]),directory,0)
    with pytest.raises(ValueError):
        actions.check_inquiry("assess",dict(findings=[]),directory,2)


def test_invalid_indexed_call_stays_paused(tmp_path, monkeypatch):
    root, cell, folder, run = setup(tmp_path, monkeypatch, 'LIVE-C')
    dispatched = []
    def reject(body):
        reserved = live_budget.summary(root)
        assert reserved['reserved_calls'] == reserved['calls'] == 1
        dispatched.append(True)
        reply = dict(name='skills', purpose='Check local experience', parameters=dict(query='sampling'), refs=[2])
        return dict(model='deepseek-flash', usage=dict(prompt_tokens=90, completion_tokens=10, total_tokens=100),
                    choices=[dict(finish_reason='stop', message=dict(content=dump(reply)))])
    with deepseek.simulated(reject):
        run('run', cell, '--simulate')
        for _ in range(2):
            try:
                run('run', cell, '--simulate', '--resume')
            except (ValueError, RuntimeError):
                pass
    assert dispatched == [True] and checkpoint(folder)['status'] == 'PAUSED'
    bill = live_budget.summary(root)
    call, = bill['receipts']
    assert bill['blocked'] and not bill['reserved_calls'] and bill['known_tokens'] == 100
    assert call['status'] == 'INVALID_RESPONSE' and call['failure_code'] == 'ACTION_REF_UNKNOWN'
    assert call['settlement'] == 'ESTIMATED' and call['estimated_cny'] > 0
    row = history(folder)[-1]
    assert not row.get('operation_results') and not row.get('submission') and not row['trials']

class MultiWire(Wire):
    """Predeclared synthetic decisions, including history across distinct components."""
    def __init__(self, paired):
        super().__init__('LIVE-C')
        self.paired = paired

    def decide(self, v):
        answer = super().decide(v)
        if answer.get('name') != 'submit':
            return answer
        owner = v['champion_summary']['experiment_id'].rsplit('-', 1)[0]
        i = self.rounds[owner]
        if self.paired and owner == 'LIVE-C_17' and i < 3:
            return answer
        # One controlled direction per round. No metric-dependent selection.
        keys = [5, 10, 3] if not self.paired else [5, 10, 7]
        choice = v['change_index'][str(keys[i-1])]
        plan = answer['parameters']
        plan['change'] = choice
        plan['hypothesis'].update(target_component=choice['variable'],
            proposed_intervention='Change only the selected ' + choice['variable'],
            suspected_mechanism='A different scale or capacity can shift gradient magnitudes.',
            predicted_outcomes=['Gradient magnitude changes.', 'Search NDCG@10 increases.'])
        return answer


@pytest.mark.parametrize('paired', [False, True])
def test_d5_cycle(tmp_path, monkeypatch, paired):
    from mle_rec import ablation, live_cycle
    root, cell, folder, run = setup(tmp_path, monkeypatch, 'LIVE-C', ablation.BPR_SPACE)
    wire = MultiWire(paired)
    with deepseek.simulated(wire):
        run('run', cell, '--simulate', '--baseline-only')
        assert not wire.calls
        run('run', cell, '--simulate', '--resume')
    state, rows = checkpoint(folder), history(folder)
    assert state['status']=='COMPLETED', (state['reason'],rows[-1].get('llm_calls', [])[-1:])
    assert len(rows) == 7 and len(live_cycle.available(rows)) >= 6
    from copy import deepcopy
    for row in rows[1:]:
        assert [s["name"] for s in row["actions"][:2]] == ["acquire","assess"]
        assert all(c["correct"] for c in row["fact_checks"])
    altered = deepcopy(rows[3])
    altered["fact_checks"][0]["correct"] = False
    with pytest.raises(ValueError, match="fact audit drift"):
        live_cycle.check_stages(state["study"]["comparison"],altered,rows)
    view = rows[3]["actions"][1]["context"]
    args = deepcopy(rows[3]["actions"][2]["context"]["inquiry"]["assessment"]["parameters"])
    a,b = args["findings"]
    a["ref"],b["ref"] = b["ref"],a["ref"]
    assert all(not c["checks"]["reference"] for c in live_cycle.grade(view,args))
    targets = [r['change']['variable'] for r in rows[1:4]]
    assert targets == (['NEGATIVE_SAMPLING_EXPONENT']*2+['DIM'] if paired else
                       ['DIM','INIT_STD','NEGATIVE_SAMPLING_EXPONENT'])
    for row in rows[1:4]:
        assert row['verification']['G3']['status']=='PASS'
        assert [x['seed'] for x in row['trials']]==[42,43,44]
        parent, change = rows[row['parent_iteration']], row['change']
        assert row['changed_files']==[change['file']]
        assert row['research_trace']['hypothesis']['target']==change['variable']
        if change['file']=='bpr_mf.py':
            assert row['method']==parent['method']
            assert row['numeric_settings']['bpr_mf.py']==dict(parent['numeric_settings']['bpr_mf.py'],
                                                              **{change['variable']:change['value']})
            assert all(row['sampling_witnesses'][k]['initial']!=parent['sampling_witnesses'][k]['initial']
                       for k in ('42','43','44'))
        else:
            assert row['numeric_settings']==parent['numeric_settings']
    run('seal')
    run('report','--output',tmp_path/'report')
    report,=read(tmp_path/'report'/'development.json')['campaigns']
    assert report['synthetic'] and report['budget']['calls']==len(wire.calls) and not report['budget']['blocked']
    assert len(report['followup'])==(3 if paired else 1)
    if paired:
        assert report['validation_phase']=='PUBLISHED'
        assert set(report['budget']['roles'])=={'main','A','B'}
        for arm in report['validation_comparison']['arms'].values():
            assert arm['complete'] and [x['change']['variable'] for x in arm['decisions']]==['DIM','INIT_STD','DIM']
    else:
        assert [x['status'] for x in report['induction_windows']]==['INCOMPATIBLE_PAIRED_EVIDENCE']*2
        assert not any(v['operation']=='learn_skill_enhanced' for v in wire.calls)
        assert report['study_decision']=='NO_CANDIDATE' and set(report['budget']['roles'])=={'main'}

class LateWire(MultiWire):
    """R3 declines. A later window may summarize two prior sampling trials."""
    window = 5

    def decide(self, v):
        if v["operation"] == "learn_skill_enhanced":
            assert v["window"] == self.window
            assert sorted(x["fact"]["iteration"] for x in v["experiments"].values()) == [1,2,3]
            pair = {k:x for k,x in v["experiments"].items() if x["fact"]["iteration"] in (2,3)}
            assert len(pair) == 2
            return dict(method=dict(action="new", parents=[], tags=["sampling"],
                name="Check sampling against ranking",
                problem="Sampling changes do not guarantee improved ranking.",
                trigger="Repeated negative paired ranking evidence.",
                steps=["Review the effect of NEGATIVE_SAMPLING_EXPONENT on training frequency.",
                       "Compare subgroup recall and paired ranking before reusing the intervention."],
                interpretation="Both sampling interventions reduced paired ranking.",
                prediction="A smaller change might reduce the degradation.",
                verification="Measure paired NDCG@10 on independent seeds.",
                limitation="The observed changes may depend on training conditions.",
                reason="The earlier sampling changes were rejected.",
                observations=[2,3], counter_evidence=[], external_ids=[]))
        if v["operation"] == "reflect_enhanced" and v.get("may_learn"):
            if v["outcome"]["experiment_id"].endswith(("0005", "0006")):
                assert "abstention_reason" in v["feedback"]
                result = Wire.decide(self, v)
                result["OBSERVED_FACT"] = [int(i) for i,k in v["evidence_index"].items()
                                            if k.endswith(":all:search")]
                return result
            result = Wire.decide(self, v)
            result["skill_decision"] = dict(choice="DECLINE_INDUCTION", reason="No matching prior target.")
            result["negative_evidence"] = dict(scope="REUSABLE",
                reason="The failures suggest a conditional caution pending further evidence.")
            return result
        answer = Wire.decide(self, v)
        if answer.get("name") == "submit":
            owner = v["champion_summary"]["experiment_id"].rsplit("-",1)[0]
            if owner == "LIVE-C_17" and self.rounds[owner] in (2,3):
                # Reuse the D5 paired fixture, shifted one round, never select by measurement.
                pair = {"plan_enhanced": answer["parameters"], "reflect_enhanced": {}}
                v15.sampling_plan(pair, self.rounds[owner]-2)
            if owner == "LIVE-C_17" and self.rounds[owner] == 1:
                plan = answer["parameters"]
                plan["change"] = v["change_index"]["5"]
                plan["hypothesis"].update(target_component="DIM", proposed_intervention="Change only DIM.")
            answer["parameters"]["hypothesis"]["predicted_outcomes"].insert(0,
                "NDCG@10 MEAN_GT 0.21604084681809776")
        return answer


def test_d52_late_cycle(tmp_path, monkeypatch):
    from mle_rec import ablation
    root, cell, folder, run = setup(tmp_path, monkeypatch, 'LIVE-C', ablation.BPR_SPACE)
    wire = LateWire(False)
    with deepseek.simulated(wire):
        run("run", cell, "--simulate", "--baseline-only")
        run("run", cell, "--simulate", "--resume")
    rows = history(folder)
    assert checkpoint(folder)["status"] == "COMPLETED", rows[-1].get("llm_calls", [])[-1:]
    assert len(rows)==7 and rows[5]["learned_output"]["method"]
    assert [x["iteration"] for x in rows[5]["learned_output"]["method"]["observations"]] == [2,3]
    assert sum(v["operation"]=="learn_skill_enhanced" for v in wire.calls)==1
    audit = rows[1]["research_trace"]["prediction_audit"]
    assert audit["threshold"] == "0.21604084681809776" and audit["reported"] == "CONTRADICTED"
    assert audit["verdict"] == "CONTRADICTED" and audit["consistency"] == "MATCH"
    assert rows[3]["research_trace"]["negative_evidence"]["scope"] == "REUSABLE"
    assert rows[3]["research_trace"]["negative_evidence"]["iterations"] == [1,2]
    assert "prediction_verdict" not in rows[5]["structured_reflection"]
    assert rows[5]["research_trace"]["negative_evidence"]["iterations"] == [1,2,3]
    run("seal")
    run("report","--output",tmp_path/"report")
    report, = read(tmp_path/"report"/"development.json")["campaigns"]
    assert [x["status"] for x in report["induction_windows"]] == ["DECLINE_INDUCTION", "CANDIDATE"]
    assert report["validation_phase"]=="PUBLISHED" and not report["budget"]["blocked"]
    assert [x["iteration"] for x in report["followup"]] == [6]




@pytest.mark.parametrize("profile", ["skill_review", "intent_review"])
def test_terminal_skill_review_resume(tmp_path, monkeypatch, profile):
    """Real Harness, CPU jobs and A/B. No R7, no repeat on a boundary interruption."""
    from pathlib import Path

    class FinalWire(LateWire):
        window = 6

        def decide(self, view):
            answer = super().decide(view)
            if (view["operation"] == "reflect_enhanced" and view.get("may_learn")
                    and view["outcome"]["experiment_id"].endswith("0005")):
                answer["skill_decision"] = dict(choice="DECLINE_INDUCTION",
                                               reason="Defer until the next review opportunity.")
            return answer

    fixture(tmp_path)
    root, public = tmp_path/"b", tmp_path/"public"
    config = Path(__file__).resolve().parents[1]/"configs/experiments"/(profile + ".yaml")

    def run(*args):
        monkeypatch.setattr(sys, "argv", ["study_runner.py", "--root", str(root), *map(str, args)])
        cli.main()

    run("freeze", public/"task.json", "--commitment", public/"commitment.json", "--experiment", config, "--simulate")
    cell = "LIVE-C_17"
    folder = root/"arms"/cell/cell
    wire = FinalWire(False)
    breaks = ["reserved", "a_done"]

    def pause(stage):
        if breaks and stage == breaks[0]:
            breaks.pop(0)
            raise KeyboardInterrupt

    monkeypatch.setattr(paired_cycle, "checkpoint", pause)
    with deepseek.simulated(wire):
        run("run", cell, "--simulate", "--baseline-only")
        for _ in range(2):
            with pytest.raises(KeyboardInterrupt):
                run("run", cell, "--simulate", "--resume")
            assert live_budget.summary(root)["calls"] == len(wire.calls)
        run("run", cell, "--simulate", "--resume")
    records = history(folder)
    assert len(records) == 7 and not breaks
    assert sum(c["operation"] == "learn_skill_enhanced" for c in wire.calls) == 1
    assert [x["iteration"] for x in records[6]["learned_output"]["method"]["observations"]] == [2, 3]
    evidence = records[3]["research_trace"]["negative_evidence"]
    assert evidence["iterations"] == [1] and evidence["eligible_iterations"] == [1, 2]
    assert evidence["facts"][0]["parent_commit"] == records[0]["git_commit"]
    assert evidence["knowledge"] == "TRANSFER_HYPOTHESIS"
    if profile == "intent_review":
        assert evidence["facts"][0]["target"] == "DIM"
        assert evidence["facts"][0]["measurement"] == records[1]["research_trace"]["intent_audit"]["measurement"]
        assert records[6]["research_trace"]["intent_audit"]["execution"] == "NOT_MEASURED"
    run("seal")
    run("report", "--output", tmp_path/"report")
    report, = read(tmp_path/"report/development.json")["campaigns"]
    assert [x["status"] for x in report["induction_windows"]] == [
        "DECLINE_INDUCTION", "DECLINE_INDUCTION", "CANDIDATE"]
    assert report["validation_phase"] == "PUBLISHED" and not report["budget"]["blocked"]
    assert report["followup"] == [] and report["skill_review"]["opportunities"] == 0
    assert set(report["budget"]["roles"]) == {"main", "A", "B"}


class PartialWire(LateWire):
    def decide(self, view):
        reply = super().decide(view)
        if view["operation"] == "reflect_enhanced":
            eid = view["outcome"]["experiment_id"]
            if eid == "LIVE-C_17-0001":
                del reply["prediction_verdict"]
            if eid == "LIVE-C_17-0003":
                reply["negative_evidence"]["scope"] = "DISCARD_THIS_INVALID_SCOPE"
                reply["skill_decision"]["choice"] = "REQUEST_INDUCTION"
        return reply


def test_d54_partial_resume(tmp_path, monkeypatch):
    """Interrupt after settlement of the partial R3. Never resend or consume its request."""
    from mle_rec import ablation, research_trace
    root, cell, folder, run = setup(tmp_path, monkeypatch, 'LIVE-C', ablation.BPR_SPACE)
    wire = PartialWire(False)
    save = Store.save
    def interrupt(store, state, row, action, **details):
        save(store, state, row, action, **details)
        if (action == "operation_result" and row["iteration"] == 3 and row["campaign_id"] == cell
                and details["operation"] == "reflect_enhanced"):
            raise KeyboardInterrupt
    with deepseek.simulated(wire):
        run("run", cell, "--simulate", "--baseline-only")
        with monkeypatch.context() as patch:
            patch.setattr(Store, "save", interrupt)
            with pytest.raises(KeyboardInterrupt):
                run("run", cell, "--simulate", "--resume")
        interim = live_budget.summary(root)
        assert interim["calls"] == len(wire.calls) and not interim["blocked"]
        assert interim["receipts"][-1]["reflection_audit"]["status"] == "PARTIAL"
        run("run", cell, "--simulate", "--resume")
    rows = history(folder)
    assert checkpoint(folder)["status"] == "COMPLETED" and len(rows) == 7
    assert "DISCARD_THIS_INVALID_SCOPE" not in dump(rows)
    assert rows[1]["research_trace"]["prediction_audit"]["consistency"] == "UNREPORTED"
    assert rows[1]["structured_reflection"]["INCONCLUSIVE"]
    r = rows[3]
    assert len(r["trials"]) == 3 and "learned_output" not in r
    f = r["structured_reflection"]
    assert f["assessment_errors"] == {"negative_evidence":"NEGATIVE_EVIDENCE_LABEL_ENUM"}
    assert f["skill_decision"]["choice"] == "REQUEST_INDUCTION" and "request_skill" not in f
    assert "negative_evidence" not in r["research_trace"] and f["prediction_verdict"] == "CONTRADICTED"
    assert sum(v["operation"] == "reflect_enhanced" and v["outcome"]["experiment_id"] == r["experiment_id"]
               for v in wire.calls) == 1
    assert sum(v["operation"] == "learn_skill_enhanced" for v in wire.calls) == 1
    assert rows[5]["learned_output"]["method"] and "prediction_verdict" not in rows[5]["structured_reflection"]
    run("seal")
    run("report","--output",tmp_path/"report")
    report, = read(tmp_path/"report"/"development.json")["campaigns"]
    assert report["validation_phase"] == "PUBLISHED" and not report["budget"]["blocked"]
    assert report["budget"]["calls"] == len(wire.calls)
    assert [x["status"] for x in report["induction_windows"]] == ["INCOMPLETE_ASSESSMENT", "CANDIDATE"]
    assert [x["iteration"] for x in report["reflection_assessments"] if x["status"] == "PARTIAL"] == [1,3]
    r["llm_calls"][-1]["reflection_audit"]["status"] = "COMPLETE"
    with pytest.raises(ValueError):
        research_trace.check_calls(checkpoint(folder), r)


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


def test_p22_design_cycle(tmp_path, monkeypatch):
    from mle_rec import ablation, sampling
    root, cell, folder, run = setup(tmp_path, monkeypatch, "LIVE-C", ablation.BPR_SPACE)
    wire = DesignWire("LIVE-C")
    with deepseek.simulated(wire):
        run("run", cell, "--simulate", "--baseline-only")
        run("run", cell, "--simulate", "--resume")
    state, rows = checkpoint(folder), history(folder)
    assert state["status"] == "COMPLETED", (state["reason"],rows[-1].get("llm_calls", [])[-1:])
    assert len(rows) == 7 and rows[0]["method"] == sampling.DEFAULT
    for key, r in zip(sampling.DESIGNS, rows[1:4], strict=True):
        assert r["research_trace"]["hypothesis"]["target"] == key
        assert set(r["structured_proposal"]["novelty_check"]["related_experiment_ids"]) == {
            item["experiment"] for item in r["fact_checks"]}
        assert r["changed_files"] == [sampling.FILE]
        assert r["method"][key] == ablation.canonical(r["change"])["value"]
        assert [t["seed"] for t in r["trials"]] == [42,43,44]
        assert all(r["verification"][g]["status"] == "PASS" for g in ("G0","G1","G2","G3"))
        assert r["structured_reflection"]
    run("seal")
    run("report","--output",tmp_path/"report")
    report, = read(tmp_path/"report"/"development.json")["campaigns"]
    assert report["synthetic"] and report["budget"]["calls"] == len(wire.calls)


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


@pytest.mark.parametrize("condition",["M0","M1","M2"])
def test_p23_campaign(tmp_path,monkeypatch,condition):
    from mle_rec import ablation
    root,cell,folder,run=setup(tmp_path,monkeypatch,"LIVE-C",ablation.BPR_SPACE,condition)
    spec=read(root/"batch.json")
    assert set(spec["runtime"]["budget"]["roles"])=={"main"}
    assert spec["wall"]==6120
    wire=MemoryWire(condition)
    with deepseek.simulated(wire):
        run("run",cell,"--simulate","--baseline-only")
        run("run",cell,"--simulate","--resume")
    state,rows=checkpoint(folder),history(folder)
    assert state["status"]=="COMPLETED", (state["reason"],rows[-1].get("llm_calls",[])[-1:])
    assert len(rows)==7 and not state["skill_snapshot"]
    assert all(len(r["trials"])==3 for r in rows[1:4])
    assert all(r["promotion_status"]=="SKIPPED" for r in rows[4:])
    run("seal")
    run("report","--output",tmp_path/"report")
    assert live_budget.summary(root)["calls"]==len(wire.calls)
