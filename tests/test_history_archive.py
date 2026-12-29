"""Recover P25.1 sources without executing them or touching the real run tree."""
import os
from pathlib import Path
import shutil
import subprocess
import sys

import pytest


ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def checkout(tmp_path):
    root = tmp_path / "review"
    for name in ("ops/p25/archive.py", "docs/p25/inventory.csv"):
        path = root / name
        path.parent.mkdir(exist_ok=True, parents=True)
        shutil.copyfile(ROOT / name, path)
    shutil.copytree(ROOT / "archive", root / "archive", symlinks=True)
    return root


def invoke(root, *args, ok=True):
    env = {k: os.environ[k] for k in ("PATH", "SystemRoot", "TEMP", "TMP", "COMSPEC", "PATHEXT")
           if k in os.environ}
    result = subprocess.run([sys.executable, "-I", "-B", "-S", "ops/p25/archive.py", *args],
                            cwd=root, capture_output=True, env=env, timeout=60)
    assert (result.returncode == 0) == ok, result.stderr


@pytest.mark.regression
def test_historical_restore_and_drift(checkout):
    invoke(checkout, "--restore", "runs/old")
    invoke(checkout, "--verify", "runs/old")
    old = checkout / "runs/old"
    assert len([p for p in old.rglob("*") if p.is_file()]) == 853
    assert not (old / "runs").exists()
    assert all((old / d).is_dir() for d in ("p201", "p201b", "p24b", "ops/p201c"))
    (old / "p201/study_runner.py").write_bytes(b"drift")
    invoke(checkout, "--verify", "runs/old", ok=False)
    invoke(checkout, "--restore", "runs/old", ok=False)
    assert (old / "p201/study_runner.py").read_bytes() == b"drift"


@pytest.mark.security
@pytest.mark.parametrize("name", ["base.zip", "manifest.json", "legacy/p201/study_runner.py",
                                  "legacy/p201/extra.py"])
def test_archive_drift_before_restore(checkout, name):
    invoke(checkout, "--restore", "elsewhere", ok=False)
    assert not (checkout / "elsewhere").exists()
    with (checkout / "archive" / name).open("ab") as stream:
        stream.write(b"invalid")
    invoke(checkout, "--restore", "runs/new", ok=False)
    assert not (checkout / "runs").exists()
