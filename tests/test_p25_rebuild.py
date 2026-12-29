"""Static P24b rebuild checks. Never import the staged project, read a runtime or start a model."""
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import sys
import zipfile

import pytest


ROOT = Path(__file__).resolve().parents[1]
BUILD = "ops/p25/rebuild.py"
INDEX = "docs/p25/p24b.json"
MANIFEST = "docs/p201/candidate-a.json"
PIN = "0392384ea6bd3832b3e3dc9485bc068b46e8823f7217a54a15635b6b3bcdabba"


def run(cwd, *args, ok=True):
    env = {k: os.environ[k] for k in ("PATH", "SystemRoot", "TEMP", "TMP", "COMSPEC", "PATHEXT")
           if k in os.environ}
    env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull, GIT_TERMINAL_PROMPT="0",
               CUDA_VISIBLE_DEVICES="-1", OMP_NUM_THREADS="1", HF_HUB_OFFLINE="1")
    result = subprocess.run(args, cwd=cwd, env=env, capture_output=True, timeout=60)
    assert (result.returncode == 0) == ok, result.stderr
    return result.stdout if ok else result.stderr


@pytest.fixture(scope="module")
def index(tmp_path_factory):
    # New local index only. No commit, parent checkout, experiment history or remote.
    repo = tmp_path_factory.mktemp("index")
    raw = (ROOT / INDEX).read_bytes()
    assert sha256(raw).hexdigest() == PIN
    names = set(json.loads(raw)["files"])
    assert len(names) == 139
    run(repo, "git", "init", "--quiet")
    # P25.4 keeps the replaced P24b inputs in a data-only historical archive.
    # Verify every original before using it to construct this old checkout fixture.
    expected = json.loads(raw)["files"]
    with (zipfile.ZipFile(ROOT / "docs/p25/p24b-originals.zip") as z,
          zipfile.ZipFile(ROOT / "docs/p25/p254-originals.zip") as prior):
        for name in names | {".gitattributes", BUILD, INDEX}:
            target = repo / name
            target.parent.mkdir(parents=True, exist_ok=True)
            data = z.read(name) if name in names and name in z.namelist() else (
                prior.read(name) if name in names and name in prior.namelist() else (ROOT / name).read_bytes())
            if name in expected:
                assert sha256(data).hexdigest() == expected[name]
            target.write_bytes(data)
    run(repo, "git", "-c", "core.autocrlf=false", "add", "--", ".")
    return repo, names


@pytest.mark.parametrize("mode", ["false", "true"])
def test_clean_checkout(index, tmp_path, mode):
    repo, names = index
    run(repo, "git", "-c", f"core.autocrlf={mode}", "checkout-index", "--all",
        "--prefix=" + tmp_path.as_posix() + "/")
    assert not (tmp_path / "runs").exists() and not (tmp_path / ".git").exists()
    command = [sys.executable, "-I", "-B", "-S", BUILD, "--output", "copy"]
    assert PIN.encode() in run(tmp_path, *command)
    copy = tmp_path / "copy"
    assert {p.relative_to(copy).as_posix() for p in copy.rglob("*") if p.is_file()} == names | {MANIFEST}
    assert (copy / MANIFEST).read_bytes() == (ROOT / INDEX).read_bytes()
    assert PIN.encode() in run(copy, sys.executable, "-I", "-B", "acceptance/p201_rc.py",
                               "--manifest", MANIFEST, "--pin", PIN)
    assert b"FileExistsError" in run(tmp_path, *command, ok=False)
    assert not (tmp_path / "runs").exists()


@pytest.mark.parametrize("name", ["acceptance/p201_rc.py", "src/mle_rec/actions.py",
                                  "docs/p14/candidate-r2.json", "docs/p7/benchmark_manifest.json", INDEX])
def test_reject_byte_drift_before_execution(index, tmp_path, name):
    repo, _ = index
    run(repo, "git", "checkout-index", "--all", "--prefix=" + tmp_path.as_posix() + "/")
    file = tmp_path / name
    if name == "acceptance/p201_rc.py":
        file.write_bytes(b"open('imported','w').close()")
    elif name.startswith(("docs/p14/", "docs/p7/")):
        file.write_bytes(file.read_bytes().replace(b"\r\n", b"\n"))
    else:
        file.write_bytes(file.read_bytes() + b" ")
    error = run(tmp_path, sys.executable, "-I", "-B", "-S", BUILD, "--output", "copy", ok=False)
    assert b"pinned input drift" in error
    assert not (tmp_path / "copy").exists() and not (tmp_path / "imported").exists()
