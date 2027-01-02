"""Lifecycle and authorization boundaries. No external requests or real credentials."""
import argparse
from contextlib import contextmanager
from datetime import datetime
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from mle_rec import deepseek, live_budget
from mle_rec.experiment import cli, live, presentation
from mle_rec.experiment.transport_guard import LiveGuard
from mle_rec.skills import digest


def parse(monkeypatch, *argv):
    monkeypatch.setattr("sys.argv", ["experiment.py", *argv])
    return cli.parse(argparse.ArgumentParser(allow_abbrev=False), ["intent_review"])


@pytest.mark.security
@pytest.mark.parametrize("command,flags", [
    ("freeze", ["--live"]), ("freeze", ["--price-calendar", "regular"]),
    ("run", ["--authorize-live"]), ("resume", ["--live", "--approve-batch", "a"*64]),
    ("baseline", ["--live", "--price-date", "2030-01-01", "--authorize-live"]),
    ("continue", ["--live"]), ("results", ["--authorize-live"]), ("status", ["--price-date", ""]),
])
def test_invalid_combinations(monkeypatch, command, flags):
    with pytest.raises(SystemExit):
        parse(monkeypatch, command, "--name", "example", *flags)


def assignment():
    date = datetime.now(live_budget.BJ).date().isoformat()
    spec = dict(live=True, provider=deepseek.profile(),
                runtime=dict(live=True, provider=deepseek.profile(), price_date=date))
    args = SimpleNamespace(live=True, authorize_live=True, attest_controls=True,
                           approve_batch=digest(spec), price_date=date)
    return spec, args


@pytest.mark.security
@pytest.mark.parametrize("key,value", [("authorize_live", False), ("attest_controls", False),
                                       ("approve_batch", "1"*64), ("price_date", "2000-01-01")])
def test_exact_live_approval(key, value):
    spec, args = assignment()
    assert live.approval(args, spec)["approve_batch"] == digest(spec)
    setattr(args, key, value)
    with pytest.raises(ValueError):
        live.approval(args, spec)


@pytest.mark.security
@pytest.mark.parametrize("key", ["unknown", "pending", "overrun", "blocked"])
def test_unsettled_never_arms(key):
    spec, args = assignment()
    guard = Mock()
    bill = dict(live=True, reserved_calls=0, unknown=0, overrun=0, blocked=False)
    bill["reserved_calls" if key == "pending" else key] = 1
    with pytest.raises(ValueError):
        live.continue_live(None, spec, None, bill, args, None, guard)
    guard.authorized.assert_not_called()


@pytest.mark.security
def test_transport_window_closes_on_exception(tmp_path):
    guard = LiveGuard(tmp_path)
    client = SimpleNamespace(host="api.deepseek.com", port=443)
    event = ("http.client.send", (client, b"POST /chat/completions HTTP/1.1\r\n"))

    @contextmanager
    def fake():
        assert guard.reading and not guard.armed
        yield

    with pytest.raises(ValueError):
        guard(*event)
    with pytest.raises(RuntimeError):
        with guard.authorized({"injected": fake}, 1):
            assert not guard.reading
            with pytest.raises(ValueError):
                guard("socket.getaddrinfo", ("other.invalid", 443))
            with pytest.raises(ValueError):
                guard("subprocess.Popen", ("git", "git", None, {"DUMMY_TOKEN": "fixture"}))
            guard(*event)
            with pytest.raises(ValueError):
                guard(*event)
            raise RuntimeError
    assert not guard.armed and not guard.reading and guard.posts == 1


def test_cost_summary_does_not_claim_an_invoice():
    state = presentation.accounting(dict(live=True, calls=2, receipts=[dict(sent=True), dict(sent=False)],
                                         estimated_cny=None))
    assert state["real_requests"] == 1 and state["actual_cny"] is None
    assert "receipts" not in state


@pytest.mark.security
def test_live_branch_checks_baseline_before_enabling_transport(tmp_path, monkeypatch):
    spec, args = assignment()
    spec["runtime"]["budget"] = {"roles": {"main": {"calls": 3}}}
    args.approve_batch = digest(spec)
    bill = dict(live=True, calls=1, unknown=0, reserved_calls=0, overrun=0, blocked=False)
    guard = LiveGuard(tmp_path)
    events = []

    @contextmanager
    def injected():
        events.append("inject")
        yield
        events.append("release")

    def ready(*_):
        assert not guard.armed
        events.append("verify")

    def dispatch(batch, cell, **options):
        assert options == dict(authorize_live=True, approve_batch=args.approve_batch,
                               price_date=args.price_date, resume=True)
        assert guard.armed and guard.limit == 2
        events.append(cell)
        return {"status": "COMPLETED"}

    monkeypatch.setattr(live, "ready", ready)
    monkeypatch.setattr(live.study_runner, "run_cell", dispatch)
    monkeypatch.setattr(live_budget, "summary", lambda _: bill)
    live.continue_live(tmp_path, spec, None, bill, args, {"injected": injected}, guard)
    assert events == ["verify", "inject", "LIVE-C_17", "release"] and not guard.armed


@pytest.mark.security
def test_live_freeze_rejects_unreviewed_price_before_input(tmp_path, monkeypatch):
    from mle_rec.experiment import batch
    from mle_rec.study_runner import ROOT
    spec, args = assignment()
    args.review_pricing = "invalid"
    args.experiment = "intent_review"
    freeze = Mock()
    monkeypatch.setattr(batch, "freeze_batch", freeze)
    with pytest.raises(ValueError, match="unreviewed"):
        batch.freeze(tmp_path, ROOT, args)
    freeze.assert_not_called()


@pytest.mark.integration
def test_interrupted_baseline_resumes_without_enabling_decisions(tmp_path, monkeypatch):
    from mle_rec.experiment import launch
    folder = tmp_path / "demo"
    saved = dict(status="PAUSED", baseline=None, iterations=0, calls=0)
    bill = dict(blocked=False, reserved_calls=0, overrun=0, unknown=0, calls=0, roles={"main": {}})
    monkeypatch.setattr(live_budget, "summary", lambda _: bill)
    monkeypatch.setattr(live_budget, "_read", lambda _: (saved, []))
    run = Mock(return_value=dict(saved, baseline="ok", status="READY", champion=0))
    monkeypatch.setattr(launch.study_runner, "run_cell", run)
    monkeypatch.setattr(launch.presentation, "status", lambda *_: "READY")
    args = SimpleNamespace(command="resume", live=False)
    assert launch.advance(args, folder, {}, None, None, None) == "READY"
    run.assert_called_once_with(folder / "batch", "LIVE-C_17", baseline_only=True, resume=True, simulate=True)


@pytest.mark.e2e
def test_staged_resume_after_settled_acquisition(tmp_path, monkeypatch):
    from mle_rec.experiment import launch
    from mle_rec.storage import Store
    from mle_rec.study_runner import ROOT
    folder = tmp_path / "demo-staged"

    def execute(*argv):
        args = parse(monkeypatch, *argv, "--name", "staged")
        return launch.execute(args, ROOT, folder, {})

    registered = execute("freeze", "--experiment", "intent_review")
    assert registered["status"] == "FROZEN"
    assert execute("baseline")["calls_simulated"] == 0
    save = Store.save

    def interrupt(store, state, row, action, **details):
        save(store, state, row, action, **details)
        if action == "operation_result":
            raise KeyboardInterrupt

    with monkeypatch.context() as patch:
        patch.setattr(Store, "save", interrupt)
        with pytest.raises(KeyboardInterrupt):
            execute("resume")
    interim = execute("status")
    assert interim["calls_simulated"] == 1 and not interim["blocked"]
    assert interim["batch"] == registered["batch"]
    result = execute("resume")
    assert result["status"] == "COMPLETED" and result["calls_simulated"] == 30
    assert result["real_requests"] == 0 and len(result["rounds"]) == 7
    assert result == execute("results") == execute("seal")
    with pytest.raises(ValueError, match="sealed"):
        execute("resume")
