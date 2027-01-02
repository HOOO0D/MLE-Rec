"""P19 custody API: one pinned, sealed bootstrap advice → one fresh OFFLINE campaign.

No database import, no Study assignment and no qualification for Validated/Evolve.
Call only from a trusted, serialized operator session with independently retained pins.
"""
from dataclasses import asdict, replace
from hashlib import sha256
from pathlib import Path

from . import paired_cycle, sampling, study, study_runner as runner
from .skills import contract as skill_contract
from .experiment import assignment, design, sealing
from .campaign import CampaignSpec
from .harness import Harness
from .memory import scope_of, size
from .schemas import TaskSpec, dump, require
from .skills import digest


VERSION = "p19-offline-advice-v1"
ADVICE_FIELDS = {"skill_id", "version", "category", "procedure", "preconditions", "expected_outcome",
                 "confidence", "strategy", "trust", "content_hash", "limitation", "verification"}


def _external(path):
    path = Path(path)
    require(path.absolute() == path.resolve() and not any(
        (parent / marker).exists() for parent in path.parents
        for marker in ("batch.json", "sealed.json", "knowledge.sqlite3", "harness.sqlite3")),
        "use an independent directory outside any campaign or study")
    return path.resolve()


def _custody(source, seal_pin):
    require((source / "sealed.json").is_file(), "unsealed source")
    receipt = runner.read(source / "sealed.json")
    require(digest(receipt) == seal_pin and receipt["version"] == design.VERSION and
            set(receipt["winners"]) == {paired_cycle.CELL["id"]} and
            "skill_cycle" in receipt["winners"][paired_cycle.CELL["id"]], "wrong source seal")
    # One candidate per bootstrap batch. Keep the operator tombstone OUTSIDE the seal.
    return receipt, source.parent / f".p19-{seal_pin}.revoked"


def revoke(source: Path, *, seal_pin: str) -> Path:
    """Withdraw this source for all future exports/imports without rewriting any freeze."""
    _, marker = _custody(source.resolve(), seal_pin)
    marker = _external(marker)
    if not marker.exists():
        with marker.open("x", encoding="ascii") as stream:
            stream.write(seal_pin)
    return marker


def _project(source, task, seal_pin, skill):
    source = source.resolve()
    receipt, marker = _custody(source, seal_pin)
    require(not marker.exists() and not marker.is_symlink(), "revoked source")
    # Reject a substituted roster before the loader follows any task input paths.
    batch = runner.read(source / "batch.json")
    cell = paired_cycle.CELL
    require(digest(batch) == receipt["batch"] and
            batch.get("skill_cycle") == paired_cycle.VERSION and batch["live"] is False and
            batch["cells"] == [cell], "unauthorized source batch")
    # closure calls paired_cycle.verify and verify_followup: reconstruct induction,
    # allocation, both arms, exposure/claims, lifecycle, publication and round four.
    spec, raw, receipt = sealing.sealed(source, seal_pin)
    original, allocation, _, _ = assignment.resolve(spec, raw, cell)
    base = runner.directory(source, cell)
    state = runner.checkpoint(base / cell["id"])
    outcome = runner.read(base / "study_result.json")["outcome"]
    winner = receipt["winners"][cell["id"]]
    require(digest(state) == winner["state"] and digest(outcome) == winner["skill_cycle"] and
            state["study"] == allocation and state["status"] == "COMPLETED" and state["iterations"] == 4 and
            outcome.get("decision") == "VALIDATED" and outcome["phase"] == "PUBLISHED" and
            state["used_studies"] == [outcome["study_id"]] and len(state["skill_snapshot"]) == 1,
            "no qualified published offline advice")
    advice = state["skill_snapshot"][0]
    sid, version = advice["skill_id"], advice["version"]
    require(set(advice) == ADVICE_FIELDS and advice["category"] == "LEARNED" and type(version) is int and
            skill == f"{sid}@{version}" and advice["strategy"] == skill_contract.MODE and
            advice["trust"] == "UNTRUSTED_ADVICE" and advice["confidence"] == .75 and
            all(outcome[k] == advice[k] for k in ("skill_id", "version", "content_hash")) and
            outcome["batch"] == digest(spec) and outcome["provider"] == original.provider == "offline_reply" and
            outcome["seeds"] == paired_cycle.SEEDS and outcome["held_out_seeds"] is True and
            set(outcome["seeds"]).isdisjoint(original.random_seeds), "unauthorized skill or validation seeds")
    a, b = outcome["arms"]["A"], outcome["arms"]["B"]
    require(outcome["allocation"] == {"A": [], "B": [dict(advice, confidence=.25)]} and
            a["skills_per_iteration"] == [[]] * 3 and b["skills_per_iteration"] == [[[sid, version]]] * 3 and
            a["complete"] and b["complete"] and study.passes(a, b), "invalid paired treatment")
    # The ordinary P17 proposal path has no P13 diagnostic tools. Only narrow the
    # run budget and turn off collection; neither changes the model or edit space.
    require(task.campaign_id.startswith("p19-") and task.dataset_name == "synthetic" and
            task.mutation_mode == sampling.VERSION and task.training_config["device"] == "cpu" and
            task == replace(original, campaign_id=task.campaign_id, collect_diagnostics=False,
                            max_iterations=1, llm_call_budget=2, max_repairs=0) and
            outcome["protocol"] == digest(task.protocol) and outcome["scope"] == scope_of(task, state),
            "wrong offline campaign, scope or task")
    require(size(dict(skills=[advice], recent=[], experiments=[], failures=[], semantic=[], external=[]))
            <= task.memory_context_bytes, "advice exceeds memory budget")
    return dict(version=VERSION, source_seal=seal_pin, cell=cell["id"], report_sha256=digest(outcome),
                scope=outcome["scope"], original=digest(state["original"]), protocol=outcome["protocol"],
                training_method=task.mutation_mode, held_out=outcome["seeds"], audience=digest(asdict(task)),
                custody=digest(str(source.parent)), advice=advice)


def export(source: Path, path: Path, task: TaskSpec, *, seal_pin: str, skill: str) -> str:
    """Export exactly the authorized id@version; return the SHA-256 to retain separately."""
    path = _external(path)
    envelope = _project(source, task, seal_pin, skill)
    with path.open("xb") as stream:
        stream.write(dump(envelope).encode())
    return digest(envelope)


def verify(source: Path, path: Path, task: TaskSpec, *, seal_pin: str, skill: str, pin: str) -> dict:
    """Match the external byte pin AND reconstruct the entire allowlisted projection."""
    path = _external(path)
    require(path.is_file() and path.stat().st_size <= 16384, "invalid snapshot file")
    data = path.read_bytes()
    require(sha256(data).hexdigest() == pin, "snapshot pin mismatch")
    envelope = _project(source, task, seal_pin, skill)
    require(data == dump(envelope).encode(), "snapshot differs from source or audience")
    return envelope


def initialize(base: Path, source: Path, path: Path, task: TaskSpec, *,
               seal_pin: str, skill: str, pin: str) -> Harness:
    """Freeze one read-only suggestion during ordinary Campaign initialization, never after it."""
    base = _external(base)
    require(not base.exists(), "fresh campaign root required")
    envelope = verify(source, path, task, seal_pin=seal_pin, skill=skill, pin=pin)

    class FrozenAdvice(CampaignSpec):
        def resolve(self, task, state, snapshot):
            # campaign.initialize uses this very list for both the policy and state.
            # Do not manufacture a local ACTIVE row or grant access to source episodes.
            require(not snapshot and not state["study"] and scope_of(task, state) == envelope["scope"] and
                    digest(state["original"]) == envelope["original"] and digest(asdict(task)) == envelope["audience"],
                    "nonempty or incompatible recipient")
            snapshot.append(envelope["advice"])
            spec = super().resolve(task, state, snapshot)
            spec["skill_policy"].update(version=VERSION, pin=pin, source_seal=seal_pin,
                                        report_sha256=envelope["report_sha256"])
            return spec

    config = FrozenAdvice("Inspect offline sampler advice; no new intervention is preregistered.",
                          900, stage="OFFLINE", skill_mode="STATIC", api_retries=0, invalid_retries=0)
    replies = [dict(plan_enhanced=dict(status="INSUFFICIENT_EVIDENCE",
                    reason="Advice is not independent evidence for a new sampler setting."), reflect_enhanced={})]
    base.mkdir(parents=True, exist_ok=False)
    return Harness.initialize(base, task, config=config, replies=replies)
