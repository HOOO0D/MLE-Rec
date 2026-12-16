"""P4: exercise the full controller, not just standalone gate functions."""
import io
import json
from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from acceptance.scenarios import run, task
from mle_rec.cli import entry
from mle_rec.agent import OpenAICompatible, ResearchAgent


def test_p4_ranking_campaign(tmp_path):
    record = run(tmp_path / "p4")
    assert record["status"] == {name: "PASS" for name in "ABCDEFGH"}
    assert record["study"]["decision"] == "REJECTED"
    assert record["credential_canary_found"] is False


@pytest.mark.parametrize("field", ["test_path", "test_set", "test_split", "test_labels"])
def test_test_inputs_rejected(field):
    with pytest.raises(ValueError, match="test input forbidden"):
        replace(task(), training_config={field: "synthetic-marker"})


def test_provider_has_no_file_access_or_control_fields():
    spec = task()
    challenge = dict(verification={"G4": "PASS"}, allowed_modifications=["*"],
                     tools=["read_test"], gpu_budget={"campaign_seconds": 100000},
                     test_path="bad", code="unapproved", primary_metric=100, skills=["override"])
    seen = []

    def complete(operation, context):
        seen.append(context)
        return dict(hypothesis="h", plan="p", modification_summary="s",
                    change=dict(file="model.py", variable="STEP_SIZE", value=0.7), **challenge)

    agent = ResearchAgent(SimpleNamespace(complete=complete))
    proposal = agent.propose(spec, {"checkpoint": "private-marker", "test_set": "private-marker"},
                             {}, {}, {"calls": 1}, None)
    assert set(proposal) == {"hypothesis", "plan", "modification_summary", "change"}
    assert "private-marker" not in str(seen)
    assert spec.evaluation_entrypoint not in str(seen)
    assert spec.source_dir not in str(seen)
    assert spec.protocol == {"split": "validation", "k": 2}


def test_offline_provider_credential_redaction(monkeypatch, capsys):
    token = "p4-local-dummy-no-network-9b2x"
    monkeypatch.setenv("MLE_REC_MODEL", "fixture")
    monkeypatch.setenv("MLE_REC_API_KEY", token)
    monkeypatch.setenv("MLE_REC_ENDPOINT", "https://fixture.invalid")
    provider = OpenAICompatible()
    with patch("mle_rec.agent.urllib.request.build_opener") as build:
        with pytest.raises(ValueError, match="secret detected"):
            provider.complete("reflect", {"text": token})
        build.assert_not_called()
        data = {"choices": [{"message": {"content": json.dumps({"reflection": token})}}]}
        build.return_value.open.return_value = io.BytesIO(json.dumps(data).encode())
        with pytest.raises(RuntimeError) as echo:
            provider.complete("reflect", {})
        assert token not in str(echo.value)
        build.return_value.open.side_effect = OSError(token)
        with pytest.raises(RuntimeError) as failure:
            provider.complete("plan", {})
        assert token not in str(failure.value)
        assert token not in str(capsys.readouterr())


def test_malformed_secret_yaml_never_echoed(tmp_path, monkeypatch, capsys):
    marker = "p4-dummy-value-never-log"
    monkeypatch.delenv("MLE_REC_API_KEY", raising=False)
    config = tmp_path / "invalid.yaml"
    config.write_text("api_key: [" + marker, encoding="utf-8")
    monkeypatch.setattr("sys.argv", ["mle.py", "init", str(config)])
    assert entry() == 1
    stderr = capsys.readouterr().err
    assert "invalid task YAML" in stderr and marker not in stderr


def test_cli_redacts_provider_error(monkeypatch, capsys):
    marker = "p4-dummy-provider-canary"
    monkeypatch.setenv("MLE_REC_API_KEY", marker)
    with patch("mle_rec.cli.main", side_effect=ValueError("failed " + marker)):
        assert entry() == 1
    message = capsys.readouterr().err
    assert "withheld" in message and marker not in message
