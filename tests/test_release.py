"""Round-trip the current release and both supported historical inventories."""
import json
import os
from pathlib import Path
import subprocess
import sys

import pytest


ROOT = Path(__file__).resolve().parents[1]
BUILD = "ops/p25/release.py"


def invoke(root, script, *args, ok=True):
    env = {k: os.environ[k] for k in ("PATH", "SystemRoot", "TEMP", "TMP", "COMSPEC", "PATHEXT")
           if k in os.environ}
    result = subprocess.run([sys.executable, "-I", "-B", "-S", script, *args], cwd=root,
                            env=env, capture_output=True, timeout=90)
    assert (result.returncode == 0) is ok, result.stderr


@pytest.fixture
def source(tmp_path):
    index = "docs/p27/core-274.json"
    files = json.loads((ROOT / index).read_bytes())["files"]
    root = tmp_path / "checkout"
    for name in [*files, index, BUILD]:
        source, target = ROOT / name, root / name
        assert source.resolve() == source and source.is_relative_to(ROOT)
        target.parent.mkdir(exist_ok=True, parents=True)
        target.write_bytes(source.read_bytes())
    return root


@pytest.mark.regression
@pytest.mark.parametrize("mode,entry", [("--p272", BUILD), ("--p257", BUILD), ("--legacy", "ops/p25/mainline.py"), ("--p24b", "ops/p25/rebuild.py")])
def test_reconstruct_prior_version(source, mode, entry):
    folder = source / "prior"
    invoke(source, BUILD, mode, folder)
    invoke(folder, entry)


@pytest.mark.security
def test_export_rejects_extra_benchmark_and_config_drift(source):
    folder = source / "export"
    invoke(source, BUILD, "--output", folder)
    invoke(folder, BUILD, "--verify", ".")
    invoke(source, BUILD, "--output", folder, ok=False)
    config = folder / "configs/experiments/no_memory.yaml"
    prev = config.read_bytes()
    config.write_bytes(prev + b"# drift\n")
    invoke(folder, BUILD, "--verify", ".", ok=False)
    config.write_bytes(prev)
    (folder / "benchmarks/recommendation/training/unknown.py").touch()
    invoke(folder, BUILD, ok=False)
