"""Public offline entry, exercised against copies of the frozen core."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

import pytest


ROOT = Path(__file__).resolve().parents[1]


def invoke(root, *args, ok=True):
    env = {k: os.environ[k] for k in ("PATH", "SystemRoot", "TEMP", "TMP", "COMSPEC", "PATHEXT",
                                    "USERPROFILE", "LOCALAPPDATA", "WINDIR") if k in os.environ}
    p = subprocess.run([sys.executable, "-I", "-B", "-S", "experiment.py", *args], cwd=root,
                       env=env, capture_output=True, timeout=480)
    assert (p.returncode == 0) == ok, p.stderr[-500:]
    if ok:
        return json.loads(p.stdout)
    assert b"Traceback" not in p.stderr
    return p.stderr


@pytest.mark.integration
def test_public_plan_matches_study_runner():
    from mle_rec.experiment.config import read_config
    from mle_rec.skills import digest

    info = invoke(ROOT, "check")
    assert info["device"] == "cpu" and info["transport"] == "simulated"
    assert {"active_memory", "no_memory", "passive_memory", "related_memory",
            "memory_with_skill", "skill_review", "intent_review"} == set(info["profiles"])
    for name in info["profiles"]:
        profile = read_config(ROOT / "configs/experiments" / (name + ".yaml"))
        assert invoke(ROOT, "plan", "--experiment", name) == dict(
            experiment=profile, experiment_sha256=digest(profile))


@pytest.mark.security
@pytest.mark.parametrize("args", [("run", "--live"), ("run", "--env-file", "forbidden"),
                                  ("run", "--gpu"), ("run", "--experiment", "../hidden"),
                                  ("continue", "--resume")])
def test_no_unauthorized_switch_or_profile(tmp_path, args):
    # Parsing and configuration validation must precede creating any study.
    import runpy
    import contextlib
    from io import StringIO
    from unittest.mock import patch

    main = runpy.run_path(str(ROOT / "experiment.py"))["main"]
    # Exercise the real parser even when the verifier itself is replaced.
    from mle_rec.experiment import cli
    ready = lambda: ({}, {}, {"profiles": ("no_memory",)})
    with patch.dict(main.__globals__, ROOT=tmp_path, prepare=ready), \
            patch.object(runpy, "run_path", return_value={"parse": cli.parse}), \
            patch.object(sys, "argv", ["experiment.py", *args, "--name", "invalid"]), \
            contextlib.redirect_stderr(StringIO()), pytest.raises(SystemExit) as err:
        main()
    assert err.value.code == 2 and not (tmp_path / "runs").exists()


@pytest.mark.security
@pytest.mark.parametrize("name", ["..", "../paid", "D:/x", "abc\\other", " "])
def test_name_cannot_escape_demo_directory(name):
    import runpy
    api = runpy.run_path(str(ROOT / "experiment.py"))
    with pytest.raises(api["DemoError"]):
        api["location"](name)


@pytest.mark.e2e
def test_exported_demo_and_receipt_integrity(tmp_path):
    root = tmp_path / "app"
    index = "docs/p28/core-287.json"
    files = json.loads((ROOT / index).read_bytes())["files"]
    for n in [*files, index, "ops/p25/release.py", "experiment.py"]:
        source, dest = ROOT / n, root / n
        assert source.resolve() == source and source.is_relative_to(ROOT)
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, dest)
    name = ("--name", "tiny")
    ready = invoke(root, "run", *name, "--experiment", "no_memory", "--baseline-only")
    assert ready["status"] == "READY" and ready["calls_simulated"] == ready["real_requests"] == 0
    assert invoke(root, "status", *name)["remaining"]["calls"] == 36
    invoke(root, "run", *name, ok=False)
    invoke(root, "results", *name, ok=False)
    result = invoke(root, "continue", *name)
    assert result == invoke(root, "results", *name)
    assert result["calls_simulated"] == result["abstentions"] == 3
    assert result["real_requests"] == result["actual_cny"] == result["measured"] == 0
    assert result["rounds"][0]["measured_seeds"] == 3
    assert invoke(root, "status", *name)["sealed"]
    invoke(root, "continue", *name, ok=False)
    report = root / result["report"]
    report.write_text("{}", encoding="utf8")
    invoke(root, "results", *name, ok=False)
