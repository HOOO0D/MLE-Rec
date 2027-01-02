"""Round-trip the current release and supported historical inventories."""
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
    index = "docs/p28/core-287.json"
    files = json.loads((ROOT / index).read_bytes())["files"]
    root = tmp_path / "checkout"
    for name in [*files, index, BUILD]:
        source, target = ROOT / name, root / name
        assert source.resolve() == source and source.is_relative_to(ROOT)
        target.parent.mkdir(exist_ok=True, parents=True)
        target.write_bytes(source.read_bytes())
    return root


@pytest.mark.regression
@pytest.mark.parametrize("mode,entry", [("--p286", BUILD), ("--p285", BUILD), ("--p284", BUILD), ("--p283", BUILD), ("--p282", BUILD), ("--p274", BUILD), ("--p272", BUILD), ("--p257", BUILD), ("--legacy", "ops/p25/mainline.py"), ("--p24b", "ops/p25/rebuild.py")])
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


@pytest.mark.regression
@pytest.mark.parametrize("autocrlf", ["true", "false"])
def test_frozen_bytes_survive_checkout(source, autocrlf):
    """Use a new local Git index. No checkout operations on the developer's tree."""
    dest = source.parent / "detached"
    env = {k: os.environ[k] for k in ("PATH", "SystemRoot", "TEMP", "TMP", "COMSPEC", "PATHEXT")
           if k in os.environ}
    env.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1", GIT_TERMINAL_PROMPT="0")

    def git(*args):
        subprocess.run(["git", "-c", "core.autocrlf=" + autocrlf, *args], cwd=source, env=env,
                       check=True, capture_output=True, timeout=90)

    git("init", "--quiet")
    git("add", "--force", "--", ".")
    git("checkout-index", "--all", "--prefix=" + dest.absolute().as_posix() + "/")
    assert (dest / BUILD).read_bytes() == (source / BUILD).read_bytes()
    invoke(dest, BUILD, "--verify", ".")
