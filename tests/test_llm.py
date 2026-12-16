"""P6.1 acceptance. All HTTP traffic is intercepted before any network access."""
import io
import json
import sys
import urllib.error
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

import pytest

from mle_rec.agent import OpenAICompatible, ProviderUnavailable
from mle_rec.cli import entry
from mle_rec.harness import Harness
from mle_rec.llm import PRICES, REQUIRED
from mle_rec.schemas import TaskSpec
from mle_rec.storage import Store

DUMMY = "offline-canary-828114f"
URL = "https://fixture.invalid/v1/chat/completions"
PLAN = dict(hypothesis="Lower error", plan="Compare seeds", modification_summary="Change step",
            change=dict(file="model.py", variable="STEP_SIZE", value=0.75))


@pytest.fixture(autouse=True)
def transport(monkeypatch):
    for key, value in zip(REQUIRED + PRICES, (URL, "fixture-model", DUMMY, "1", "3")):
        monkeypatch.setenv(key, value)
    with patch("mle_rec.agent.urllib.request.build_opener") as opener:
        yield opener.return_value.open


def response(data, usage=True):
    payload = dict(choices=[dict(message=dict(content=json.dumps(data)))])
    if usage:
        payload["usage"] = dict(prompt_tokens=100, completion_tokens=20)
    return io.BytesIO(json.dumps(payload).encode())


def harness(tmp_path, budget=8):
    task = TaskSpec.load(Path(__file__).resolve().parents[1] / "configs/tasks/mock.yaml")
    task = replace(task, provider="openai_compatible", llm_call_budget=budget)
    h = Harness.initialize(tmp_path, task)
    assert h.run("baseline")["calls"] == 0
    return h


def test_check_requires_live_flag(tmp_path, monkeypatch, capsys, transport):
    path = tmp_path / ".env"
    path.write_text(f'MLE_REC_ENDPOINT={URL}\nMLE_REC_MODEL="fixture-model"\n'
                    f'MLE_REC_API_KEY={DUMMY}\n', encoding="utf-8-sig")
    args = ["mle.py", "--env-file", str(path), "llm-check"]
    monkeypatch.setattr(sys, "argv", args)
    assert entry() == 0
    assert json.loads(capsys.readouterr().out)["requests"] == 0
    transport.assert_not_called()
    transport.return_value = response({"ok": True})
    monkeypatch.setattr(sys, "argv", args + ["--live"])
    assert entry() == 0
    result = capsys.readouterr()
    assert DUMMY not in str(result)
    assert json.loads(result.out)["estimated_usd"] is None
    transport.assert_called_once()
    req = transport.call_args.args[0]
    assert req.get_header("Authorization") == "Bearer " + DUMMY
    assert json.loads(req.data)["messages"][1]["content"] == "{}"
    assert DUMMY.encode() not in req.data
    path.write_text("MLE_REC_ENDPOINT=https://else.invalid\nMLE_REC_MODEL=fixture\n")
    assert entry() == 1
    assert "missing provider settings" in capsys.readouterr().err
    assert transport.call_count == 1


@pytest.mark.parametrize("url", ["http://fixture.invalid", "https://user:pw@host", "https://host/?key=x"])
def test_bad_endpoint(monkeypatch, transport, url):
    monkeypatch.setenv("MLE_REC_ENDPOINT", url)
    with pytest.raises(ValueError, match="HTTPS"):
        OpenAICompatible().complete("check", {})
    transport.assert_not_called()


@pytest.mark.parametrize("data", [None, {"ok": 1}, {"ok": True, "extra": 0}])
def test_invalid_probe_reply(transport, data):
    transport.return_value = response(data)
    with pytest.raises(RuntimeError, match="invalid provider JSON"):
        OpenAICompatible().complete("check", {})


def test_malformed_numeric_patch_and_no_usage(transport):
    provider = OpenAICompatible()
    transport.return_value = response(dict(PLAN, change=dict(PLAN["change"], value=True)), False)
    with pytest.raises(RuntimeError):
        provider.complete("plan", {})
    assert provider.receipt["input_tokens"] is None
    assert provider.receipt["estimated_usd"] is None
    assert provider.receipt["status"] == "INVALID_RESPONSE"


def test_provider_pause_resume_budget_and_no_secret(tmp_path, monkeypatch, transport):
    h = harness(tmp_path)
    monkeypatch.delenv("MLE_REC_API_KEY")
    with pytest.raises(ValueError, match="missing provider settings"):
        h.run("run")
    db = Store(h.root)
    assert len(db.history()) == 1 and db.load()[1]["calls"] == 0
    db.db.close()
    monkeypatch.setenv("MLE_REC_API_KEY", DUMMY)
    transport.side_effect = [
        urllib.error.HTTPError(URL, 429, DUMMY, {}, None), response(PLAN),
        TimeoutError(DUMMY), response({"reflection": "Evidence recorded."})]
    with pytest.raises(ProviderUnavailable, match="HTTP 429"):
        h.run("run")
    monkeypatch.setenv("MLE_REC_MODEL", "different")
    with pytest.raises(ValueError, match="changed"):
        h.run("resume")
    monkeypatch.setenv("MLE_REC_MODEL", "fixture-model")
    with pytest.raises(ProviderUnavailable, match="timed out"):
        h.run("resume")
    s = h.run("resume")
    assert s["status"] == "READY" and s["calls"] == 4 and s["champion"] == 1
    assert s["iterations"] == 1 and transport.call_count == 4
    db = Store(h.root)
    calls = db.get(1)["llm_calls"]
    db.db.close()
    assert [c["status"] for c in calls] == ["HTTP_ERROR", "OK", "NETWORK_ERROR", "OK"]
    assert calls[1]["estimated_usd"] == pytest.approx(0.00016)
    assert "Total estimated_usd · unknown" in (h.root / "report.md").read_text(encoding="utf-8")
    assert all(DUMMY.encode() not in f.read_bytes() for f in tmp_path.rglob("*") if f.is_file())


def test_no_automatic_retry_after_budget_exhausted(tmp_path, transport):
    h = harness(tmp_path, budget=2)
    transport.side_effect = OSError(DUMMY)
    state = h.run("run")
    assert state["status"] == "COMPLETED" and state["champion"] == 0
    assert transport.call_count == state["calls"] == 1
    db = Store(h.root)
    assert db.get(1)["failure_type"] == "INFRASTRUCTURE_FAILURE"
    db.db.close()


def test_three_round_mock_transport(tmp_path, transport):
    h = harness(tmp_path)
    transport.side_effect = [
        part for value in (0.75, 0.50, 0.95) for part in (
            response(dict(PLAN, change=dict(PLAN["change"], value=value),
                          hypothesis=f"Test step {value}")),
            response({"reflection": "Compare validation only."}))]
    s = h.run("run", 3)
    assert s["iterations"] == 3 and s["calls"] == 6 and s["champion"] == 3
    report = (h.root / "report.md").read_text(encoding="utf-8")
    assert "Total input_tokens · 600" in report and "Total output_tokens · 120" in report
    assert "Total estimated_usd · 0.00096" in report
    context = json.loads(json.loads(transport.call_args_list[4].args[0].data)["messages"][1]["content"])
    assert any(e["id"] == "demo-0002" for e in context["experiments"])
