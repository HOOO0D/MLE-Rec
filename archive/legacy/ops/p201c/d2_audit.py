"""D2. Offline evidence-flow audit of the two paused LIVE-C histories only."""
from contextlib import closing
from copy import deepcopy
import importlib
import json
import os
from pathlib import Path
import sqlite3
from statistics import fmean
import sys
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import d1_replay as replay

D1 = '8664366f523d94b1a0ade5baa788675d854644d4cf452d7b61bab452cc1af33f'
KNOWLEDGE = {
    'cv': '56fd36bb1535ad481cf0c5cd810ca737a9c6db62430e532e64c2062e395be701',
    'cw': '98fc72b5dc36fdf002bd10876d2467ed2f8fffe80b118673102c9dc039647ed7',
}
SEEDS = ['42', '43', '44']
PRIMARY = 'NDCG@10'
QUERY = 'prior negative sampling experiments and Search outcomes'


def readonly(event, args):
    if event == 'open' and args[0] != os.devnull:
        flags = args[2] or 0
        if flags & (os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC):
            raise PermissionError('audit is read only')
    if event in ('os.mkdir', 'os.remove', 'os.rename', 'os.rmdir'):
        raise PermissionError('audit is read only')


def prepare():
    if not __debug__ or not (sys.flags.isolated and sys.flags.no_site and sys.dont_write_bytecode):
        raise RuntimeError('run with -I -B -S and assertions enabled')
    sys.addaudithook(readonly)
    assert replay.d1_build.build() == D1  # verify existing source, never create it
    import live_a as verifier
    for alias, pin, *_ in replay.CASES:
        verifier.SOURCE = replay.source_root(alias, pin) / 'source'
        verifier.CANDIDATE = pin
        verifier.verify_source()

    def deny_process(event, args):
        if event in ('subprocess.Popen', 'os.system', 'os.spawn', 'os.exec'):
            raise PermissionError('no processes during audit')
    sys.addaudithook(deny_process)


def immutable(path, pin):
    from mle_rec.schemas import fingerprint
    assert path.resolve() == path and fingerprint(path) == pin
    assert not any(Path(str(path) + ext).exists() for ext in ('-wal', '-journal'))
    return path.as_uri() + '?mode=ro&immutable=1'


def measurements(folder, state, row):
    from mle_rec import observations, sampling
    from mle_rec.schemas import fingerprint
    observations.verify(folder, state, row)
    assert row['method_sha256'] == sampling.method_hash(row['method'])
    source = Path(row['source'])
    assert folder in source.resolve().parents and source.resolve() == source
    sampling.verify_method(source, row['method'], row['method_sha256'])
    scores = {str(t['seed']): t['metrics'] for t in row['trials']}
    assert list(scores) == SEEDS
    result = {}
    for key, metrics in scores.items():
        diag = row['diagnostics'][key]
        for stage, field in [('train', 'train_artifact'), ('evaluate', 'eval_artifact')]:
            job, = [a for a in row['attempts'] if a['stage'] == stage and str(a['seed']) == key]
            directory = (folder / diag[field]).resolve().parent
            path = directory / 'output.json'
            assert path == path.resolve() and directory == Path(job['directory'])
            assert job['status'] == 'OK' and job['exit_code'] == 0
            assert fingerprint(path) == job['output_sha256']
            output = json.loads(path.read_bytes())
            assert output['method_sha256'] == job['method_sha256'] == row['method_sha256']
            if stage == 'train':
                witness = row['sampling_witnesses'][key]
                assert output['sampling_witness'] == witness
            else:
                assert output['metrics'] == metrics
        groups = diag['evaluation_diagnostics']['groups']
        result[key] = dict(metrics, frequency=witness['mean_train_frequency'],
                           head=groups['head']['recall'], tail=groups['tail']['recall'])
    return dict(exponent=row['method']['exponent'], per_seed=result,
                means={k: fmean(v[k] for v in result.values()) for k in result['42']})


def assessment(row, data, parent):
    """Manual mapping of these two pinned predictions only. No general NLP inference."""
    proposal = row['structured_proposal']
    h = proposal['hypothesis']
    i = row['iteration']
    sign = {1: 1, 2: -1}[i]
    assert row['change'] == proposal['change'] and row['change']['variable'] == h['target_component']
    assert row['change']['value'] == data['exponent'] == {1: .5, 2: -1}[i]
    assert row['execution_status'] == 'SUCCESS' and row['promotion_status'] == 'REJECTED'
    assert row['verification']['G4']['failed_checks'] == ['paired_search']
    assert row['research_trace']['expected_observation'] == h['predicted_outcomes']
    assert not row['research_trace']['cited_experiments'] and not proposal['novelty_check']['related_experiment_ids']
    paired = {s: {k: v - parent['per_seed'][s][k] for k, v in data['per_seed'][s].items()} for s in SEEDS}
    trace = row['research_trace']
    assert trace['observed']['search_ndcg_delta'] == fmean(v[PRIMARY] for v in paired.values())
    assert trace['observed']['mean_train_frequency_delta'] == fmean(v['frequency'] for v in paired.values())
    counts = dict(frequency_direction=sum(v['frequency'] * sign > 0 for v in paired.values()),
                  ndcg_gain_ge_0_001=sum(v[PRIMARY] >= .001 for v in paired.values()),
                  tail_gain_ge_0_001=sum(v['tail'] >= .001 for v in paired.values()) if i == 2 else None)
    assert counts == dict(frequency_direction=3, ndcg_gain_ge_0_001=0, tail_gain_ge_0_001=0 if i == 2 else None)
    assert row['hypothesis'] == h['observation'] + ' ' + h['suspected_mechanism']
    assert not row['confirmation'] and not row['memory_retrieval']['provided']
    assert not any(t['provided'] or t['cited'] for t in row['retrievals'])
    assert not any(a['stage'] == 'confirm' for a in row['attempts'])
    return dict(predictions=h['predicted_outcomes'], falsifiers=h['falsification_conditions'],
                mechanism=h['suspected_mechanism'], intervention=h['proposed_intervention'],
                novelty=proposal['novelty_check']['difference_from_prior_attempts'],
                paired_deltas=paired, meeting_prediction=counts, trace=trace['observed'],
                trace_labels={k: trace['interpretation'][k] for k in ('mean_train_frequency', 'search_ndcg')},
                local_gates={k: v['status'] for k, v in row['verification'].items()},
                failed_checks=row['verification']['G4']['failed_checks'],
                prior_experiments_cited=trace['cited_experiments'])


def projection(ctx, op):
    from mle_rec import egress
    return egress.outbound(op, ctx, 'LIVE-C', 'main', True)


def requests(source, arm, folder, row, baseline):
    from mle_rec import actions, deepseek
    from mle_rec.schemas import fingerprint
    prompts = importlib.import_module(source.__package__ + '.deepseek')
    directory = folder / row['experiment_id']
    action = row.get('action_view') or json.loads((directory / 'research_context_actions.json').read_bytes())
    result, contexts = [], []
    for n, call in enumerate(row['llm_calls']):
        op = call['operation']
        if op == actions.OP:
            ctx = replay.prefix(action, row['actions'], n)
            contexts.append(ctx)
        else:
            assert op == deepseek.REFLECT
            path = directory / f'reflection_context_{n}.json'
            assert fingerprint(path) == row['reflection_context']['sha256']
            ctx = json.loads(path.read_bytes())
        public = source._wire(arm, call, ctx)
        d1 = projection(ctx, op)
        assert public['champion_summary']['primary_metric'] == baseline['primary_metric']
        assert not any(public[k] for k in ('recent_experiments', 'retrieved_memory', 'active_skills'))
        receipt = dict(call=call['id'], body_sha256=call['body_sha256'], operation=op,
                       bytes=call['body_bytes'], status=call['status'], fields=sorted(public),
                       champion=public['champion_summary'], recent=[], retrieved={}, skills=[])
        if op == actions.OP:
            step = row['actions'][n]
            assert all(public[k] == d1[k] for k in public if k != 'tools')
            assert 'Use memory to check' in prompts.instruction(op, public)
            assert 'Use memory to check' in deepseek.instruction(op, d1)
            evidence = public['action_evidence']
            assert 'history' not in public['tools']
            for entry in evidence.values():
                if entry['tool'] == 'diagnose':
                    diag = entry['value']
                    assert diag['experiment'] == baseline['experiment_id'] and sorted(diag['seeds']) == SEEDS
                    for t in baseline['trials']:
                        k = str(t['seed'])
                        shown = diag['seeds'][k]
                        assert shown['search'] == t['metrics']
                        assert shown['groups'] == baseline['diagnostics'][k]['evaluation_diagnostics']['groups']
                        assert shown['sampling']['mean_train_frequency'] == baseline['sampling_witnesses'][k]['mean_train_frequency']
                    receipt.update(diagnosed=diag['experiment'], diagnosis_fields=sorted(diag['seeds']['42']))
            receipt.update(menu=sorted(public['tools']), choices=[c['value'] for c in public['legal_changes']],
                           visible=step['visible'], cited=step.get('cited', []), action=step.get('name'),
                           outcome=step['status'], tools_left=public['remaining_budget']['tools'],
                           decisions_left=public['remaining_budget']['decisions'], memory_prompt=True)
            if call['status'] == 'OK':
                params = row['operation_results'][call['key']]['parameters']
                if step['name'] == 'diagnose':
                    assert params == {'id': 'EV:champion'}
                if step['name'] == 'submit':
                    assert params == row['structured_proposal']
                    diag_id, = [k for k, v in evidence.items() if v['tool'] == 'diagnose']
                    assert step['cited'] == ['EV:champion', diag_id]
        else:
            assert public == d1
            outcome = public['outcome']
            assert outcome['scores_by_seed'] == {str(t['seed']): t['metrics'] for t in row['trials']}
            assert outcome['change'] == row['change'] and outcome['hypothesis'] == row['hypothesis']
            assert json.loads(row['reflection']) == row['structured_reflection']
            missing = ['training_diagnostics', 'gradient_statistics', 'embedding_statistics', 'evaluation_diagnostics']
            assert all(not public[k] for k in missing)
            assert all(not any(t['availability_status'] == 'AVAILABLE' for t in ctx[k]) for k in missing)
            assert not set(public) & {'tools', 'search_reference', 'action_evidence', 'experiment_comparison'}
            assert set(public['evidence_index'].values()) == {
                'EV:champion', 'EV:' + row['experiment_id'] + ':all:data', 'EV:' + row['experiment_id'] + ':all:gates'}
            gates = public['verification'][0]['value']
            assert set(gates) == {'G0', 'G1', 'G2', 'G3'}
            receipt.update(outcome_fields=sorted(outcome), decision=outcome['promotion_status'],
                           failure=outcome['failure_type'], mechanism=outcome['mechanism_review'],
                           visible_gates=gates, empty=missing, index=public['evidence_index'],
                           cited=row['structured_reflection']['OBSERVED_FACT'],
                           agent_interpretation=row['structured_reflection']['INTERPRETATION'],
                           uncertainty=row['structured_reflection']['INCONCLUSIVE'])
        result.append(receipt)
    return result, contexts


def probe(alias, db, folder, task, state, rows, row, start, path):
    """Counterfactual from a real action prefix. No writes, worker, billing or provider."""
    def module(name):
        return importlib.import_module(alias + '.' + name)
    actions, skills = module('actions'), module('skills')
    egress, provider = module('egress'), module('deepseek')
    i = row['iteration']
    cutoff = row['retrievals'][0]['filters']['cutoff'] if row.get('retrievals') else state['retrieval_cutoff']
    scope = dict(state, active=i, retrieval_cutoff=cutoff)
    assert module('retrieval').mode(scope) == 'legacy'
    memory = SimpleNamespace(db=db, base=folder.parent, skills=skills.SkillLibrary(db))
    earlier = {j: r for j, r in enumerate(rows[:i])}
    manager = SimpleNamespace(task=task, root=folder, memory=memory, state=scope,
                              db=SimpleNamespace(get=earlier.__getitem__, save=lambda *a, **kw: None))
    current = {k: row[k] for k in ('iteration', 'experiment_id', 'parent_commit', 'parent_iteration', 'protocol_hash')}
    current['phase'] = 'PROPOSAL'
    ctx = deepcopy(start)
    assert ctx['remaining_budget']['tools'] >= len(path)
    assert ctx['remaining_budget']['decisions'] >= len(path) + 1
    target = rows[i-1]['experiment_id']
    ref = 'EV:champion'
    results = []
    call = row['llm_calls'][ctx['step']-1]

    def local_only(m, r, name, request, fn, *, local):
        value = fn(None)
        local[name] = dict(seconds=0, requests=0, bytes=actions.size(value))
        return value

    def public():
        return egress.outbound(actions.OP, ctx, 'LIVE-C', 'main', True)

    assert 'history' not in public()['tools']
    unavailable = module('retrieval').Document('experiments', target, {}, '').evidence_id
    for name in ('diagnose', 'compare'):
        try:
            actions.validate(dict(name=name, purpose='Review previous evidence', parameters=dict(id=unavailable),
                                  evidence_ids=[unavailable]), public())
        except ValueError as error:
            assert str(error) == 'unknown action evidence'
        else:
            raise AssertionError('prior ID was usable without retrieval')
    for name in path:
        view = public()
        assert name in view['tools']
        params = dict(query=QUERY) if name == 'memory' else dict(id=ref)
        act = dict(name=name, purpose='Review earlier Search evidence', parameters=params, evidence_ids=[ref])
        if alias == 'mle_rec':
            wire = provider.indexed_reply(act, view['action_index'])
            assert replay.check_action(ctx, view, wire, task) == act
        else:
            provider._validate(actions.OP, view, act, ctx)
        actions.validate(act, ctx)
        identity = [row['experiment_id'], row['parent_commit'], ctx['step'] - 1,
                    state['campaign_hash'], row['protocol_hash'], skills.digest(ctx['training_contract'])]
        step = dict(id=skills.digest(identity)[:24], input=skills.digest(ctx))
        with patch.object(actions.literature, 'run_step', local_only):
            actions.observe(manager, current, rows[0], ctx, step, act)
        assert step['status'] == 'OK'
        ctx = current['action_view']
        ctx['step'] += 1
        remaining = ctx['remaining_budget']
        for key in ('steps', 'tools', 'decisions', 'calls'):
            remaining[key] -= 1
        ctx['tools'] = actions.menu(scope, ctx, remaining)
        assert actions.size(ctx) <= task.context_bytes and 'submit' in ctx['tools']
        after = public()
        record = dict(action=name, local_bytes=step['bytes'], context_bytes=actions.size(ctx),
                      tools_left=remaining['tools'], decisions_left=remaining['decisions'])
        if alias == 'mle_rec':
            record['d1_request_bytes'] = replay.body_size(after, call)
        if name == 'memory':
            found = after['retrieved_memory']['experiments']
            assert sorted(v['id'] for v in found) == [r['experiment_id'] for r in rows[1:i]]
            match, = [v for v in found if v['id'] == target]
            raw, = [v for v in ctx['retrieved_memory']['experiments'] if v['id'] == target]
            assert raw['interpretation'] == earlier[i-1]['reflection'][:160] and 'interpretation' not in match
            assert match['validation_delta'] == earlier[i-1]['delta']
            ref = match['evidence_id']
            assert 'history' in after['tools']
            record.update(returned=[v['id'] for v in found], public_fields=sorted(match),
                          local_fields=sorted(raw), target=target, delta=match['validation_delta'],
                          hypothesis_truncated=match['hypothesis'] != earlier[i-1]['hypothesis'])
        else:
            delivered = after['action_evidence']['EV:action:' + step['id']]['value']
            record.update(public_fields=sorted(delivered))
            if name == 'history':
                assert delivered == match
            elif name == 'compare':
                assert delivered['status'] == 'PAIRED_SEARCH' and sorted(delivered['per_seed_delta']) == SEEDS
                assert delivered['per_seed_delta'] == earlier[i-1]['comparisons'][state['baseline']]['per_seed_delta']
            else:
                seeds = delivered['seeds']
                assert sorted(seeds) == SEEDS
                for seed, value in seeds.items():
                    assert value['groups']['tail']['recall'] == earlier[i-1]['diagnostics'][seed][
                        'evaluation_diagnostics']['groups']['tail']['recall']
                record.update(seed_fields=sorted(seeds['42']))
        results.append(record)
    return dict(from_step=start['step'], cutoff=cutoff, direct_prior_id_rejected=True, observations=results)


def audit(case):
    from mle_rec import research_trace
    from mle_rec.schemas import TaskSpec
    alias, pin, batch, db_pin, *_ = case
    folder = replay.source_root(alias, pin) / 'C/arms/LIVE-C_17/LIVE-C_17'
    h, m = folder / 'harness.sqlite3', folder.parent / 'knowledge.sqlite3'
    h_uri, m_uri = immutable(h, db_pin), immutable(m, KNOWLEDGE[alias])
    verified = replay.replay(*case)
    source = sys.modules[alias + '.live_cycle']
    task = TaskSpec(**json.loads((folder / 'task.resolved.json').read_bytes()))
    result = dict(source_pin=pin, batch=batch, harness_sha256=db_pin, knowledge_sha256=KNOWLEDGE[alias],
                  request_count=verified['verified_requests'], last_error=verified['historical_failure'],
                  rounds=[], counterfactual=[])
    with closing(sqlite3.connect(h_uri, uri=True)) as db:
        db.execute('ATTACH DATABASE ? AS mem', (m_uri,))
        db.execute('PRAGMA query_only=ON')
        state = json.loads(db.execute('SELECT state FROM campaign WHERE id=1').fetchone()[0])
        rows = [json.loads(raw) for raw, in db.execute('SELECT record FROM experiments ORDER BY iteration')]
        assert len(rows) == dict(cv=2, cw=4)[alias] and state['champion'] == 0
        traces, champion = research_trace.verify(db, task, state, rows[:-1])
        assert champion == rows[0] and len(traces) == len(rows)-2
        assert db.execute('SELECT count(*) FROM mem.episodes').fetchone()[0] == len(rows)-1
        assert not db.execute('SELECT count(*) FROM mem.skills').fetchone()[0]
        failures = db.execute("""SELECT episode,kind,json_extract(data,'$.supporting_evidence.check')
                                 FROM mem.failures ORDER BY episode""").fetchall()
        assert failures == [(r['experiment_id'], 'PERFORMANCE_FAILURE', 'paired_search') for r in rows[1:-1]]
        result.update(failures=failures, verified_episodes=len(rows)-1,
                      baseline=measurements(folder, state, champion))
        arm = state['study']['comparison']
        for row in rows[1:]:
            calls, contexts = requests(source, arm, folder, row, champion)
            item = dict(iteration=row['iteration'], calls=calls, completed=row['phase'] == 'COMPLETED')
            if item['completed']:
                data = measurements(folder, state, row)
                item.update(measurements=data, assessment=assessment(row, data, result['baseline']))
            else:
                assert not row.get('trials') and not row.get('submission')
            result['rounds'].append(item)
            if row['iteration'] < 2:
                continue
            paths = [(contexts[0], ['memory', 'history', 'compare', 'diagnose'])]
            if item['completed']:
                paths.extend((contexts[-1], ['memory', name]) for name in ('compare', 'diagnose'))
            for start, path in paths:
                args = (db, folder, task, state, rows, row, start, path)
                before, after = probe(alias, *args), probe('mle_rec', *args)
                stripped = deepcopy(after)
                for step in stripped['observations']:
                    del step['d1_request_bytes']
                assert before == stripped
                result['counterfactual'].append(dict(after, iteration=row['iteration']))
    assert immutable(h, db_pin) == h_uri and immutable(m, KNOWLEDGE[alias]) == m_uri
    return result


def historical_reference():
    """Separate, already redacted LIVE-A report. No access from LIVE-C."""
    from mle_rec.schemas import fingerprint
    path = replay.d1_build.ROOT / 'runs/g-bdc2ec6de7/gate_audit.json'
    pin = 'bb15042b7c1150c779f69bf7db10af663e5edf8254169bad4730de982f7466ac'
    assert path.resolve() == path and fingerprint(path) == pin
    report = json.loads(path.read_bytes())
    return dict(sha256=pin, feedback=[{k: item[k] for k in ('iteration', 'paired_recent', 'cited_memory', 'validated')}
                                       for item in report['feedback']])


if __name__ == '__main__':
    prepare()
    report = dict(d1=D1, offline=True, histories={case[0]: audit(case) for case in replay.CASES},
                  separate_live_a_report=historical_reference())
    print(json.dumps(report, sort_keys=True, indent=2, allow_nan=False))
