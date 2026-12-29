"""Check detached tree integrity on fresh synthetic copies only."""
import json
from pathlib import Path
import zipfile
import subprocess
import sys

import pytest


ROOT = Path(__file__).resolve().parents[1]
BUILD = "ops/p25/mainline.py"


def verify(folder, ok=True):
    args = [sys.executable, "-I", "-B", "-S", BUILD, "--verify", "."]
    result = subprocess.run(args, cwd=folder, capture_output=True, timeout=60)
    assert (result.returncode == 0) == ok, result.stderr


@pytest.fixture
def detached(tmp_path):
    folder = tmp_path / "copy"
    names = json.loads((ROOT / "docs/p25/p254.json").read_bytes())["files"]
    with zipfile.ZipFile(ROOT / "docs/p25/p254-originals.zip") as old:
        for name in set(names) | {"docs/p25/p254.json", BUILD}:
            path = folder / name
            path.parent.mkdir(exist_ok=True, parents=True)
            path.write_bytes(old.read(name) if name in old.namelist() else (ROOT / name).read_bytes())
    return folder


def test_without_git_or_runs(detached):
    assert not (detached / "runs").exists() and not (detached / ".git").exists()
    verify(detached)


@pytest.mark.parametrize("name", ["decision/stages.py", "decision/extra.py",
                                  "knowledge/__init__.py", "knowledge/injected/code.py"])
def test_reject_changed_or_unlisted_nested_source(detached, name):
    path = detached / "src/mle_rec" / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("raise SystemExit(0)\n", encoding="utf8")
    verify(detached, ok=False)
