"""P20 policy, authority, failure, interruption and evidence regressions. CPU only."""
from copy import deepcopy
from pathlib import Path
from unittest.mock import patch

import pytest

from acceptance import p20_chain as chain
from acceptance.p17_sampler import fixture
from acceptance.p18_evidence import CELL, SUPPORTED, TEXT, invoke, note
from mle_rec import actions, campaign, method_evidence, p20_decision, sampling, sources, v15
from mle_rec.agent import OfflineReplies
from mle_rec.schemas import dump, fingerprint, write
from mle_rec.skills import digest
from mle_rec.study_runner import checkpoint, history, load, read


def decide(mode, view):
    replies = p20_decision.script(mode)
    provider = OfflineReplies(dict(active=1, replies=replies, study=dict(comparison=dict(decision=mode))))
    return actions.validate(provider.complete(actions.OP, deepcopy(view)), view)


def body(text):
    item = note(text)["payload"]["fragment"]
    measurement = dict(status="AVAILABLE", groups={"tail":{}}, total_updates=1, sampling=dict(draws=1))
    return dict(step=4, method_evidence=method_evidence.VERSION, tools=dict(submit="", abstain=""),
                legal_changes=sampling.options(sampling.DEFAULT), champion_summary=dict(experiment_id="parent", primary_metric=.1),
                untrusted_hits=[dict(source_id=item["source_id"])], read_status="OK", external_evidence=[item],
                last_observation=dict(evidence_id="EV:read"), action_evidence={
                    "EV:read":dict(tool="read", status="OK"), "EV:local":dict(tool="diagnose", status="OK",
                        value=dict(experiment="parent", seeds={"42":measurement}))})


def test_distinct_decisions_and_same_interface():
    manual, fixed, adaptive = map(chain.policy, chain.PAIRED)
    rare = p20_decision.config("manual-v1", "favor-rare")
    view = body(SUPPORTED.replace("^1.", "^0.5."))
    assert decide(manual, view)["parameters"]["change"]["value"] == .5
    assert decide(fixed, view)["name"] == decide(rare, view)["name"] == "abstain"
    assert decide(adaptive, view)["parameters"]["change"]["value"] == .5
    view["action_evidence"]["EV:local"]["value"]["seeds"]["42"]["total_updates"] = 0
    assert decide(adaptive, view)["name"] == "abstain"
    assert decide(manual, view)["name"] == "submit"
    for mode in manual, fixed, adaptive, rare:
        assert decide(mode, body(TEXT["unsupported"]))["name"] == "abstain"
        assert decide(mode, body(TEXT["injection"]))["name"] == "abstain"


def test_replaceable_offline_boundary(monkeypatch):
    def choose(view, request):
        assert set(request) == {"version", "round", "policy", "intent", "step_name"}
        assert "study" not in view and "campaign" not in view and "corpus" not in view
        return dict(name="abstain", purpose="No additional contrast", parameters={}, evidence_ids=["EV:champion"])
    monkeypatch.setitem(p20_decision.POLICIES, "adaptive-v1", choose)
    assert decide(chain.policy("adaptive"), body(SUPPORTED))["purpose"] == "No additional contrast"
    with pytest.raises(ValueError):
        p20_decision.config("arbitrary.module")
    with pytest.raises(ValueError):
        p20_decision.config("fixed-v1", "favor-frequent")
    with pytest.raises(ValueError):
        p20_decision.config("manual-v1")


def test_off_and_frozen_permission_drift(tmp_path):
    fixture(tmp_path)
    public = tmp_path/"public"
    with pytest.raises(ValueError):
        chain.public_inputs(public/"new", public)
    with pytest.raises(ValueError):
        chain.public_inputs(tmp_path/"new", Path("public"))
    root = tmp_path/"off"
    with patch.object(sources.SourceTool, "__init__", side_effect=AssertionError("unexpected source")):
        chain.freeze(root, public, "off")
        spec, task = load(root)
        cell, = spec["cells"]
        _, study, cfg, replies = v15.resolve(spec, task, cell)
        assert cfg.literature is None and not cfg.actions["skills"] and study["skills"] == []
        assert "method_evidence" not in study["comparison"] and "skill_cycle" not in study["comparison"]
        replies[0]["actions"][0]["policy"] = "fixed-v1"
        with pytest.raises(ValueError, match="script integrity"):
            OfflineReplies(dict(active=1, replies=replies, study=study)).complete(actions.OP, {})
    for change in (dict(live=True), dict(skill_cycle="bootstrap-v1"), dict(corpus=note(SUPPORTED)),
                   dict(decision=dict(spec["decision"], version="wrong")), dict(initial_memory=["foreign"])):
        with pytest.raises(ValueError):
            v15.resolve(dict(spec, **change), task, cell)
    with pytest.raises(SystemExit):
        invoke(root, "run", CELL, "--live")
    write(root/"batch.json", dump(dict(spec, decision=chain.policy("manual"))))
    with pytest.raises(ValueError, match="batch changed"):
        invoke(root, "run", CELL)
    assert not (root/"arms").exists()


def test_cli_wrong_scope(tmp_path):
    fixture(tmp_path)
    root = tmp_path/"batch"
    args = ["freeze", tmp_path/"public/task.json", "--protocol", "p7-v15", "--scripted", "--groups", "Active",
            "--seeds", 17, "--rounds", 2, "--commitment", tmp_path/"public/commitment.json", "--diagnostics",
            "p7-observe-v1", "--training-method", sampling.VERSION, "--decision-policy", "adaptive-v1"]
    for extra in (["--skill-cycle", "bootstrap-v1"], ["--groups", "Agent"], ["--seeds", 19], ["--rounds", 1],
                  ["--strict-replay"], ["--manual-intent", "favor-rare"]):
        with pytest.raises(ValueError):
            invoke(root, *args, *extra)
    with pytest.raises(SystemExit):
        invoke(root, *args, "--live")
    assert not root.exists()


def test_failure_and_budget(tmp_path, monkeypatch):
    """A failed provider consumes one call. Expiring the wall prevents a second round."""
    fixture(tmp_path)
    root = tmp_path/"off"
    chain.freeze(root, tmp_path/"public", "off")
    folder = root/"arms"/CELL/CELL
    invoke(root, "run", CELL, "--baseline-only")

    def fail(view, request):
        assert "search" not in view["tools"] and "read" not in view["tools"]
        monkeypatch.setattr(campaign, "wall", lambda _: 0)
        raise ValueError("offline decision failed")

    monkeypatch.setitem(p20_decision.POLICIES, "adaptive-v1", fail)
    with patch.object(sources.SourceTool, "__init__", side_effect=AssertionError("unexpected source")):
        invoke(root, "run", CELL, "--resume")
        invoke(root, "run", CELL, "--resume")
    state = checkpoint(folder)
    parent, failed = history(folder)
    assert state["reason"] == "MAX_WALL_SECONDS" and state["iterations"] == state["calls"] == 1
    assert state["champion"] == parent["iteration"] and failed["llm_calls"][0]["status"] == "INVALID_RESPONSE"
    assert failed["actions"][0]["status"] == "INVALID" and failed["promotion_status"] == "SKIPPED"
    assert not failed.get("submission") and not failed["attempts"] and not failed["trials"]
    assert read(folder/"budget_ledger.json")["totals"]["calls"] == 1


def test_chain(tmp_path):
    fixture(tmp_path)
    public = tmp_path/"public"
    inputs = {f:fingerprint(f) for f in public.iterdir()}
    write(tmp_path/"positive.json", dump(note(SUPPORTED)))
    seal = chain.acquire(tmp_path, public, "adaptive")
    result = chain.check(tmp_path, public, "adaptive", seal)
    assert inputs == {f:fingerprint(f) for f in public.iterdir()}
    assert result["training"] == 1 and result["trace"][1]["cited_experiments"] == ["Active_17-0001"]
    assert [s["point"] for s in result["stops"]] == list(chain.STOPS)
    root = tmp_path/"adaptive"
    with pytest.raises(ValueError, match="seal"):
        invoke(root, "run", CELL, "--resume")
    views = read(root/"views.json")
    views[0]["tools"]["skills"] = "unauthorized"
    write(root/"views.json", dump(views))
    with pytest.raises(ValueError, match="decision view drift"):
        chain.check(tmp_path, public, "adaptive", seal)
    report = tmp_path/"adaptive-report/development.json"
    changed = read(report)
    changed["campaigns"][0]["research_trace"][1]["cited_experiments"] = []
    write(report, dump(changed))
    with pytest.raises(ValueError, match="development report drift"):
        chain.check(tmp_path, public, "adaptive", seal)


def test_verify_pin_and_seal_before_paths(tmp_path):
    (tmp_path/"manual").mkdir()
    receipt = dict(batch=digest({}))
    summary = dict(cases={k:dict(seal=digest(receipt)) for k in chain.CASES})
    write(tmp_path/"evidence.json", dump(summary))
    write(tmp_path/"manual/sealed.json", dump(receipt))
    write(tmp_path/"manual/batch.json", dump(dict(task="changed")))
    with pytest.raises(ValueError, match="evidence drift"):
        chain.verify(tmp_path, "0"*64)
    with pytest.raises(ValueError, match="untrusted seal or batch"):
        chain.verify(tmp_path, digest(summary))
