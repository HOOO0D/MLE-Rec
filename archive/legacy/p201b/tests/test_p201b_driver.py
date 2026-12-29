"""Offline P20.1-B transport, policy and input guard tests. No P7 data, workers or online service."""
import json

import pytest

from acceptance import p201b_dry as dry
from mle_rec import actions, deepseek, learned, live_budget, paper_evidence, sampling, scoring, sources
from mle_rec.diagnostics import P7_VERSION
from mle_rec.schemas import dump, write
from mle_rec.skills import digest


def test_explicit_paper_choice(tmp_path):
    with pytest.raises(ValueError, match='explicit'):
        dry.papers('LIVE-B', False, None, None, None)
    with pytest.raises(ValueError, match='only'):
        dry.papers('LIVE-C', True, None, None, None)
    snapshot, mapping, origin = dry.papers('LIVE-B', True, None, None, None)
    assert origin == 'fixture'
    path, fields = tmp_path/'fixture.json', tmp_path/'mapping.json'
    write(path, dump(snapshot))
    write(fields, dump(mapping))
    for pin in (snapshot['sha256'], '0'*64):
        for mode in (True, False):
            with pytest.raises(ValueError):
                dry.papers('LIVE-B', mode, path, pin, fields)
    for change in (dict(paper_method='Unknown method'), dict(paper_conditions=mapping['paper_method']),
                   dict(external_claim='No such quote'), dict(query='unknown'), dict(extra='other')):
        with pytest.raises(ValueError):
            dry.check_mapping(dict(mapping, **change), snapshot['payload']['fragment']['text'])
    with pytest.raises(ValueError, match='fresh'):
        dry.run('LIVE-A', tmp_path, tmp_path/'public')


def context(unit):
    settings = {scoring.MODEL: dict(DIM=32, INIT_STD=.1)}
    ctx = dict(task_specification=dict(task_type='next_rating_basket', backbone_name='BPR-MF',
               dataset_name='synthetic', primary_metric='NDCG@10', metric_direction='maximize',
               secondary_metrics=['Recall@10', 'Hit@10'], random_seeds=[42, 43, 44]),
               champion_summary=dict(experiment_id=unit+'_17-0000', primary_metric=.2, secondary_metrics={}),
               remaining_budget=dict(iterations=4), retrieved_memory=dict(experiments=[]), active_skills=[],
               backbone_structure={scoring.MODEL: dict(editable=settings[scoring.MODEL])})
    if unit == 'LIVE-A':
        ctx.update(score_contract=dict(scoring.contract(scoring.DOT), dimension=32, batch_size=8, items=32))
    else:
        method = sampling.DEFAULT
        ctx.update(step=1, observation_protocol=P7_VERSION, action_evidence={},
                   tools=dict(submit='', abstain='', diagnose='', memory='', search=''),
                   method_evidence=paper_evidence.VERSION, legal_changes=sampling.options(method),
                   training_contract=sampling.contract(dict(method=method, numeric_settings=settings,
                                                          method_sha256=sampling.method_hash(method))))
    return ctx


def complete(wire, ctx):
    provider = deepseek.DeepSeek(dict(protocol='p7-v15', role='main', runtime=dict(version='p201-a',
                                unit=wire.unit, live=False, provider=deepseek.profile())))
    op = deepseek.PLAN if wire.unit == 'LIVE-A' else actions.OP
    receipt = provider.reserve(op)
    receipt.update(cache_partition=next(iter(wire.roles)), reserved_input=live_budget.INPUT,
                   reserved_output=live_budget.OUTPUT)
    with deepseek.simulated(wire):
        result = provider.complete(op, ctx)
    return result, receipt


def test_score_and_numeric_wire_and_receipts():
    wire = dry.Wire('LIVE-A', digest('synthetic'))
    receipts, proposals = [], []
    for n in range(1, 6):
        result, receipt = complete(wire, context('LIVE-A'))
        if 'change' in result:
            proposals.append((n, result['change']['variable']))
        receipts.append(dict(receipt, role='main', id=n, iteration=n, settlement='ESTIMATED'))
    assert proposals == [(1, 'score'), (3, 'INIT_STD')]
    assert all(0 < e['body_bytes'] <= e['reserved_input']-1024 for e in wire.calls)
    for hidden in ('EV:champion', 'LIVE-A_17', 'p201_', 'hypothesis', 'numeric_settings'):
        assert hidden not in dump(wire.calls)
    bill = dict(calls=5, receipts=receipts, live=False, blocked=False, actual_cny=None)
    wire.reconcile(bill)
    receipts[-1]['body_sha256'] = '0'*64
    with pytest.raises(ValueError, match='drift'):
        wire.reconcile(bill)
    with pytest.raises(ValueError):
        wire.reconcile(dict(bill, blocked=True))
    with pytest.raises(ValueError):
        wire(dict(user_id=next(iter(wire.roles)), messages=[{}, dict(content=json.dumps({'operation': deepseek.PLAN}))],
                  tools=['unsupported']))


def test_paper_read_abstention_and_local_contrasts():
    snapshot, mapping, _ = dry.papers('LIVE-B', True, None, None, None)
    wire = dry.Wire('LIVE-B', digest('fixture'), mapping)
    for n in range(1, 4):
        ctx = context('LIVE-B')
        tool = sources.SourceTool(dict(version=sources.VERSION, mode='snapshot', snapshot=snapshot,
                                       sources=[paper_evidence.SOURCE]))
        for step in range(1, 6):
            ctx['step'] = step
            result, _ = complete(wire, ctx)
            name, args = result['name'], result['parameters']
            if name in ('submit', 'abstain'):
                break
            obs = dict(tool=name, status='OK')
            if name == 'memory':
                eid = 'LIVE-B_17-0001'
                ctx['retrieved_memory']['experiments'] = [dict(id=eid, decision='REJECTED',
                    applicability='SAME_SCOPE', hypothesis='Tilt', modification='First trial',
                    evidence_id='EV:memory:'+digest(eid)[:20])]
            elif name == 'diagnose':
                obs['value'] = dict(experiment='LIVE-B_17-0000', decision='BASELINE', gates={}, seeds={})
            elif name == 'search':
                ctx['untrusted_hits'] = tool.search(dict(args, purpose=result['purpose']))
                del ctx['tools']['search']
                ctx['tools']['read'] = ''
            elif name == 'read':
                ctx.update(read_status='OK', external_evidence=[tool.read(args)])
                del ctx['tools']['read']
            else:
                pytest.fail('unplanned tool')
            ctx['action_evidence']['EV:action:'+str(step)*24] = obs
        assert snapshot['payload']['fragment']['evidence_id'] in result['evidence_ids']
        if n == 2:
            assert name == 'abstain' and 'replication' in result['purpose']
        else:
            assert name == 'submit' and args['change']['value'] == (1. if n == 1 else -1.)
            if n == 3:
                assert args['novelty_check']['related_experiment_ids'] == [eid]
                assert 'EV:memory:'+digest(eid)[:20] in result['evidence_ids']
    assert mapping['paper_method'] not in dump(wire.calls)
    missing = dict(ctx, read_status='UNAVAILABLE', external_evidence=[])
    assert dry.active_decision('LIVE-B', 3, missing, mapping)['name'] == 'abstain'


def test_induction_boundary_and_no_forced_positive():
    v = dict(operation=deepseek.REFLECT, evidence_index={'2': 'EV:champion'})
    assert not dry.decision('LIVE-C', 'main', 2, v, None).get('request_skill')
    v['may_learn'] = True
    assert dry.decision('LIVE-C', 'main', 3, v, None)['request_skill']
    for role, n in [('A', 3), ('B', 3), ('main', 2), ('main', 6)]:
        with pytest.raises(ValueError):
            dry.decision('LIVE-C', role, n, v, None)
    assert dry.decision('LIVE-C', 'main', 3, dict(operation=learned.OP, experiments={}), None) == {'method': None}
    assert dry.prior_result(dict(retrieved_memory=dict(experiments=[dict(decision='SKIPPED')]))) is None
