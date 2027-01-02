"""P20 auditor unit tests only: never acquire a batch or resume a campaign."""
from collections import Counter
from types import SimpleNamespace

import pytest

from acceptance import p20_matrix as matrix
from mle_rec.schemas import dump, fingerprint
from mle_rec.skills import digest


def put(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(dump(value).encode())


def test_preserve_registry_and_boundaries(monkeypatch, tmp_path):
    criteria = matrix._registry()
    facts = {item['id']: {'test': item['id']} for item in criteria}
    tasks = matrix._tasks(criteria, facts)
    assert Counter(t['status'] for t in tasks.values()) == {'PASS': 14, 'BLOCKED': 1, 'CONDITIONAL': 2}
    assert tasks['regularize']['status'] == 'BLOCKED'
    assert tasks['regularize']['freeze'] == tasks['sample']['freeze'] == 'one-of-training'
    assert all(tasks[name]['finding'] == 'NOT_RUN' for name in ('model-live', 'sources-live'))
    del facts['literature']
    with pytest.raises(ValueError, match='incomplete checks'):
        matrix._tasks(criteria, facts)
    original = matrix.read(matrix.ROOT/matrix.MATRIX)
    monkeypatch.setattr(matrix, 'ROOT', tmp_path)
    for change in (criteria[:-1], criteria[:-1] + criteria[:1], [dict(criteria[0], expected='easy'), *criteria[1:]]):
        put(tmp_path/matrix.MATRIX, dict(original, tasks=change))
        with pytest.raises(ValueError, match='criteria mismatch'):
            matrix._registry()


def test_legacy_only_calls_retained_probes(tmp_path, monkeypatch):
    probes = []

    class Audit:
        def __init__(self, root):
            assert root == tmp_path

        def __getattr__(self, name):
            probes.append(name)
            return lambda: {'checked': name}

    monkeypatch.setattr(matrix.p15_audit, 'Audit', Audit)
    monkeypatch.setattr(matrix.p15_audit, 'audit_batch', lambda *args: pytest.fail('historical checker'))
    for branch in ('chain', 'controls'):
        put(tmp_path/branch/'report/development.json', dict(campaigns=[]))
    assert set(matrix._legacy(tmp_path)) == set(matrix.LEGACY)
    assert probes == ['base', 'init', 'score', 'history', 'skill', 'resume', 'off', 'seal', 'report',
                      'regularize', 'sources_live', 'model_live']


def test_required_driver_recomputes_and_propagates_failure(tmp_path):
    expected = {'record': 2}

    def verify(root, pin):
        assert root == tmp_path and pin == digest(expected)
        if matrix.read(root/'original.json') != expected:
            raise ValueError('different raw receipt')

    driver = SimpleNamespace(verify=verify)
    with pytest.raises(FileNotFoundError):
        matrix._verify(tmp_path, driver)
    put(tmp_path/'evidence.json', expected)
    with pytest.raises(FileNotFoundError):
        matrix._verify(tmp_path, driver)
    put(tmp_path/'original.json', expected)
    assert matrix._verify(tmp_path, driver) == (expected, digest(expected))
    put(tmp_path/'original.json', {'record': 3})
    with pytest.raises(ValueError, match='raw receipt'):
        matrix._verify(tmp_path, driver)


@pytest.fixture
def record(tmp_path, monkeypatch):
    receipt = tmp_path/'receipt.json'
    put(receipt, {'example': 1})
    monkeypatch.setattr(matrix, '_inputs', lambda root: dict(candidate='a'*64, receipts={'receipt.json': fingerprint(receipt)}))
    checks = []

    def recompute(root):
        checks.append(root)
        return {k: {'fixture': k} for k in matrix.LEGACY + matrix.NEW}, {}

    monkeypatch.setattr(matrix, '_checks', recompute)
    return tmp_path/'matrix.json', checks


def test_record_once_and_read_only_cli(record, capsys):
    output, checks = record
    root = str(output.parent)
    matrix.main([root, '--record'])
    pin = fingerprint(output)
    assert capsys.readouterr().out.strip() == 'pin ' + pin
    original = matrix.read(output)
    assert pin == digest(original) and original['full_freeze'] is False
    assert original['engineering'] == original['skill_qualification'] == 'CONDITIONAL'
    assert original['real_end_to_end'] == 'NOT_RUN' and original['research_gain'] == 'NOT_EVALUATED'
    before = output.stat().st_mtime_ns
    with pytest.raises(FileExistsError):
        matrix.main([root, '--record'])
    for wrong in ('', pin[:10], 'b'*64):
        with pytest.raises(ValueError, match='PIN mismatch'):
            matrix.main([root, '--verify', wrong])
    matrix.main([root, '--verify', pin])
    assert checks == [output.parent, output.parent]
    assert output.stat().st_mtime_ns == before and fingerprint(output) == pin


@pytest.mark.parametrize('damage', ['missing', 'receipt', 'matrix', 'repin'])
def test_verify_rejects_missing_or_altered_evidence(record, damage):
    output, checks = record
    root = output.parent
    pin = matrix.run(root)
    if damage == 'missing':
        (root/'receipt.json').unlink()
    elif damage == 'receipt':
        put(root/'receipt.json', {'example': 2})
    else:
        changed = matrix.read(output)
        changed['tasks'].pop('model-live')
        put(output, changed)
        if damage == 'repin':
            pin = fingerprint(output)
    before = output.read_bytes()
    with pytest.raises((ValueError, FileNotFoundError)):
        matrix.run(root, pin)
    assert output.read_bytes() == before


def test_mid_audit_drift_does_not_record(record, monkeypatch):
    output, _ = record
    monkeypatch.setattr(matrix, '_checks', lambda root: ((root/'receipt.json').write_bytes(b'{}'), {}))
    with pytest.raises(ValueError, match='changed during audit'):
        matrix.run(output.parent)
    assert not output.exists()


@pytest.fixture
def p20_layout(tmp_path, monkeypatch):
    # The P20 auditor deliberately requires its original, pre-migration paths.
    from shutil import copyfile
    from mle_rec.experiment.recommendation import adapter

    root = tmp_path / "candidate"
    inputs = matrix.read(matrix.ROOT / "docs/p7/benchmark_manifest.json")["primary"]["source_sha256"]
    for legacy, implementation in (("backbone/train.py", adapter.TRAIN),
                                   ("benchmark_p7/evaluate.py", adapter.EVALUATE)):
        target = root / legacy
        target.parent.mkdir(parents=True)
        copyfile(implementation, target)
        assert fingerprint(target) == inputs[legacy]
    copyfile(matrix.ROOT / "study_runner.py", root / "study_runner.py")
    monkeypatch.setattr(matrix, "ROOT", root)
    return root


def test_batch_requires_own_synthetic_public_files_and_matching_sources(tmp_path, p20_layout):
    public = tmp_path/'public'
    for name in ('train.tsv', 'search.tsv', 'confirm.tsv'):
        put(public/name, [])
    task = dict(dataset_path=str(public/'train.tsv'), validation_path=str(public/'search.tsv'),
                confirmation_path=str(public/'confirm.tsv'), train_entrypoint=str(matrix.ROOT/'backbone/train.py'),
                evaluation_entrypoint=str(matrix.ROOT/'benchmark_p7/evaluate.py'), source_dir=str(matrix.ROOT/'backbone'),
                dataset_name='synthetic', training_config={'device': 'cpu'})
    files = {n: fingerprint(p20_layout / n) for n in
             ('study_runner.py', 'backbone/train.py', 'benchmark_p7/evaluate.py')}
    spec = dict(version='p7-v15', live=False, encoder=None, groups={}, task=task, cells=[dict(id='Active_17')],
                provider=dict(model='scripted-development'), code=dict(files=files))
    put(tmp_path/'arms/Active_17/Active_17/harness.sqlite3', {})
    put(tmp_path/'batch.json', spec)
    matrix._batch(tmp_path, public, files)
    for bad in ({}, *({**files, name: 'f'*64} for name in files)):
        with pytest.raises(ValueError, match='foreign batch'):
            matrix._batch(tmp_path, public, bad)
    for bad in (dict(spec, live=True), dict(spec, task=dict(task, dataset_name='other')),
                dict(spec, task=dict(task, train_entrypoint=task['evaluation_entrypoint'])),
                dict(spec, task=dict(task, evaluation_entrypoint=task['train_entrypoint'])),
                dict(spec, task=dict(task, validation_path=task['confirmation_path']))):
        put(tmp_path/'batch.json', bad)
        with pytest.raises(ValueError, match='foreign batch'):
            matrix._batch(tmp_path, public, files)


def test_cycle_requires_same_scope_baseline_and_actual_recovery():
    link = dict(scope='a'*64, baseline='b'*64)
    sample = dict(baseline=link['baseline'])
    main = dict(scope=link['scope'], rounds=[dict(measured_sha256=link['baseline']), {}, {}, {}, dict(visible=[])],
                snapshot=[])
    arms = dict(main=main, A=dict(seeds=[1042, 1043]), B=dict(seeds=[1042, 1043]))
    matched = dict(campaigns=arms, decision='REJECTED', skill_id='fixture', lifecycle=['DEPRECATED'], research_trace=[{}]*4)
    proofs = [dict(stage=name) for name in ('reserved', 'a_done', 'b_running', 'decided', 'activated')]
    cycle = dict(matched=matched, recovery='PASS', r=dict(interruptions=proofs, usage={'calls': 24}, remaining={}))
    bootstrap, recovery = matrix._cycle(cycle, link, sample)
    assert bootstrap['formal_qualification'] == 'CONDITIONAL' and not bootstrap['next_visible']
    assert recovery['usage']['calls'] == 24
    for bad in (dict(link, scope='b'*64), dict(link, baseline='a'*64)):
        with pytest.raises(ValueError, match='scope or baseline'):
            matrix._cycle(cycle, bad, sample)
    main['snapshot'].append('unqualified')
    with pytest.raises(ValueError, match='unqualified'):
        matrix._cycle(cycle, link, sample)
    main['snapshot'].clear()
    proofs.pop()
    with pytest.raises(ValueError, match='incomplete skill cycle'):
        matrix._cycle(cycle, link, sample)


def test_sample_rejects_inert_intervention_or_duplicate_jobs(monkeypatch):
    monkeypatch.setattr(matrix.actions, 'seal', lambda row: 'submitted')
    jobs = [dict(stage=name, seed=42) for name in ('verify', 'train', 'evaluate')]
    interrupted = dict(calls=3, submission='submitted', attempts=digest(jobs[:2]))
    rows = []
    for exponent in (0, 1, -1):
        witness = dict(initial='same', final=exponent, uniform=0, samples=exponent, changed=abs(exponent), draws=44)
        rows.append(dict(method=dict(exponent=exponent), sampling_witnesses={'42': witness}, actions=[dict(name='submit')],
                         submission='submitted', attempts=jobs, parent_iteration=0, confirmation=[],
                         promotion_status='REJECTED', verification=dict(G3=dict(status='FAIL'))))
    assert len(matrix._contrast(rows, interrupted)) == 2
    with pytest.raises(ValueError, match='interruption drift'):
        matrix._contrast(rows, dict(interrupted, attempts='wrong'))
    jobs.append(jobs[1])
    with pytest.raises(ValueError, match='invalid sampler'):
        matrix._contrast(rows, interrupted)
    jobs.pop()
    rows[2]['sampling_witnesses']['42']['samples'] = 0
    with pytest.raises(ValueError, match='invalid sampler'):
        matrix._contrast(rows, interrupted)


def test_manifest_hash_mismatch_precedes_consumption(tmp_path, monkeypatch):
    manifest = tmp_path/'candidate.json'
    put(manifest, {'files': {'acceptance/p20_chain.py': '0'*64}})
    monkeypatch.setattr(matrix, 'CANDIDATE', manifest)
    monkeypatch.setattr(matrix.p20_rc, '_sources', lambda root: {'acceptance/p20_chain.py': b'drift'})
    with pytest.raises(ValueError, match='content drift'):
        matrix._candidate()


def test_link_requires_controls_and_zero_known_external_cost():
    cases = {}
    for case in matrix.CASES:
        positive = case in matrix.POLICIES
        cases[case] = dict(calls=dict(estimated_usd=0, tokens=0, missing_tokens=0, missing_cost=0),
                           decision='REJECTED' if positive else 'SKIPPED', training=int(positive),
                           actions=[], seconds=1, snapshot=None)
    link = dict(version='p20-chain-v1', comparable=list(matrix.POLICIES), cases=cases, scope='x', baseline='y')
    assert matrix._link(link, digest(link))['cases']['off']['training'] == 0
    cases['adaptive']['calls']['missing_cost'] = 1
    with pytest.raises(ValueError, match='unexpected charge'):
        matrix._link(link, digest(link))
    cases.pop('unsupported')
    with pytest.raises(ValueError, match='incomplete policy'):
        matrix._link(link, digest(link))
