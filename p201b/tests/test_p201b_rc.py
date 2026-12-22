"""Offline release checks on disposable source-only trees, never on a study root."""
from hashlib import sha256
import json
import os
import shutil
import subprocess
import sys

import pytest

from acceptance import p201b_rc as rc


def invoke(root, *args, ok=True, isolated=True):
    env = {key: os.environ[key] for key in ('PATH', 'SystemRoot', 'TEMP', 'TMP', 'COMSPEC', 'PATHEXT')
           if key in os.environ}
    env.update(CUDA_VISIBLE_DEVICES='-1', OMP_NUM_THREADS='1', HF_HUB_OFFLINE='1',
               TRANSFORMERS_OFFLINE='1', PYTEST_DISABLE_PLUGIN_AUTOLOAD='1')
    flags = ['-B', '-I'] if isolated else ['-B']
    result = subprocess.run([sys.executable, *flags, rc.ENTRY, *args], cwd=root, env=env,
                            capture_output=True, text=True, timeout=60)
    assert (result.returncode == 0) == ok, (result.stdout, result.stderr)
    return (result.stdout if ok else result.stderr).strip()


@pytest.fixture(scope='module')
def candidate(tmp_path_factory):
    # Avoid copying a pytest temp directory, logs or other ambient resources. The B
    # manifest is a fixture here; the operator's independent PIN is still required.
    work = tmp_path_factory.mktemp('rc')
    root = work / 'b'
    if (rc.ROOT / 'p201b').exists():
        path = work / 'temporary.json'
        pin = invoke(rc.ROOT, '--create', path)
        invoke(rc.ROOT, '--manifest', path, '--pin', pin, '--rebuild', root)
    else:
        old = (rc.ROOT / rc.OLD).read_bytes()
        assert sha256(old).hexdigest() == rc.A_PIN
        raw = (rc.ROOT / rc.MANIFEST).read_bytes()
        pin = sha256(raw).hexdigest()
        allowed = set(json.loads(old)['files']) | rc.REGRESSION | {rc.MANIFEST, rc.OLD, rc.ENTRY}
        allowed.update(rc.OVERLAY.intersection(json.loads(raw)['replacements']))
        local = rc.validator()[1]['_local']
        for name in allowed:
            (root / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(local(rc.ROOT / name), root / name)
    assert pin in invoke(root, '--manifest', rc.MANIFEST, '--pin', pin)
    return root, pin


def test_standalone_roundtrip_and_test_closure(candidate, tmp_path):
    root, pin = candidate
    target = tmp_path / 'r'
    args = ('--manifest', rc.MANIFEST, '--pin', pin)
    invoke(root, *args, '--rebuild', target)
    assert pin in invoke(target, *args)
    raw = (target / rc.MANIFEST).read_bytes()
    assert sha256(raw).hexdigest() == pin
    manifest = json.loads(raw)
    files = manifest['files']
    old = json.loads((target / rc.OLD).read_bytes())['files']
    assert manifest['version'] == 'p201-b' and manifest['base_pin'] == files[rc.OLD] == rc.A_PIN
    assert files[rc.LEGACY] == rc.VALIDATOR
    assert set(manifest['replacements']) <= rc.OVERLAY
    assert old.keys() | rc.REGRESSION | {rc.OLD, rc.ENTRY} | set(manifest['replacements']) == files.keys()
    assert all(files[name] == old[name] for name in old.keys() - set(manifest['replacements']))
    assert {p.relative_to(target).as_posix() for p in target.rglob('*') if p.is_file()} == {*files, rc.MANIFEST}
    assert all(sha256((target / name).read_bytes()).hexdigest() == digest for name, digest in files.items())
    tests = {name for name in files if name.startswith('tests/test_')}
    assert len(tests) == 42 + sum(n.startswith('tests/') for n in manifest['replacements'])
    assert 'tests/test_p20_rc.py' not in tests
    assert not any(name.startswith(('runs/', 'p201/', 'p201b/', 'data/')) or name.endswith('.pyc') for name in files)
    assert not manifest['external']['public_p7']['bundled']
    invoke(root, *args, '--rebuild', target, ok=False)
    invoke(target, '--create', tmp_path / 'new.json', ok=False)
    invoke(target, '--manifest', rc.MANIFEST, ok=False)
    invoke(target, '--manifest', rc.MANIFEST, '--pin', '0' * 64, ok=False)
    invoke(target, *args, isolated=False, ok=False)


@pytest.mark.parametrize('name', [rc.LEGACY, rc.OLD, 'src/mle_rec/__init__.py', 'study_runner.py',
                                  'tests/test_pilot.py', 'docs/p66/dev1500/manifest.json',
                                  'tests/test_p201b_rc.py', 'tests/conftest.py', 'src/mle_rec/__pycache__/x.pyc'])
def test_drift_rejected_before_import_or_copy(candidate, tmp_path, name):
    original, pin = candidate
    root = shutil.copytree(original, tmp_path / 'bad')
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('ab') as stream:
        stream.write(b'\nfrom pathlib import Path\nPath("executed").touch()\n')
    target = tmp_path / 'out'
    invoke(root, '--manifest', rc.MANIFEST, '--pin', pin, '--rebuild', target, ok=False)
    assert not target.exists() and not (root / 'executed').exists()


def test_rehashed_manifest_cannot_expand_copy_plan(candidate, tmp_path):
    root = shutil.copytree(candidate[0], tmp_path / 'bad')
    manifest = root / rc.MANIFEST
    value = json.loads(manifest.read_bytes())
    value['replacements'].append('../outside.py')
    value['files']['../outside.py'] = '0' * 64
    raw = (json.dumps(value, sort_keys=True, indent=2) + '\n').encode()
    manifest.write_bytes(raw)
    error = invoke(root, '--manifest', rc.MANIFEST, '--pin', sha256(raw).hexdigest(), ok=False)
    assert 'invalid overlay inventory' in error


def test_sparse_overlay_inventory_and_links(tmp_path):
    local = rc.validator()[1]['_local']
    layer = tmp_path / 'p201b'
    layer.mkdir()
    path = layer / 'study_runner.py'
    path.write_text('pass\n')
    assert rc.inventory(local, layer, rc.OVERLAY) == {'study_runner.py'}
    extra = layer / 'unlisted.json'
    extra.touch()
    with pytest.raises(ValueError, match='unexpected candidate entry'):
        rc.inventory(local, layer, rc.OVERLAY)
    extra.unlink()
    (tmp_path / 'alias').hardlink_to(path)
    with pytest.raises(ValueError, match='regular file'):
        rc.inventory(local, layer, rc.OVERLAY)
