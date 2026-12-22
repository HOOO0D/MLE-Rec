"""Pin, verify or reconstruct the offline P20 candidate. No project imports."""
import argparse
import ast
from hashlib import sha256
from importlib.metadata import version
import json
import os
from pathlib import Path
import platform
import re
import sqlite3
import stat
import subprocess
import sys

ROOT = Path(__file__).absolute().parents[1]
MANIFEST = 'docs/p20/candidate.json'
P7 = 'docs/p7/benchmark_manifest.json'
R2 = 'docs/p14/candidate-r2.json'
MATRIX = 'docs/p15/matrix-v1.json'
# These are immutable historical bytes, not a list of paths to follow.
ANCHORS = {
    P7: 'e03053b12313352ffbac5617b4c31823f5a3c661339f8067ec6aeefe77627abd',
    R2: 'd980e5f097964a4d2ae0e519d194f6f6ccd8e34bf2d106467b9cff5652617012',
    MATRIX: '332e880e65a2bab9dfe9cfd42ae1274f841a83c3a5171456c3477b2c6331d4b3',
}
# Match the Study's source globs, but do not silently admit a personal script,
# a new config, or a half-integrated release. Review new names before pinning.
MODULES = '''__init__ ablation actions adapters agent architecture campaign campaign_report
    cli comparison context cycle_policy cycle_snapshot diagnostics distillation embedding
    execution feedback guard harness heldout learned literature llm memory method_evidence
    mutation novelty observations p7_integrity p20_decision paired_cycle policy prediction
    probe reporting research_trace retrieval sampling sandbox schemas scoring skills
    source_http sources statistical_analysis storage study study_runner supervisor v15
    v15_report verification worker workspace'''.split()
DRIVERS = '''p8_campaign p9_campaign p10_retrieval p11_sources p12_skills p13_actions
    p14_rc p14_study p15_collect p15_audit p16_observe p17_sampler p18_evidence p19_cycle
    p20_rc p20_chain p20_matrix'''.split()
TESTS = '''p12 p13 p14 p15 p16 p17 p18 p19_paired p19_policy p19_snapshot p19_trace
    p20_rc p20_chain p20_chain_window p20_matrix'''.split()
FILES = {
    'pyproject.toml', 'mle.py', 'study_runner.py', 'p7_final.py', 'src/mle_rec/memory.sql',
    *ANCHORS, 'docs/p7/baseline_results.csv', 'docs/p20/rebuild.md',
    'configs/tasks/mock.yaml', 'tests/fixtures/train.py', 'tests/fixtures/validate.py',
    'tests/fixtures/source/model.py', 'tests/fixtures/source/constants.py', 'backbone/score.json',
    *(f'src/mle_rec/{name}.py' for name in MODULES),
    *(f'acceptance/{name}.py' for name in DRIVERS),
    *(f'tests/test_{name}.py' for name in TESTS),
    *(f'configs/studies/{name}.json' for name in ('ablation', 'transfer', 'v15')),
    *(f'configs/benchmarks/{name}.json' for name in ('p7', 'p9_reply', 'p10')),
    *(f'benchmark_p7/{name}.py' for name in '__init__ calibrate check evaluate prepare report'.split()),
    *(f'backbone/{name}.py' for name in
      'amazon benchmark bpr_mf components evaluate modular prepare sasrec train'.split()),
}


def _local(path):
    """Require local ordinary path components, including on Windows with junctions."""
    path = path.absolute()
    if path.drive.startswith('\\\\') or '..' in path.parts or any(
            ':' in p or p.lower().startswith('.env') for p in path.parts[1:]):
        raise ValueError('unsafe local path')
    for part in (*reversed(path.parents), path):
        try:
            info = part.lstat()
        except FileNotFoundError:
            break
        if stat.S_ISLNK(info.st_mode) or getattr(info, 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
            raise ValueError('links are not candidate resources')
        if part == path and not stat.S_ISDIR(info.st_mode):
            if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
                raise ValueError('expected a single regular file')
    return path


def _sources(base):
    # Never enumerate the checkout recursively or open unlisted files. In
    # particular -B prevents writing bytecode, not loading stale bytecode.
    names = FILES.copy()
    for folder in ('.', 'src', 'src/mle_rec', 'benchmark_p7', 'backbone', 'acceptance',
                   'tests', 'tests/fixtures', 'tests/fixtures/source', 'configs/studies'):
        root = _local(base / folder)
        for path in root.glob('*'):
            if path.relative_to(base).as_posix() in names:
                continue
            name = path.name.lower()
            if (name in ('__pycache__', '__init__.py', 'conftest.py', 'sitecustomize.py', 'usercustomize.py',
                         'pytest.ini', '.pytest.ini', 'mle_rec.py', 'acceptance.py', 'benchmark_p7.py')
                    or (folder == '.' and name in ('mle_rec', 'study_runner', 'p7_final', 'mle'))
                    or (folder == 'src' and name in ('acceptance', 'benchmark_p7', 'backbone', 'study_runner'))
                    or (folder == 'acceptance' and name in DRIVERS)
                    or (folder in ('src/mle_rec', 'benchmark_p7', 'backbone')
                        and stat.S_ISDIR(path.lstat().st_mode))
                    or name.endswith(('.pyc', '.pyd', '.so', '.pth'))
                    or (folder == 'configs/studies' and name.endswith('.json'))
                    or (folder == 'src/mle_rec' and name.endswith('.sql'))
                    or (name.endswith('.py') and (folder not in ('acceptance', 'tests')
                                                  or name.startswith(('p20_', 'test_p20_', 'test_p19_'))))):
                raise ValueError(f'unexpected source or cache in {folder}')
    return {name: _local(base / name).read_bytes() for name in sorted(names)}


def _environment():
    # Avoid Windows' implicit search for git.exe in the directory being checked.
    executable = 'git.exe' if os.name == 'nt' else 'git'
    for entry in os.get_exec_path():
        git = Path(entry) / executable
        if git.is_absolute() and git.is_file() and os.access(git, os.X_OK):
            break
    else:
        raise ValueError('trusted Git required on PATH')
    return dict(python=sys.version, platform=platform.platform(), sqlite=sqlite3.sqlite_version,
                interpreter_sha256=sha256(Path(sys.executable).read_bytes()).hexdigest(),
                packages={p: version(p) for p in ('torch', 'numpy', 'filelock', 'PyYAML', 'pytest')},
                git=subprocess.check_output([git, '--version'], text=True).strip())


def _literal(data, module, key='VERSION'):
    # Read only simple constants, without executing a candidate module.
    tree = ast.parse(data[module if module.endswith('.py') else f'src/mle_rec/{module}.py'].decode('utf-8'))
    value, = [n.value for n in tree.body if isinstance(n, ast.Assign) and len(n.targets) == 1
              and isinstance(n.targets[0], ast.Name) and n.targets[0].id == key]
    return ast.literal_eval(value)


def _candidate(data, expected=None):
    files = {name: sha256(raw).hexdigest() for name, raw in data.items()}
    if expected is not None and files != expected:
        raise ValueError('candidate file list or content drift')
    if not ANCHORS.items() <= files.items():
        raise ValueError('P7, historical R2 or P15 criteria drift')
    benchmark = json.loads(data[P7])
    primary = benchmark['primary']
    if (not primary['source_sha256'].items() <= files.items()
            or benchmark['results_sha256'] != files['docs/p7/baseline_results.csv']):
        raise ValueError('P7 source or baseline drift')
    cfg, protocol = primary['config'], primary['protocol']
    plan = json.loads(data['configs/studies/v15.json'])
    public = {name + '.tsv': protocol[key + '_sha256'] for name, key in
              [('train', 'train'), ('search', 'validation'), ('confirm', 'confirmation')]}
    return dict(
        version='p20-offline-v1', files=files, environment=_environment(),
        scope='CPU synthetic development only; no network, live model, paid calls or real final evaluation',
        criteria=MATRIX, historical_only=[R2],
        study=dict(version=plan['version'], campaign_seeds=[17], train_seeds=cfg['seeds'],
                   fixtures=['acceptance/p14_study.py', 'acceptance/p17_sampler.py'],
                   training=dict(cfg['training'], epochs=1, batch_size=8),
                   evaluation=dict(entry='benchmark_p7/evaluate.py', ranking=cfg['ranking'], k=cfg['k'],
                                   min_delta=cfg['min_delta'], min_seed_wins=cfg['min_seed_wins'],
                                   splits=['Search', 'Confirm'], primary='NDCG@10'),
                   scripted_defaults=dict(model='scripted-development', calls=24, steps=6, tools=4,
                                          retries=0, wall_seconds=3600),
                   providers=['offline_reply', 'local_policy', 'mock'],
                   decision=dict(policies=['manual-v1', 'fixed-v1', 'adaptive-v1'], rounds=2,
                                 manual_intent='favor-frequent', static_skills=[]),
                   mock=dict(task='configs/tasks/mock.yaml', seeds=[42, 43], validation_seeds=[103, 104])),
        methods={key: _literal(data, key) for key in ('actions', 'scoring', 'sampling', 'sources',
                                                      'method_evidence', 'paired_cycle', 'p20_decision')},
        diagnostics=_literal(data, 'diagnostics', 'P7_VERSION'),
        prompts=['src/mle_rec/agent.py', 'src/mle_rec/actions.py', 'src/mle_rec/context.py',
                 'configs/benchmarks/p9_reply.json', 'src/mle_rec/v15.py', 'src/mle_rec/cycle_policy.py',
                 'src/mle_rec/p20_decision.py', 'src/mle_rec/method_evidence.py'],
        corpus=dict(origin='fixture', method_rights='local_fixture',
                    builders=['acceptance/p13_actions.py#fixed_corpus', 'acceptance/p18_evidence.py#note'],
                    body_sha256={path: sha256(_literal(data, path, key).encode()).hexdigest() for path, key in
                                 [('acceptance/p11_sources.py', 'PARAGRAPH'), ('acceptance/p18_evidence.py', 'SUPPORTED')]}),
        initial_state=dict(memory=[], validated_skills=[], bootstrap_static=[],
                           manual_only='src/mle_rec/ablation.py#static_skills', validation=plan['validation']),
        external=dict(
            public_p7=dict(version=cfg['id'], sha256=public, bundled=False,
                           condition='Separate approved MovieLens 100K development splits; verify licence and hashes'),
            bge=dict(model='BAAI/bge-small-zh-v1.5', revision=_literal(data, 'embedding', 'REVISION'),
                     sha256=_literal(data, 'embedding', 'FILES'), bundled=False,
                     condition='Optional dense/hybrid only; require local licensed snapshot and exact BGE checks'),
        ),
    )


def _encode(candidate):
    return (json.dumps(candidate, sort_keys=True, indent=2, allow_nan=False) + '\n').encode('utf-8')


def _new(path, raw):
    path = _local(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('xb') as stream:
        stream.write(raw)


def _rebuild(target, data, raw):
    target = _local(target)
    target.mkdir(parents=True, exist_ok=False)
    # Only copy the in-memory snapshot just verified, never names supplied by JSON.
    for name, content in data.items():
        _new(target / name, content)
    if _sources(target) != data:
        raise ValueError('reconstruction drift')
    _new(target / MANIFEST, raw)  # publish last, without re-serializing
    if (target / MANIFEST).read_bytes() != raw:
        raise ValueError('reconstructed manifest drift')


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument('--create', type=Path)
    action.add_argument('--manifest', type=Path)
    parser.add_argument('--pin')
    parser.add_argument('--rebuild', type=Path)
    parser.add_argument('--public-dir', type=Path, help='separately approved P7 development splits only')
    args = parser.parse_args()
    if not sys.flags.isolated or not sys.dont_write_bytecode:
        parser.error('run with python -B -I')
    if args.create:
        if args.pin is not None or args.rebuild or args.public_dir:
            parser.error('--create is a separate, new-manifest-only operation')
        raw = _encode(_candidate(_sources(ROOT)))
        _new(args.create, raw)
        print(sha256(raw).hexdigest())
        return
    if not re.fullmatch('[0-9a-f]{64}', args.pin or ''):
        parser.error('independently recorded lowercase SHA-256 --pin required')
    raw = _local(args.manifest).read_bytes()
    if sha256(raw).hexdigest() != args.pin:
        raise ValueError('manifest pin mismatch')
    obj = json.loads(raw)
    if not isinstance(obj, dict) or not isinstance(obj.get('files'), dict):
        raise ValueError('invalid candidate manifest')
    data = _sources(ROOT)
    candidate = _candidate(data, obj['files'])
    if _encode(candidate) != raw:
        raise ValueError('candidate or environment drift')
    if args.public_dir:
        for name, expected in candidate['external']['public_p7']['sha256'].items():
            if sha256(_local(args.public_dir / name).read_bytes()).hexdigest() != expected:
                raise ValueError('public P7 split drift: ' + name)
        print('P7 public splits verified')
    if args.rebuild:
        _rebuild(args.rebuild, data, raw)
    print(candidate['version'], len(data), 'verified', args.pin)


if __name__ == '__main__':
    try:
        main()
    except (OSError, ValueError, SyntaxError, KeyError, ImportError, subprocess.SubprocessError) as exc:
        sys.exit(f'P20 rejected: {exc}')
