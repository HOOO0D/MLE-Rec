"""Exercise the real isolated entry point. Only disposable copies are modified."""
from hashlib import sha256
import io
import json
import os
from pathlib import Path
import subprocess
import sys

import pytest

from acceptance import p20_rc as rc


ENTRY = 'acceptance/p20_rc.py'


def invoke(cwd, *args, ok=True, isolated=True, pythonpath='src'):
    env = {name: os.environ[name] for name in ('PATH', 'SystemRoot', 'TEMP', 'TMP', 'COMSPEC', 'PATHEXT')
           if name in os.environ}
    env.update(PYTHONPATH=str(pythonpath), CUDA_VISIBLE_DEVICES='-1', OMP_NUM_THREADS='1',
               HF_HUB_OFFLINE='1', TRANSFORMERS_OFFLINE='1', PYTEST_DISABLE_PLUGIN_AUTOLOAD='1')
    cmd = [sys.executable, '-B'] + (['-I'] if isolated else [])
    if args[0] != '-c':
        cmd.append(ENTRY)
    result = subprocess.run([*cmd, *args], cwd=cwd, env=env, text=True, capture_output=True, timeout=60)
    assert (result.returncode == 0) == ok, (result.stdout, result.stderr)
    return (result.stdout if ok else result.stderr).strip()


def historical_source(dest):
    """Exercise the original P20 verifier against its exact, pre-consolidation inventory."""
    revision = "6b901ccad6696943c52b076ff59284ba95245d6d"
    raw = (rc.ROOT / rc.MANIFEST).read_bytes()
    assert sha256(raw).hexdigest() == "32bcfaa8a93a5e749e93d49685cea601f7ba0a786acb7646c669cdb6fbb2bc4c"
    inventory = json.loads(raw)["files"]
    assert set(inventory) == rc.FILES
    env = {k: os.environ[k] for k in ("PATH", "SystemRoot", "TEMP", "TMP", "HOME", "USERPROFILE") if k in os.environ}
    env.update(GIT_NO_LAZY_FETCH="1", GIT_OPTIONAL_LOCKS="0", GIT_TERMINAL_PROMPT="0")
    names = sorted(inventory)
    raw_blobs = subprocess.check_output(
        ["git", "--no-replace-objects", "cat-file", "--batch"], cwd=rc.ROOT, env=env,
        input="".join(f"{revision}:{name}\n" for name in names).encode())
    blob_stream = io.BytesIO(raw_blobs)
    data = {}
    for name in names:
        header = blob_stream.readline().split()
        assert len(header) == 3 and header[1] == b"blob", f"Missing P20 Git history: {revision}"
        content = blob_stream.read(int(header[2]))
        assert blob_stream.read(1) == b"\n"
        if name in (rc.P7, rc.R2):
            content = content.replace(b"\n", b"\r\n")
        assert sha256(content).hexdigest() == inventory[name], name
        data[name] = content
    assert not blob_stream.read()
    rc._rebuild(dest, data, raw)
    return dest


@pytest.fixture(scope='module')
def candidate(tmp_path_factory):
    path = tmp_path_factory.mktemp('pin') / 'new.json'
    original = historical_source(path.parent / 'original')
    pin = invoke(original, '--create', path)
    raw = path.read_bytes()
    assert pin == sha256(raw).hexdigest()
    root = path.parent / 'r'
    invoke(original, '--manifest', path, '--pin', pin, '--rebuild', root)
    assert (root / rc.MANIFEST).read_bytes() == raw
    assert 'verified' in invoke(root, '--manifest', rc.MANIFEST, '--pin', pin)
    return root, pin


@pytest.fixture
def copy(tmp_path, candidate):
    root, pin = candidate
    clone = tmp_path / 'r'
    rc._rebuild(clone, rc._sources(root), (root / rc.MANIFEST).read_bytes())
    return clone, pin


def test_exact_allowlist_and_real_dependencies(candidate, tmp_path):
    root, pin = candidate
    manifest = json.loads((root / rc.MANIFEST).read_bytes())
    files = manifest['files']
    assert {x.relative_to(root).as_posix() for x in root.rglob('*') if x.is_file()} == {*files, rc.MANIFEST}
    assert all(sha256((root / name).read_bytes()).hexdigest() == digest for name, digest in files.items())
    assert not any(n.startswith(('docs/operator/', 'runs/', 'data/', '.git/', '.env'))
                   or n.endswith(('.pyc', '.pt', '.db', '.sqlite3', '.safetensors')) for n in files)
    assert manifest['historical_only'] == [rc.R2] and files[rc.MATRIX] == rc.ANCHORS[rc.MATRIX]
    assert set(manifest['environment']['packages']) == {'torch', 'numpy', 'filelock', 'PyYAML', 'pytest'}
    assert manifest['methods']['sampling'] == 'p7-sampler-v1'
    assert manifest['diagnostics'] == 'p7-observe-v1'
    assert not manifest['initial_state']['validated_skills']
    assert set(manifest['external']['public_p7']['sha256']) == {'train.tsv', 'search.tsv', 'confirm.tsv'}
    # Neither this path nor the original checkout can supply an import or config.
    (tmp_path / 'study_runner.py').write_text('raise RuntimeError("wrong tree")')
    pollution = os.pathsep.join(map(str, (tmp_path, rc.ROOT / 'src', rc.ROOT)))
    assert pin in invoke(root, '--manifest', rc.MANIFEST, '--pin', pin, pythonpath=pollution)
    invoke(root, '-c', '''
import sys, json
from pathlib import Path
root = Path.cwd()
sys.path[:0] = [str(root / 'src'), str(root)]
from acceptance import p12_skills, p15_collect, p17_sampler, p19_cycle, p20_chain, p20_matrix
from mle_rec import embedding
from mle_rec.study_runner import ROOT
assert ROOT == p15_collect.ROOT == root
manifest = json.loads(Path('docs/p20/candidate.json').read_bytes())
assert p20_matrix._candidate()[1] == manifest['files']
assert Path(p12_skills.task().source_dir) == root / 'tests/fixtures/source'
encoder = manifest['external']['bge']
assert not encoder['bundled'] and encoder['revision'] == embedding.REVISION and encoder['sha256'] == embedding.FILES
''', pythonpath=pollution)


def test_new_only_and_required_pin(candidate, tmp_path):
    root, pin = candidate
    check = ('--manifest', rc.MANIFEST, '--pin', pin)
    invoke(root, '--manifest', rc.MANIFEST, ok=False)
    invoke(root, '--manifest', rc.MANIFEST, '--pin', '0' * 64, ok=False)
    invoke(root, *check, isolated=False, ok=False)
    invoke(root, '--create', rc.MANIFEST, ok=False)
    invoke(root, '--create', tmp_path / 'new', '--rebuild', tmp_path / 'bad', ok=False)
    invoke(root, *check, '--rebuild', tmp_path, ok=False)
    assert not list(tmp_path.iterdir()) and sha256((root / rc.MANIFEST).read_bytes()).hexdigest() == pin


@pytest.mark.parametrize('name', [
    'study_runner.py', 'src/mle_rec/harness.py', 'src/mle_rec/context.py', 'src/mle_rec/skills.py',
    'src/mle_rec/sampling.py', 'src/mle_rec/embedding.py', 'src/mle_rec/memory.sql', 'backbone/score.json',
    'configs/benchmarks/p9_reply.json', 'configs/benchmarks/p7.json', 'configs/studies/v15.json',
    'acceptance/p18_evidence.py', 'acceptance/p20_chain.py', 'tests/test_p20_matrix.py', rc.MATRIX, rc.R2,
])
def test_refuse_byte_drift_before_rebuild(copy, name):
    root, pin = copy
    with (root / name).open('ab') as stream:
        stream.write(b' ')
    assert 'drift' in invoke(root, '--manifest', rc.MANIFEST, '--pin', pin, '--rebuild', 'out', ok=False)
    assert not (root / 'out').exists()


def test_never_import_before_verification(copy):
    root, pin = copy
    (root / 'src/mle_rec/__init__.py').write_text('from pathlib import Path\nPath("imported").touch()')
    assert 'drift' in invoke(root, '--manifest', rc.MANIFEST, '--pin', pin, ok=False)
    assert not (root / 'imported').exists()


@pytest.mark.parametrize('change', ['raw', 'path', 'missing', 'version', 'skill', 'encoder'])
def test_untrusted_manifest_is_not_a_copy_plan(copy, change):
    root, pin = copy
    path = root / rc.MANIFEST
    raw = path.read_bytes()
    obj = json.loads(raw)
    if change == 'path':
        obj['files']['../escape.py'] = 'a' * 64
    if change == 'missing':
        del obj['files']['study_runner.py']
    if change == 'version':
        obj['environment']['packages']['torch'] = 'other'
    if change == 'skill':
        obj['initial_state']['validated_skills'] = ['not-qualified']
    if change == 'encoder':
        obj['external']['bge']['revision'] = 'untrusted'
    mutated = raw + b'\n' if change == 'raw' else rc._encode(obj)
    path.write_bytes(mutated)
    assert 'pin mismatch' in invoke(root, '--manifest', rc.MANIFEST, '--pin', pin, ok=False)
    # Even a newly computed digest cannot change the verifier's local contract.
    invoke(root, '--manifest', rc.MANIFEST, '--pin', sha256(mutated).hexdigest(), '--rebuild', 'out', ok=False)
    assert not (root / 'out').exists() and not (root / 'escape.py').exists()


@pytest.mark.parametrize('name', ['src/mle_rec/extra.py', 'tests/test_p20_chain_more.py',
                                  'src/mle_rec/__pycache__/x.pyc', 'acceptance/__init__.py', 'tests/conftest.py',
                                  'mle_rec/__init__.py', 'acceptance/p15_collect/__init__.py'])
def test_injected_code_or_cache(copy, name):
    root, pin = copy
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.touch()
    invoke(root, '--manifest', rc.MANIFEST, '--pin', pin, ok=False)


def test_missing_and_linked_input(copy, tmp_path):
    root, pin = copy
    source = root / 'tests/fixtures/source/constants.py'
    external = source.rename(tmp_path / 'outside')
    invoke(root, '--manifest', rc.MANIFEST, '--pin', pin, ok=False)
    source.hardlink_to(external)
    assert 'regular file' in invoke(root, '--manifest', rc.MANIFEST, '--pin', pin, ok=False)


def test_never_copy_private_extras_or_use_implicit_data(copy):
    root, pin = copy
    check = ('--manifest', rc.MANIFEST, '--pin', pin)
    extras = ['runs/fake.sqlite3', 'docs/operator/notes.md', 'cache/model.safetensors', 'data/train.tsv']
    for name in extras:
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_bytes(b'not candidate data')
    invoke(root, *check, '--rebuild', 'clean')
    assert not any((root / 'clean' / name).exists() for name in extras)
    assert 'split drift' in invoke(root, *check, '--public-dir', 'data', '--rebuild', 'bad', ok=False)
    assert not (root / 'bad').exists()
