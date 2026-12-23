"""D1 offline compatibility check. Read-only SQLite; no provider, transport or campaign."""
from contextlib import closing
from copy import deepcopy
import importlib.util
import json
from pathlib import Path
import sqlite3
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import d1_build

# Frozen source manifests, batch pins, immutable SQLite snapshots, rejected operation.
CASES = (
    ('cv', '13f464f60d6a0d185ecefafe6096e816baa482e071e3197553617ecc68ba2796',
     'b3a5b229b1f1344981c3e2004e5c652a4a648f06efa5ed8028e88fbb7d02dfb0',
     '991190e1102aa0faecc9d19e7cf681a46eec9f3086f54450d410f3035dd57ccf', 3, 'CONTENT_DUPLICATE_KEY'),
    ('cw', '2a41e43ed8d16fee79ba99c852bd342d16d291ba7b9594d3040676c35735f894',
     'f789d277348c62b5c79621eb5696edb44ccf09c2f2aa076640d8e09a40f28eb6',
     '68ee1f4080fec3d3cee2377a42f03461864b12c3ecbae5113fdacb94519fcddf', 9, 'CONTRACT'),
)


def source_root(alias, pin):
    return d1_build.ROOT / 'runs' / (alias + '-' + pin[:10])


def original(base, alias):
    # Use the historical package's own projection, prompt and serialization, not D1's.
    path = base / 'source/src/mle_rec/__init__.py'
    spec = importlib.util.spec_from_file_location(alias, path)
    package = importlib.util.module_from_spec(spec)
    sys.modules[alias] = package
    spec.loader.exec_module(package)
    return importlib.import_module(alias + '.live_cycle')


def prefix(final, steps, n):
    """Only these two histories: empty skill lookup then parent diagnosis; fail on any drift."""
    from mle_rec import actions
    from mle_rec.skills import digest
    step = steps[n]
    ctx = deepcopy(final)
    ctx.update(step=n + 1, remaining_budget=step['remaining'],
               tools={name: final['tools'][name] for name in step['available']})
    ctx['action_evidence'] = {k: v for k, v in ctx['action_evidence'].items() if k in step['visible']}
    ctx.pop('last_observation', None)
    if n:
        prior = steps[n-1]
        ctx['last_observation'] = dict(name=prior['name'], status=prior['status'],
                                       evidence_id='EV:action:' + prior['id'])
    assert digest(ctx) == step['input'] and actions.size(ctx) == step['input_bytes']
    assert sorted(actions.visible(ctx)) == step['visible']
    return ctx


def check_action(ctx, view, wire, task):
    from mle_rec import deepseek, egress, actions
    from mle_rec.agent import ResearchAgent
    from mle_rec.skills import digest
    egress.check_public_reply(wire)
    action = deepseek._resolve_action(view, wire)
    deepseek._validate(actions.OP, view, action, ctx)
    actions.validate(action, ctx)
    if action['name'] == 'submit':
        checked = ResearchAgent(None).check_proposal(task, ctx, action['parameters'])
        assert checked['change'] == action['parameters']['change']
    assert digest(deepseek.indexed_reply(action, view['action_index'])) == digest(wire)
    return action


def probes(ctx, view, task, prior):
    """Synthetic counterexamples only. The rejected model content was never archived."""
    from mle_rec import deepseek, context
    from mle_rec.skills import digest
    # actions.advance checks repeated (tool, canonical parameters) after schema validation.
    repeated = []
    base = dict(name='diagnose', parameters={'id': 1}, refs=[1], purpose='Check the parent measurements')
    for name, params in [('diagnose', {'id': 1}), ('compare', {'id': 1}),
                         ('memory', {'query': 'local evidence'}), ('skills', {'query': 'sampling'}),
                         ('abstain', {})]:
        action = check_action(ctx, view, dict(base, name=name, parameters=params), task)
        if any(a['name'] == name and a['parameters_sha256'] == digest(action['parameters']) for a in prior):
            repeated.append(name)
    assert repeated == (['diagnose'] if prior else [])
    # Synthetic schema fixtures exercise every permitted edit without executing any candidate.
    for change in view['legal_changes']:
        proposal = deepcopy(context.PROPOSAL)
        proposal['change'] = change
        del proposal['hypothesis']['evidence_ids']
        proposal['hypothesis']['target_component'] = change['variable']
        proposal['experiment_plan'].update(primary_metric=task.primary_metric,
                                            secondary_metrics=task.secondary_metrics)
        proposal['novelty_check']['related_experiment_ids'] = []
        check_action(ctx, view, dict(base, name='submit', parameters=proposal, refs=view['submit_refs']), task)
    bad = [({'refs': [True]}, 'ACTION_REF_TYPE'), ({'refs': [1, 1]}, 'ACTION_REF_DUPLICATE'),
           ({'refs': [len(view['action_index']) + 1]}, 'ACTION_REF_UNKNOWN'),
           ({'evidence_ids': ['EV:champion']}, 'ACTION_FIELDS'),
           ({'name': 'history'}, 'ACTION_UNAVAILABLE'), ({'parameters': {'id': 2}}, 'ACTION_TARGET'),
           ({'name': 'skills', 'parameters': {'query': ''}}, 'ACTION_QUERY'),
           ({'name': 'abstain'}, 'ACTION_ABSTENTION'), ({'purpose': 'x'}, 'ACTION_PURPOSE')]
    if len(view['action_index']) > 1:
        empty, = set(map(int, view['action_index'])) - set(view['submit_refs'])
        bad.append((dict(name='submit', parameters=dict(status='PROPOSED', hypothesis={}),
                         refs=[1, empty]), 'ACTION_EMPTY_OBSERVATION'))
    for extra, expected in bad:
        try:
            check_action(ctx, view, dict(base, **extra), task)
        except ValueError as error:
            assert deepseek._failure_code('CONTRACT', error) == expected
        else:
            raise AssertionError('accepted invalid action')
    for raw in ('{"name":"skills","name":"submit"}', '{"parameters":{"id":1,"id":2}}'):
        try:
            deepseek._decode(raw)
        except ValueError as error:
            assert deepseek._failure_code('CONTENT_JSON', error) == 'CONTENT_DUPLICATE_KEY'
        else:
            raise AssertionError('duplicate key accepted')
    return dict(schema_valid=5 + len(view['legal_changes']), repeated_tools=repeated,
                invalid=len(bad) + 2)


def body_size(view, call):
    """Same public request encoding as live_cycle._wire; never dispatch."""
    from mle_rec import deepseek, actions
    cfg = deepseek.profile()
    body = dict(model=cfg['model'], thinking=dict(type=cfg['thinking']),
                temperature=cfg['sampling']['temperature'], max_tokens=cfg['sampling']['max_tokens'],
                response_format=dict(type=cfg['response_format']), user_id=call['cache_partition'],
                messages=[dict(role='system', content=deepseek.instruction(actions.OP, view)),
                          dict(role='user', content=deepseek._encode(view))])
    data = deepseek._encode(body).encode('utf-8')
    assert len(data) <= deepseek.BODY_LIMIT
    assert not any(key in data.lower() for key in
                   (b'"g4"', b'confirm', b'.tsv', b'api_key', b'reasoning_content', b'source_dir', b'e:' + bytes([92])))
    return len(data)


def replay(alias, pin, batch, db_pin, count, failure):
    from mle_rec import deepseek, actions, egress, live_budget
    from mle_rec.skills import digest
    from mle_rec.schemas import fingerprint, TaskSpec
    base = source_root(alias, pin)
    root = base / 'C'
    folder = root / 'arms/LIVE-C_17/LIVE-C_17'
    path = folder / 'harness.sqlite3'
    assert path.resolve() == path and fingerprint(path) == db_pin and not Path(str(path)+'-wal').exists()
    source = original(base, alias)
    frozen = json.loads((root / 'batch.json').read_bytes())
    assert digest(frozen) == batch
    task = TaskSpec(**json.loads((folder / 'task.resolved.json').read_bytes()))
    with closing(sqlite3.connect(path.as_uri() + '?mode=ro&immutable=1', uri=True)) as con:
        state = json.loads(con.execute('SELECT state FROM campaign WHERE id=1').fetchone()[0])
        rows = [json.loads(r) for r, in con.execute('SELECT record FROM experiments ORDER BY iteration')]
    arm = state['study']['comparison']
    assert state['status'] == 'PAUSED' and state['study']['batch'] == batch and state['calls'] == count
    assert arm['runtime'] == frozen['runtime'] and arm['runtime']['live'] and arm['role'] == 'main'
    calls = live_budget._audit(rows, live_budget.design('LIVE-C'))
    assert len(calls) == count and all(c['settlement'] == 'ESTIMATED' and c['sent'] for c in calls)
    assert calls[-1]['failure_code'] == failure and calls[-1]['status'] == 'INVALID_RESPONSE'
    verified = accepted = 0
    sizes = dict(old_requests=0, d1_requests=0, old_actions=0, indexed_actions=0)
    result = dict(history=alias, historical_failure=failure, rejected_reply_available=False)
    for row in rows[1:]:
        directory = folder / row['experiment_id']
        assert directory.resolve() == directory and directory.parent == folder
        final = row.get('action_view') or json.loads((directory / 'research_context_actions.json').read_bytes())
        for n, call in enumerate(row['llm_calls']):
            if call['operation'] == deepseek.REFLECT:
                ref = json.loads((directory / f'reflection_context_{n}.json').read_bytes())
                source._wire(arm, call, ref)
                verified += 1
                continue
            assert call['operation'] == actions.OP
            ctx = prefix(final, row['actions'], n)
            old = source._wire(arm, call, ctx)
            verified += 1
            view = egress.outbound(actions.OP, ctx, 'LIVE-C', 'main', True)
            assert set(view['action_index'].values()) == actions.visible(old) == actions.visible(view)
            assert view['legal_changes'] == old['legal_changes'] and view['tools'].keys() == old['tools'].keys()
            assert all(old[k] == view[k] for k in old if k != 'tools')
            sizes['old_requests'] += call['body_bytes']
            sizes['d1_requests'] += body_size(view, call)
            if call['status'] == 'OK':
                action = row['operation_results'][call['key']]
                assert digest(action) == call['reply_sha256'] == call['result_sha256']
                deepseek._validate(actions.OP, view, action, ctx)
                short = deepseek.indexed_reply(action, view['action_index'])
                assert digest(check_action(ctx, view, short, task)) == digest(action)
                sizes['old_actions'] += len(deepseek._encode(action).encode('utf-8'))
                sizes['indexed_actions'] += len(deepseek._encode(short).encode('utf-8'))
                accepted += 1
            else:
                assert call['id'] == count and call['key'] not in row.get('operation_results', {})
                result.update(step=view['step'], visible=len(view['action_index']),
                              usable=len(view['submit_refs']), legal=len(view['legal_changes']),
                              synthetic_probes=probes(ctx, view, task, row['actions'][:n]))
    assert verified == count and 'synthetic_probes' in result and fingerprint(path) == db_pin
    return dict(result, verified_requests=verified, equivalent_actions=accepted,
                action_bytes=sizes, database_unchanged=True)


if __name__ == '__main__':
    if not __debug__:
        raise RuntimeError('checks require assertions')
    candidate = d1_build.build()  # installs the offline and credential-file denial hook
    # Pin the original sources first: the offline manifest verifier checks git --version.
    import live_a as verifier
    for alias, pin, *_ in CASES:
        verifier.SOURCE = source_root(alias, pin) / 'source'
        verifier.CANDIDATE = pin
        verifier.verify_source()

    def deny_process(event, args):
        if event in ('subprocess.Popen', 'os.system', 'os.spawn', 'os.exec'):
            raise PermissionError('no processes during replay')
    sys.addaudithook(deny_process)
    print(json.dumps(dict(candidate=candidate, histories=[replay(*case) for case in CASES]), sort_keys=True))
