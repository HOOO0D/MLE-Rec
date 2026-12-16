"""Two predefined research questions, one real generation call each. No remote plan or reflection."""
from __future__ import annotations

from pathlib import Path
import argparse
import os
from unittest.mock import patch
from urllib.parse import urlsplit

from evolution import arm, ScriptedResearch
from mle_rec import harness
from mle_rec.agent import OpenAICompatible, ResearchAgent
from mle_rec.llm import settings, load_settings_file
from mle_rec.schemas import TaskSpec, require


class TargetedProvider(OpenAICompatible):
    """Test transport for local study framing, production transport for patch generation."""
    def __init__(self, symbol, question):
        super().__init__()
        self.fixture = ScriptedResearch(symbol, question, 0)
        self.used = False

    def complete(self, operation, context):
        if operation in ("plan_architecture", "reflect_enhanced"):
            self.receipt.update(status="LOCAL_FIXTURE", model="fixture")
            return self.fixture.complete(operation, context)
        require(operation == "generate_patch" and not self.used, "study call cap")
        self.used = True
        return super().complete(operation, context)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("config", type=Path)
    p.add_argument("--root", type=Path, required=True)
    p.add_argument("--live", action="store_true", required=True)
    args = p.parse_args()
    source = TaskSpec.load(args.config)
    require(source.mutation_policy["level"] == "L2", "isolated patches required")
    load_settings_file(Path(".env"))
    settings()
    base = os.environ["MLE_REC_ENDPOINT"].rstrip("/")
    path = urlsplit(base).path
    if path in ("", "/v1", "/api/v1"):
        os.environ["MLE_REC_ENDPOINT"] = base + ("/v1/chat/completions" if not path else "/chat/completions")
    args.root.mkdir(parents=True, exist_ok=False)
    for component, question in (
        ("attention", "Smoothly bound extreme attention logits before masking with a scaled saturating transform."),
        ("ffn", "Replace hard ReLU with a smooth pointwise activation that can pass small negative values.")):
        provider = TargetedProvider(component, question)
        with patch.object(harness, "ResearchAgent", lambda _: ResearchAgent(provider)):
            arm(args.root, source, "targeted-"+component, component, live=True)
