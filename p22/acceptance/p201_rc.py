"""Build a flat P20.1-A tree from a verified P20 base and explicit replacement files."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import re
import sys

ROOT = Path(__file__).absolute().parents[1]
ENTRY = 'acceptance/p201_rc.py'
LEGACY = 'acceptance/p20_rc.py'
OLD = 'docs/p20/candidate.json'
MANIFEST = 'docs/p201/candidate-a.json'
P20 = '32bcfaa8a93a5e749e93d49685cea601f7ba0a786acb7646c669cdb6fbb2bc4c'
VALIDATOR = 'e7afc6e4168bbe9380abaae4fd1c2954895c2b4e2932c048227d4dc8c2439b9c'
REPLACE = '''sampling probe ablation actions adapters agent campaign campaign_report context execution harness learned
    literature memory method_evidence p7_integrity paired_cycle research_trace sandbox schemas skills
    source_http sources study_runner supervisor v15 v15_report worker workspace'''.split()
NEW = 'deepseek egress live_budget live_cycle live_protocol paper_evidence worker_guard'.split()
TESTS = 'budget cycle harness papers protocol provider runtime'.split()
OVERLAY = {'study_runner.py', 'acceptance/p14_rc.py',
           *(f'src/mle_rec/{name}.py' for name in REPLACE + NEW),
           *(f'tests/test_p201_{name}.py' for name in TESTS)}


def sha(data):
    return sha256(data).hexdigest()


def check(ok, message):
    if not ok:
        raise ValueError(message)


def validator():
    # Only execute the independent verifier whose bytes were bound by the original PIN.
    path = ROOT / LEGACY
    check(path.resolve() == path and path.is_file(), 'invalid P20 verifier path')
    raw = path.read_bytes()
    check(sha(raw) == VALIDATOR, 'P20 verifier drift')
    ns = dict(__file__=str(path), __name__='p20_verifier')
    exec(compile(raw, str(path), 'exec'), ns)
    return ns


def inventory(base, names):
    """Reject additional importable code, hooks and bytecode before running a copy."""
    for folder in ('', 'src', 'src/mle_rec', 'backbone', 'benchmark_p7', 'tests', 'acceptance', 'configs/studies'):
        for path in (base / folder).glob('*'):
            name = path.relative_to(base).as_posix()
            if name in names:
                continue
            if path.name.lower() == '__pycache__' or path.suffix.lower() in (
                    '.py', '.pyc', '.pyd', '.so', '.pth', '.sql', '.ini') or (
                    folder == 'configs/studies' and path.suffix.lower() == '.json'):
                raise ValueError('unlisted module or cache: ' + name)
            if path.is_dir() and (folder in ('src/mle_rec', 'benchmark_p7', 'backbone') or
                    folder == 'src' and path.name != 'mle_rec' or
                    folder == 'acceptance' or folder == 'tests' and path.name != 'fixtures' or
                    folder == '' and path.name.lower() in ('mle_rec', 'study_runner', 'p7_final', 'mle')):
                raise ValueError('unexpected module directory: ' + name)


def snapshot(v, base, *, flat):
    local = v['_local']
    old = local(base / OLD).read_bytes()
    check(sha(old) == P20, 'old candidate PIN')
    frozen = json.loads(old)
    check(set(frozen['files']) == v['FILES'], 'old allowlist')
    # The old release-verifier test exercises an exact P20-only inventory. Run it on P20.
    names = (v['FILES'] | OVERLAY | {ENTRY, OLD}) - {'tests/test_p20_rc.py'}
    if flat:
        inventory(base, names)
        data = {name: local(base / name).read_bytes() for name in sorted(names)}
    else:
        legacy = v['_sources'](base)
        check(v['_encode'](v['_candidate'](legacy)) == old, 'base or environment drift')
        layer = local(base / 'p201')
        inventory(layer, OVERLAY)
        data = {name: local(layer / name).read_bytes() if name in OVERLAY else
                legacy[name] if name in legacy else local(base / name).read_bytes() for name in sorted(names)}
    for name in names - OVERLAY - {ENTRY, OLD}:
        check(sha(data[name]) == frozen['files'][name], 'inherited file drift: ' + name)
    check(all(sha(data[n]) != frozen['files'].get(n) for n in OVERLAY), 'redundant replacement')
    return data


def describe(v, data):
    checked = v['_candidate'](data)  # P7 anchors, P15 criteria, dependency versions
    old = json.loads(data[OLD])
    check(checked['environment'] == old['environment'], 'environment drift')
    versions = {n: v['_literal'](data, n) for n in NEW if n != 'egress'}
    return dict(version='p201-a', base_pin=P20, replacements=sorted(OVERLAY), files=checked['files'],
                environment=checked['environment'], external=checked['external'], contracts=versions,
                methods=checked['methods'], diagnostics=checked['diagnostics'],
                training_seeds=[42, 43, 44], campaign_seed=17, remote_seed=None,
                units={'LIVE-A':5,'LIVE-B':5,'LIVE-C':6}, validation=checked['initial_state']['validation'],
                provider=dict(id='deepseek-flash', thinking='disabled', temperature=0.3,
                              date=v['_literal'](data, 'live_budget', 'CHECKED'),
                              max_tokens=v['_literal'](data, 'deepseek', 'MAX_OUTPUT')),
                initial_state=dict(memory=[], skills=[], corpus='LIVE-B separately pinned; never bundled'),
                scope='Offline verification only. No live, data, financial or final-test authorization.')


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    command = parser.add_mutually_exclusive_group(required=True)
    command.add_argument('--create', type=Path)
    command.add_argument('--manifest', type=Path)
    parser.add_argument('--pin')
    parser.add_argument('--rebuild', type=Path)
    args = parser.parse_args()
    check(sys.flags.isolated and sys.dont_write_bytecode, 'use python -B -I')
    v = validator()
    flat = not (ROOT/'p201').exists()
    if args.create:
        check(not flat and not args.pin and not args.rebuild, 'create only once from reviewed overlay')
        raw = v['_encode'](describe(v, snapshot(v, ROOT, flat=False)))
        v['_new'](args.create, raw)
        print(sha(raw))
        return
    check(re.fullmatch('[a-f0-9]{64}', args.pin or ''), 'independent --pin required')
    raw = v['_local'](args.manifest).read_bytes()
    check(sha(raw) == args.pin, 'manifest PIN mismatch')
    data = snapshot(v, ROOT, flat=flat)
    check(v['_encode'](describe(v, data)) == raw, 'candidate or environment drift')
    if args.rebuild:
        target = v['_local'](args.rebuild)
        target.mkdir(parents=True, exist_ok=False)
        for name, content in data.items():
            v['_new'](target/name, content)
        check(snapshot(v, target, flat=True) == data, 'copy drift')
        v['_new'](target / MANIFEST, raw)
        check((target / MANIFEST).read_bytes() == raw, 'manifest copy drift')
    print('p201-a', len(data), 'verified', args.pin)


if __name__ == '__main__':
    main()
