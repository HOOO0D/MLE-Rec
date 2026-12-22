"""Reconstruct a flat, offline P20.1-B candidate from pinned A and a sparse B overlay."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import re
import sys

ROOT = Path(__file__).absolute().parents[1]
ENTRY = 'acceptance/p201b_rc.py'
LEGACY = 'acceptance/p201_rc.py'
OLD = 'docs/p201/candidate-a.json'
MANIFEST = 'docs/p201/candidate-b.json'
A_PIN = '3f764e5e92c46a4b204de69de0e416e47ca0877b14efa19a5df5bf91298470a5'
VALIDATOR = '3a103a262bf9cca129a203ea115b23e899395aa2b5fca3de3e3bf46ef656ef4d'
MODULES = '''live_protocol v15 live_cycle harness learned p7_integrity egress deepseek actions
    method_evidence v15_report paper_evidence sources source_http literature'''.split()
OVERLAY = {
    'study_runner.py', 'acceptance/p201b_dry.py', 'acceptance/p201b_collect.py',
    *(f'src/mle_rec/{name}.py' for name in MODULES),
    *(f'tests/test_p201b_{name}.py' for name in 'protocol driver rc collect papers'.split()),
}
# Supplement A's immutable tests. The exact P20 inventory test stays on the P20 tree.
TESTS = '''acceptance amazon benchmark_p7 calibration campaign context diagnostics dynamics
    evolution harness llm memory p8 p9 p10 p11 pilot pipeline_closure scientific torch_contract verification'''.split()
REGRESSION = {
    *(f'tests/test_{name}.py' for name in TESTS),
    *(f'acceptance/{name}.py' for name in 'scenarios p8_fidelity pilot_plan pilot_audit pipeline_replay'.split()),
    *(f'calibration/{name}.py' for name in '__init__ audit curves reliability'.split()),
    *(f'dynamics/{name}.py' for name in '__init__ probe run'.split()),
    'configs/tasks/skill-study.yaml',
    # acceptance.scenarios constructs its task paths dynamically.
    *(f'acceptance/ranking/{name}.py' for name in ('train_entry', 'eval_entry', 'model')),
    # test_pilot calls pilot_plan.generate with these tracked aggregate fixtures only.
    'docs/p67/evidence/history.json', 'docs/p66/audit/audit.json', 'docs/p66/dev1500/manifest.json',
    'docs/p66/dev1500/measurements.csv', 'docs/p66/dev1500/reliability.json',
    'docs/p66/calibration_report.md', 'docs/p66/recommended_protocol.md',
}
REGRESSION_PIN = '6756cbcb34203b1135ba24188e5ac0b450da6141b8cb2784c8b9eac685798790'


def sha(raw):
    return sha256(raw).hexdigest()


def check(ok, message):
    if not ok:
        raise ValueError(message)


def validator():
    path = ROOT / LEGACY
    check(path.resolve() == path and path.is_file() and path.lstat().st_nlink == 1, 'invalid A verifier path')
    raw = path.read_bytes()
    check(sha(raw) == VALIDATOR, 'A verifier drift')
    a = dict(__file__=str(path), __name__='p201_a_verifier')
    exec(compile(raw, str(path), 'exec'), a)
    return a, a['validator']()  # A independently verifies the P20 verifier before loading it.


def inventory(local, base, allowed):
    """List only allowlisted subtrees; reject links, hooks, caches and extraneous files."""
    dirs = {p.as_posix() for name in allowed for p in Path(name).parents}
    found = set()
    pending = [local(base)]
    while pending:
        for path in pending.pop().iterdir():
            name = path.relative_to(base).as_posix()
            if name in dirs and local(path).is_dir():
                pending.append(path)
            elif name in allowed and local(path).is_file():
                found.add(name)
            else:
                raise ValueError('unexpected candidate entry: ' + name)
    return found


def snapshot(a, v, base, *, flat, replacements=()):
    local = v['_local']
    old = local(base / OLD).read_bytes()
    check(sha(old) == A_PIN, 'A manifest PIN mismatch')
    frozen = json.loads(old)['files']
    extras = REGRESSION | {ENTRY, OLD}
    if flat:
        # Never use paths from B JSON as a copy plan. Identical A/B bytes are allowed,
        # so retain the pinned overlay membership, not just the set of changed hashes.
        layer = OVERLAY.intersection(replacements)
        check(sorted(layer) == replacements, 'invalid overlay inventory')
        names = frozen.keys() | extras | layer
        check(inventory(local, base, names | {MANIFEST}) == names | {MANIFEST}, 'flat inventory drift')
        data = {name: local(base / name).read_bytes() for name in sorted(names)}
    else:
        # Verify *all* A bytes before replacing even one. No dependency on a runs/ copy.
        data = a['snapshot'](v, base, flat=False)
        check(v['_encode'](a['describe'](v, data)) == old, 'A source or environment drift')
        tests = {name[6:] for name in v['FILES'] | REGRESSION if name.startswith('tests/')}
        check(inventory(local, base / 'tests', tests) == tests, 'workspace test inventory drift')
        root = base / 'p201b'
        layer = inventory(local, root, OVERLAY)
        data.update({name: local(base / name).read_bytes() for name in sorted(extras)})
        data.update({name: local(root / name).read_bytes() for name in sorted(layer)})
    check(data[OLD] == old, 'A manifest drift')
    for name in frozen.keys() - layer:
        check(sha(data[name]) == frozen[name], 'inherited A file drift: ' + name)
    regression = {name: sha(data[name]) for name in REGRESSION}
    check(sha(v['_encode'](regression)) == REGRESSION_PIN, 'regression dependency drift')
    return data, sorted(layer)


def describe(a, v, data, layer):
    # Recompute contracts, P7/P15 anchors and dependency versions from B, not A metadata.
    candidate = a['describe'](v, data)
    candidate.update(version='p201-b', base_pin=A_PIN, replacements=layer,
                     regression=sorted(REGRESSION),
                     scope='Offline CPU rehearsal only. No network, data, model, financial or final-test authorization.')
    return candidate


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument('--create', type=Path)
    action.add_argument('--manifest', type=Path)
    parser.add_argument('--pin')
    parser.add_argument('--rebuild', type=Path)
    args = parser.parse_args()
    check(sys.flags.isolated and sys.dont_write_bytecode, 'use python -B -I')
    a, v = validator()
    flat = not v['_local'](ROOT / 'p201b').exists()
    if args.create:
        check(not flat and args.pin is None and not args.rebuild, 'create only from reviewed overlay')
        data, layer = snapshot(a, v, ROOT, flat=False)
        raw = v['_encode'](describe(a, v, data, layer))
        v['_new'](args.create, raw)
        print(sha(raw))
        return
    check(re.fullmatch('[a-f0-9]{64}', args.pin or ''), 'independent --pin required')
    raw = v['_local'](args.manifest).read_bytes()
    check(sha(raw) == args.pin, 'manifest PIN mismatch')
    if flat:
        check(v['_local'](ROOT / MANIFEST).read_bytes() == raw, 'embedded manifest drift')
    data, layer = snapshot(a, v, ROOT, flat=flat, replacements=json.loads(raw)['replacements'])
    check(v['_encode'](describe(a, v, data, layer)) == raw, 'candidate or environment drift')
    if args.rebuild:
        target = v['_local'](args.rebuild)
        check(not flat or not target.is_relative_to(ROOT), 'rebuild outside the flat source tree')
        target.mkdir(parents=True, exist_ok=False)
        for name, content in data.items():
            v['_new'](target / name, content)
        check(inventory(v['_local'], target, set(data)) == data.keys(), 'copy inventory drift')
        for name, content in data.items():
            check(v['_local'](target / name).read_bytes() == content, 'copy drift: ' + name)
        v['_new'](target / MANIFEST, raw)  # Publish the verified manifest last.
        check(v['_local'](target / MANIFEST).read_bytes() == raw, 'manifest copy drift')
    print('p201-b', len(data), 'verified', args.pin)


if __name__ == '__main__':
    main()
