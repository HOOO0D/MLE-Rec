"""No YAML authority over transport, retries, test data or validation thresholds."""
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml

from mle_rec.experiment.config import apply, read_config

YAML = Path(__file__).resolve().parents[1] / "configs/experiments/memory_with_skill.yaml"


@pytest.mark.parametrize("section,key,value", [
    ("budget", "auto_retry", 1), ("budget", "global_cny", 1000),
    ("skills", "independent_validation", False), ("skills", "induction_windows", [1]),
    ("safety", "final_evaluation", True), ("safety", "require_live_batch_approval", False),
    ("experiment", "rounds", 6.0), ("provider", "thinking", 0),
    ("provider", "endpoint", "invalid"), ("tools", "literature", True),
    ("benchmark", "device", "cuda"), ("benchmark", "seeds", [42]),
    ("research_space", "version", "unrestricted"),
])
def test_no_escalation(tmp_path, section, key, value):
    c = read_config(YAML)
    c[section][key] = value
    target = tmp_path / "variant.yaml"
    target.write_text(yaml.safe_dump(c), encoding="utf8")
    with pytest.raises(ValueError):
        read_config(target)


@pytest.mark.parametrize("extra", ["version: live-c-config-v1", "alias: &p 1",
                                   "injected: !!python/object:abc {}", "unknown: PRIVATE_FIXTURE"])
def test_strict_loader(tmp_path, extra):
    target = tmp_path / "variant.yaml"
    target.write_bytes(YAML.read_bytes() + (extra + "\n").encode())
    with pytest.raises(ValueError) as exc:
        read_config(target)
    assert "PRIVATE_FIXTURE" not in str(exc.value)


def test_no_cli_treatment_override():
    with pytest.raises(ValueError, match="overrides"):
        apply(SimpleNamespace(protocol=None, unit=None, research_space=None, memory_condition="M2",
                              experiment=YAML))
