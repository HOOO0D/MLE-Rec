"""One frozen Champion, two planning requests, no training, retries or memory writes."""
import argparse
import hashlib
import json
import os
import secrets
import sys
from dataclasses import replace
from pathlib import Path
from urllib.parse import urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from mle_rec.agent import OpenAICompatible, MockProvider, ProviderUnavailable
from mle_rec.context import ResearchContext, available_ids, length, proposal
from mle_rec.harness import ExperimentManager, Harness
from mle_rec.llm import load_settings_file, settings
from mle_rec.novelty import novelty
from mle_rec.schemas import dump, fingerprint, require, write
from mle_rec.storage import Store


RUBRIC = {
    "mechanism": ["unsupported assertion", "plausible link to one observation",
                  "specific measurable mechanism linked to evidence with scope limits"],
    "falsifiability": ["no disconfirming result", "metric and direction",
                       "quantitative paired threshold plus explicit disconfirming diagnostic"],
    "alternatives": ["absent or paraphrase", "distinct plausible explanation",
                     "credible rival with a discriminating observation"],
    "grounding": ["material unsupported fact", "valid source but weak inference",
                  "correct numbers, scope and calibrated interpretation"],
}


def freeze(root):
    harness = Harness(root)
    with harness.lock:
        db = Store(harness.root)
        try:
            manager = ExperimentManager(harness.root, db)
            task, state = manager.task, manager.state
            require(state["status"] == "READY" and task.collect_diagnostics, "need a ready profiled task")
            champ = manager.champion()
            manager.check_inputs(champ)
            structure = manager.adapter.structure(Path(champ["source"]))
            memory = manager.memory.retrieve(task, state, champ["hypothesis"]+" "+task.task_name)
            budget = manager.budget.remaining()
            contexts = {}
            for mode in ("BASIC_CONTEXT", "ENHANCED_CONTEXT"):
                view = ResearchContext(replace(task, context_mode=mode), harness.root)
                contexts[mode] = view.build(champ, memory, structure, budget)
            contract = dict(champion=champ["experiment_id"], commit=champ["git_commit"],
                            protocol_hash=state["protocol_hash"], seed_list=task.random_seeds,
                            editable=task.allowed_modifications, remaining=budget,
                            skills_hash=hashlib.sha256(dump(memory["skills"]).encode()).hexdigest(),
                            calls_per_arm=1, max_output_tokens=2048)
            return task, contract, contexts, db.history()
        finally:
            db.db.close()


def run(root: Path, output: Path, live=False):
    task, frozen, contexts, history = freeze(root)
    if live:
        require(task.provider == "openai_compatible", "wrong provider")
        frozen["provider"] = settings()
    output.mkdir(parents=True, exist_ok=False)
    ledger = dict(mode="live" if live else "fixture", frozen=frozen, rubric=RUBRIC, arms={})
    provider = OpenAICompatible() if live else MockProvider()
    modes = list(contexts)
    secrets.SystemRandom().shuffle(modes)
    blind = {}
    for label, mode in zip(("X", "Y"), modes):
        ctx = contexts[mode]
        path = output / (mode + ".json")
        write(path, dump(ctx))
        arm = ledger["arms"][mode] = dict(label=label, status="RESERVED", context_bytes=length(ctx),
                 context_sha256=fingerprint(path), valid_proposal=0, duplicate=None, valid_reference_rate=None)
        write(output / "ledger.json", dump(ledger))
        try:
            answer = provider.complete("plan_enhanced", ctx)
            write(output / f"proposal-{label}.json", dump(answer))
            blind[label] = answer
            h = answer.get("hypothesis")
            ids = h.get("evidence_ids") if isinstance(h, dict) else None
            if isinstance(ids, list) and ids:
                arm["valid_reference_rate"] = sum(isinstance(i, str) and i in available_ids(ctx)
                                                   for i in ids) / len(ids)
            parsed = proposal(task, ctx, answer)
            arm["status"] = parsed["proposal_status"]
            if arm["status"] == "PROPOSED":
                check = novelty(dict(parsed, parent_commit=frozen["commit"],
                                     protocol_hash=frozen["protocol_hash"]), history)
                arm.update(valid_proposal=1, duplicate=int(check["status"]=="EXACT"), novelty=check)
        except ProviderUnavailable:
            arm["status"] = "PROVIDER_UNAVAILABLE"
        except (RuntimeError, ValueError, TypeError, KeyError, OverflowError):
            arm["status"] = "INVALID_RESPONSE"
        finally:
            if live:
                arm["receipt"] = provider.receipt
            write(output / "ledger.json", dump(ledger))
        if arm["status"] == "PROVIDER_UNAVAILABLE":
            break
    write(output / "review.json", dump(dict(rubric=RUBRIC, proposals=blind)))
    print(dump({name: {k: row[k] for k in ("status", "valid_proposal", "context_bytes",
                "valid_reference_rate", "duplicate")} for name, row in ledger["arms"].items()}))
    return ledger


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("campaign", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--live", action="store_true")
    parser.add_argument("--env-file", type=Path)
    parser.add_argument("--complete-base-url", action="store_true",
                        help="append /v1/chat/completions to a bare host, or /chat/completions to /v1")
    args = parser.parse_args()
    if args.live and args.env_file:
        load_settings_file(args.env_file)
    if args.complete_base_url:
        settings()
        base = os.environ["MLE_REC_ENDPOINT"].rstrip("/")
        path = urlsplit(base).path
        require(path in ("", "/v1", "/api/v1"), "expected a bare HTTPS host or v1 base path")
        os.environ["MLE_REC_ENDPOINT"] = base + ("/chat/completions" if path else "/v1/chat/completions")
    run(args.campaign, args.output, args.live)
