"""Check study ownership and authorization without making any provider requests."""
import ast
from contextlib import contextmanager
from pathlib import Path

import pytest

from mle_rec import deepseek, live_protocol, v15
from mle_rec.experiment import (
    assignment, authorization, design, freeze, integrity, runner, sealing, simulation,
)


@pytest.mark.unit
def test_legacy_entry_points_delegate_to_owners():
    exports = {
        design: ("arms", "validate_task", "advice", "encoder"),
        assignment: ("resolve",),
        freeze: ("freeze_batch", "persist"),
        integrity: ("verify", "check_start"),
        authorization: ("authorize",),
        runner: ("execute", "_execute"),
        sealing: ("closure", "sealed"),
        simulation: ("sampling_plan", "replies_for"),
    }
    assert design.VERSION == v15.VERSION == "p7-v15"
    for owner, names in exports.items():
        for name in names:
            assert getattr(v15, name) is getattr(owner, name)


@pytest.mark.regression
def test_runtime_does_not_import_legacy_dispatch():
    root = Path(__file__).resolve().parents[1]
    files = [root / "study_runner.py", root / "experiment.py", *(root / "src/mle_rec").rglob("*.py")]
    for file in files:
        for node in ast.walk(ast.parse(file.read_bytes())):
            if isinstance(node, (ast.Import, ast.ImportFrom)):
                names = [alias.name for alias in node.names]
                if isinstance(node, ast.ImportFrom) and node.module:
                    names.append(node.module)
                assert all(name.split(".")[-1] != "v15" for name in names), (file, node.lineno)


@pytest.mark.security
@pytest.mark.parametrize("live", [False, True])
def test_dispatch_scope_closes_on_interruption(monkeypatch, tmp_path, live):
    events = []
    spec = {"runtime": {}}
    cell = {"id": "LIVE-C_17"}
    assignment_token = object()
    pin, date = ("batch-pin", "2026-12-30") if live else (None, None)

    def controls(*args):
        assert args == (spec, live, not live, pin, date)
        events.append("controls")

    def resolve(*args):
        events.append("resolve")
        return assignment_token

    @contextmanager
    def scope():
        events.append("enter")
        try:
            yield
        finally:
            events.append("leave")

    def interrupted(*args):
        assert args == (tmp_path, spec, cell, assignment_token, True, False, date)
        events.append("run")
        raise InterruptedError

    monkeypatch.setattr(live_protocol, "controls", controls)
    monkeypatch.setattr(runner, "resolve", resolve)
    monkeypatch.setattr(deepseek, "authorized", scope)
    monkeypatch.setattr(runner, "_execute", interrupted)
    with pytest.raises(InterruptedError):
        runner.execute(tmp_path, spec, None, cell, live, True, False,
                       simulate=not live, approve_batch=pin, price_date=date)
    expected = ["enter", "run", "leave"] if live else ["run"]
    assert events == ["controls", "resolve", *expected]
