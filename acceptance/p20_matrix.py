"""Recompute the P15 criteria from a rebuilt P20 candidate and four offline runs. Never collect."""
from argparse import ArgumentParser
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
import re
import socket
import sys
from unittest.mock import patch

from acceptance import p15_audit, p20_rc
from mle_rec import actions, observations, study_runner
from mle_rec.p7_integrity import baseline
from mle_rec.schemas import dump, fingerprint, require
from mle_rec.skills import digest
from mle_rec.study_runner import read

ROOT = Path(__file__).resolve().parents[1]
CANDIDATE = p20_rc.MANIFEST
MATRIX = p20_rc.MATRIX
# Canonical JSON, not a previous audit outcome. Do not silently change even one criterion.
CRITERIA = '62bed32bcc8d2b89b91a9488de0963f92c74fd94cdcdec8df23ddcdc3670e446'
LEGACY = ('base', 'init', 'score', 'history', 'skill', 'resume', 'off', 'seal', 'report',
          'regularize', 'sources-live', 'model-live')
NEW = ('observe', 'sample', 'literature', 'bootstrap', 'reservation')
POLICIES = ('manual', 'fixed', 'adaptive')
CASES = (*POLICIES, 'unsupported', 'off')
CELL = 'Active_17'


def _file(path):
    path = p20_rc._local(path)
    if not path.is_file():
        raise FileNotFoundError(path.name)
    return path


def _registry():
    matrix = read(_file(ROOT/MATRIX))
    tasks = matrix['tasks']
    require(len(tasks) == 17 and {item['id'] for item in tasks} == set(LEGACY + NEW)
            and digest(matrix) == CRITERIA, 'original P15 criteria mismatch')
    return tasks


def _candidate():
    require(ROOT == Path.cwd() == study_runner.ROOT == p15_audit.ROOT == p20_rc.ROOT,
            'run from the reconstructed candidate')
    path = _file(ROOT/CANDIDATE)
    # Use the rebuild tool's whitelist, not paths supplied by untrusted JSON. This
    # verifies actual candidate bytes and environment, not the R2 working tree.
    candidate = p20_rc._candidate(p20_rc._sources(ROOT), read(path)['files'])
    require(path.read_bytes() == p20_rc._encode(candidate), 'candidate coverage or hash mismatch')
    files = candidate['files']
    for name, mod in tuple(sys.modules.items()):
        if name.split('.')[0] in ('mle_rec', 'acceptance', 'study_runner', 'benchmark_p7', 'backbone'):
            origin = getattr(mod, '__file__', None)
            if origin:
                require(Path(origin).resolve().relative_to(ROOT).as_posix() in files, 'foreign module')
    return fingerprint(path), files


def _batch(root, public, files):
    spec = read(_file(root/'batch.json'))
    task = spec['task']
    paths = {'dataset_path': public/'train.tsv', 'validation_path': public/'search.tsv',
             'confirmation_path': public/'confirm.tsv', 'train_entrypoint': ROOT/'backbone/train.py',
             'evaluation_entrypoint': ROOT/'benchmark_p7/evaluate.py'}
    require(spec['version'] == 'p7-v15' and spec['live'] is False and not spec['encoder']
            and all(g['retrieval'] not in ('dense', 'hybrid') for g in spec['groups'].values())
            and spec['provider'] == {'model': 'scripted-development'}
            and task['dataset_name'] == 'synthetic' and task['training_config']['device'] == 'cpu'
            and Path(task['source_dir']) == ROOT/'backbone'
            and all(Path(task[k]) == _file(p) for k, p in paths.items())
            and spec['code']['files'].items() <= files.items(), 'foreign batch, input or source')
    for cell in spec['cells']:
        name = cell['id']
        require(re.fullmatch('(Agent|Memory|Random|Generated|Integration|Active)_17', name), 'foreign cell')
        _file(root/'arms'/name/name/'harness.sqlite3')


def _inputs(root):
    candidate, files = _candidate()
    legacy = root/'legacy'
    skill = legacy/'skill'
    summary = read(_file(skill/'summary.json'))
    hashes = read(_file(skill/'sources.json'))
    require(hashes == {**study_runner.sources(), 'acceptance/p12_skills.py': files['acceptance/p12_skills.py']}
            and hashes.items() <= files.items() and summary['source'] == digest(hashes)
            and summary['remote'] == 'NOT_RUN' and re.fullmatch('[0-9a-f]{16}', summary['study']),
            'skill source drift')
    study = skill/'studies'/summary['study']
    paths = [legacy/name for name in p15_audit.FILES]
    paths += [skill/'sources.json', study/'report.json', legacy/'controls/original/reference/harness.sqlite3',
              legacy/'chain/batch/arms/Integration_17/knowledge.sqlite3', legacy/'controls/batch/final.reserved']
    paths += [study/arm/('v'+summary['study']+arm)/'harness.sqlite3' for arm in ('A', 'B')]
    for name in ('chain', 'controls'):
        _batch(legacy/name/'batch', legacy/name/'public', files)
    for name in ('on', 'off'):
        _batch(root/'sample'/name, root/'sample/public', files)
        paths.append(root/'sample'/(name+'-report')/'development.json')
    for name in ('c', 'r'):
        _batch(root/'cycle'/name, root/'cycle/public', files)
    for name in CASES:
        _batch(root/'link'/name, root/'cycle/public', files)
    paths += [root/'sample'/name/name/'harness.sqlite3' for name in ('ordinary', 'legacy')]
    paths += [root/'sample/criteria.json', root/'sample/on/interruption.json']
    paths += [root/name/'evidence.json' for name in ('sample', 'cycle', 'link')]
    return dict(candidate=candidate, matrix=files[MATRIX],
                receipts={p.relative_to(root).as_posix(): fingerprint(_file(p)) for p in paths})


def _verify(base, module):
    data = read(_file(base/'evidence.json'))
    pin = digest(data)
    # Drivers print their own pins. The CLI should emit only the aggregate pin.
    with redirect_stdout(StringIO()):
        module.verify(base, pin)
    return data, pin


def _legacy(base):
    audit = p15_audit.Audit(base)
    results = {name: getattr(audit, name.replace('-', '_'))() for name in LEGACY}
    costs = {}
    for name in ('chain', 'controls'):
        report = read(base/name/'report/development.json')
        for arm in report['campaigns']:
            total = arm['total']
            require(total['api_usd'] == 0, 'unexpected API cost')
            costs[arm['campaign']] = {key: total[key] for key in ('llm_calls', 'device_seconds', 'training_runs', 'api_usd')}
    results['report'].update(costs=costs, total_usd=None)
    return results


def _contrast(rows, interruption):
    parent, first, second = rows
    require(interruption == dict(calls=3, submission=first['submission'], attempts=digest(first['attempts'][:2]))
            and [a['stage'] for a in first['attempts'][:2]] == ['verify', 'train']
            and [r['method']['exponent'] for r in rows] == [0., 1., -1.], 'training interruption drift')
    ref = parent['sampling_witnesses']['42']
    changes = []
    for row in (first, second):
        witness = row['sampling_witnesses']['42']
        jobs = [(a['stage'], a['seed']) for a in row['attempts']]
        require(len(jobs) == len(set(jobs)) and row['parent_iteration'] == 0
                and row['promotion_status'] == 'REJECTED' and row['verification']['G3']['status'] == 'FAIL'
                and not row['confirmation'] and row['submission'] == actions.seal(row)
                and sum(a['name'] == 'submit' for a in row['actions']) == 1
                and ref['initial'] == witness['initial'] and ref['samples'] == witness['uniform']
                and ref['samples'] != witness['samples'] and ref['final'] != witness['final']
                and 0 < witness['changed'] <= witness['draws'] == ref['draws'], 'invalid sampler contrast')
        changes.append(dict(method=row['method'], changed=witness['changed'], draws=witness['draws'],
                            decision=row['promotion_status'], samples=witness['samples']))
    return changes


def _sample(base, data):
    require(data['criteria'] == read(base/'criteria.json') == dict(exponents=[1., -1.], seeds=[42, 43, 44],
            baseline_tolerance=0, frequency_tolerance=.01, draws=50000), 'sampler criteria drift')
    for name in ('off', 'on'):
        folder = base/name/'arms'/CELL/CELL
        rows = p15_audit.history(folder)
        state = study_runner.checkpoint(folder)
        report = read(base/(name+'-report')/'development.json')
        p15_audit.check_report(report, read(base/name/'sealed.json'), {CELL: folder})
        item = data[name]
        require(len(rows) == len(item['rows']) == (3 if name == 'on' else 2)
                and state['calls'] == item['calls'] and state['seconds'] == item['seconds']
                and state['protocol_hash'] == item['protocol'] and state['status'] == 'COMPLETED'
                and report['campaigns'][0]['total']['api_usd'] == 0, 'sampler accounting drift')
        for row, saved in zip(rows, item['rows'], strict=True):
            require(saved == dict(decision=row['promotion_status'], parent=row['parent_iteration'],
                    trials=len(row['trials']), confirm=len(row['confirmation']),
                    gates={k:v['status'] for k,v in row['verification'].items()}, method=row.get('method'),
                    method_sha256=row.get('method_sha256'), seed42=row.get('sampling_witnesses', {}).get('42')),
                    'sampler evidence drift')
        if name == 'off':
            require(not any('method' in row or 'sampler.json' in row['manifest'] for row in rows), 'implicit sampler')
    changes = _contrast(rows, read(base/'on/interruption.json'))
    ids = []
    for row in rows[1:]:
        step, submit = row['actions'][-2:]
        key, = step['delivered']
        view = read(_file(folder/row['experiment_id']/'research_context_actions.json'))
        value = view['action_evidence'][key]
        seeds = observations.summary(rows[0])
        require(step['name'] == 'diagnose' and submit['name'] == 'submit' and digest(view) == submit['input']
                and key in submit['cited'] and key in row['structured_proposal']['hypothesis']['evidence_ids']
                and value['status'] == 'OK' and value['value'] == step['diagnose']['result']
                and value['value']['seeds'] == seeds and seeds['42']['groups'] and seeds['42']['total_updates'] > 0,
                'missing visible parent diagnostics')
        ids.append(key)
    for name in ('legacy', 'ordinary'):
        direct = base/name/name
        history = p15_audit.history(direct)
        require(digest(baseline(direct, history[0])) == data['baseline'], 'ordinary baseline drift')
        if name == 'ordinary':
            require(digest(baseline(direct, history[1])) == data['ordinary_replay'] == digest(baseline(folder, rows[1])),
                    'ordinary candidate drift')
    return dict(changes=changes, calls=data['on']['calls'], seconds=data['on']['seconds'],
                off_calls=data['off']['calls'], baseline=data['baseline'], diagnostic_ids=ids)


def _cycle(cycle, link, sample):
    matched = cycle['matched']
    arms = matched['campaigns']
    main = arms['main']
    decision = matched['decision']
    stages = [proof['stage'] for proof in cycle['r']['interruptions']]
    require(set(arms) == {'main', 'A', 'B'} and decision in ('VALIDATED', 'REJECTED', 'INCONCLUSIVE')
            and matched['skill_id'] and len(main['rounds']) == 5 and len(matched['research_trace']) == 4
            and arms['A']['seeds'] == arms['B']['seeds'] == [1042, 1043]
            and cycle['recovery'] == 'PASS' and stages == ['reserved', 'a_done', 'b_running', 'decided', 'activated'],
            'incomplete skill cycle or recovery')
    require(re.fullmatch('[0-9a-f]{64}', link['scope']) and link['scope'] == main['scope']
            and link['baseline'] == main['rounds'][0]['measured_sha256'] == sample['baseline'],
            'different scope or baseline')
    if decision != 'VALIDATED':
        require(not main['snapshot'] and not main['rounds'][-1]['visible'] and 'ACTIVE' not in matched['lifecycle'],
                'unqualified skill exposure')
    return dict(decision=decision, lifecycle=matched['lifecycle'], next_visible=main['rounds'][-1]['visible'],
                scope=main['scope'], baseline=link['baseline'], formal_qualification='CONDITIONAL',
                paired_seeds=arms['A']['seeds']), dict(stages=stages, usage=cycle['r']['usage'],
                                                      remaining=cycle['r']['remaining'])


def _link(link, pin):
    cases = link['cases']
    require(link['version'] == 'p20-chain-v1' and set(cases) == set(CASES)
            and link['comparable'] == list(POLICIES), 'incomplete policy comparison')
    observations = {}
    for name, case in cases.items():
        calls = case['calls']
        require(case['training'] == int(name in POLICIES)
                and case['decision'] == ('REJECTED' if name in POLICIES else 'SKIPPED')
                and calls['estimated_usd'] == calls['tokens'] == 0 and not calls['missing_cost']
                and not calls['missing_tokens'], 'missing rejection or unexpected charge')
        observations[name] = {k:case[k] for k in ('actions', 'calls', 'seconds', 'training', 'decision', 'snapshot')}
    return dict(link=pin, scope=link['scope'], baseline=link['baseline'],
                comparable=link['comparable'], cases=observations)


def _checks(root):
    from acceptance import p17_sampler, p19_cycle, p20_chain
    facts = _legacy(root/'legacy')
    data, sample_pin = _verify(root/'sample', p17_sampler)
    sample = _sample(root/'sample', data)
    cycle, cycle_pin = _verify(root/'cycle', p19_cycle)
    link, link_pin = _verify(root/'link', p20_chain)
    bootstrap, reservation = _cycle(cycle, link, sample)
    pins = dict(sample=sample_pin, cycle=cycle_pin, link=link_pin)
    facts.update(sample=sample, bootstrap=bootstrap, reservation=reservation,
                 observe=dict(diagnostic_ids=sample['diagnostic_ids'], link=link_pin),
                 literature=_link(link, link_pin))
    facts['resume'].update(training='sample/on/interruption.json', skill_cycle=cycle_pin,
                           chain=[s['point'] for s in link['cases']['adaptive']['stops']])
    facts['off'].update(sampler_calls=sample['off_calls'], link=link_pin)
    facts['report'].update(verified=pins)
    return facts, pins


def _tasks(criteria, facts):
    require(set(facts) == set(LEGACY + NEW) and all(facts.values()), 'incomplete checks')
    results = {}
    for task in criteria:
        name = task['id']
        if name == 'regularize':
            status, finding = 'BLOCKED', 'UNSUPPORTED'
        elif name in ('sources-live', 'model-live'):
            status, finding = 'CONDITIONAL', 'NOT_RUN'
        else:
            status, finding = 'PASS', 'EXPECTED_REJECTION' if name == 'seal' else 'VERIFIED'
        results[name] = dict(status=status, finding=finding, freeze=task['freeze'], evidence=facts[name])
    return results


def audit(root, expected=None):
    # Both modes call the same verifiers. Nothing is inferred from a prior matrix.json.
    before = _inputs(root)
    if expected is not None:
        require(all(expected.get(key) == value for key, value in before.items()), 'pinned inputs differ')
    criteria = _registry()
    with patch.object(socket.socket, 'connect', side_effect=AssertionError('offline only')):
        facts, pins = _checks(root)
    require(before == _inputs(root), 'candidate or evidence changed during audit')
    return dict(version='p20-matrix-v1', protocol='p7-v15', **before, pins=pins,
                scope='synthetic offline CPU development only', tasks=_tasks(criteria, facts),
                training_branch='sample', engineering='CONDITIONAL', full_freeze=False,
                skill_qualification='CONDITIONAL', real_end_to_end='NOT_RUN', research_gain='NOT_EVALUATED')


def run(root, pin=None):
    root = p20_rc._local(Path(root))
    require(root == root.resolve() and root.is_dir(), 'invalid run root')
    output = root/'matrix.json'
    if pin is not None:
        require(re.fullmatch('[0-9a-f]{64}', pin) and fingerprint(_file(output)) == pin, 'matrix PIN mismatch')
    elif output.exists() or output.is_symlink():
        raise FileExistsError('already recorded; use --verify PIN')
    result = audit(root, read(output) if pin is not None else None)
    stamp = digest(result)
    if pin is None:
        with output.open('xb') as stream:
            stream.write(dump(result).encode('utf-8'))
    else:
        require(stamp == pin == fingerprint(_file(output)), 'recomputed matrix differs')
    return stamp


def main(argv=None):
    parser = ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument('root', type=Path)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument('--record', action='store_true', help='new completed offline root only')
    mode.add_argument('--verify', metavar='PIN', help='read-only; independently retained matrix PIN')
    args = parser.parse_args(argv)
    print('pin', run(args.root, args.verify))


if __name__ == '__main__':
    main()
