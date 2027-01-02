"""Offline P9 contracts. Synthetic tasks never need an API key or a held-out split."""
from dataclasses import replace
import json
from pathlib import Path
import random
import shutil

import pytest

torch = pytest.importorskip("torch")

from acceptance.p9_campaign import reply
from mle_rec.experiment.recommendation.backbones.bpr_mf import BPRMF
from mle_rec import scoring as S
from mle_rec.ablation import NUMERIC
from mle_rec.adapters import PyTorchAdapter
from mle_rec.agent import ResearchAgent
from mle_rec.campaign import CampaignSpec
from mle_rec.harness import ExperimentManager, Harness
from mle_rec.schemas import TaskSpec
from mle_rec.storage import Store
from mle_rec.study_runner import history
from mle_rec.workspace import Workspace

ROOT = Path(__file__).resolve().parents[1]


def spec(tree):
    return {"version": S.VERSION, "tree": tree}


@pytest.fixture
def task(tmp_path):
    train, search, confirm = [tmp_path/(key+".tsv") for key in ("train", "search", "confirm")]
    train.write_text("0 1 2 3 4\n1 5 6 7 8\n")
    search.write_text("0\t5\t1 2 3 4\n1\t2\t5 6 7 8\n")
    confirm.write_text("0\t6\t1 2 3 4\n1\t1\t5 6 7 8\n")
    evaluator = tmp_path/"evaluate.py"
    shutil.copyfile(ROOT/"benchmarks/recommendation/evaluation/evaluate.py", evaluator)
    return TaskSpec(campaign_id="p9tiny", task_name="fixture", task_type="basket",
        backbone_name="BPR-MF", dataset_name="synthetic", source_dir=str(ROOT/"benchmarks/recommendation/backbones"),
        train_entrypoint=str(ROOT/"benchmarks/recommendation/training/train.py"), evaluation_entrypoint=str(evaluator),
        dataset_path=str(train), validation_path=str(search), confirmation_path=str(confirm),
        adapter="torch", provider="offline_reply", context_mode="ENHANCED_CONTEXT",
        mutation_mode=S.VERSION, allowed_modifications={S.MODEL: ["DIM", "INIT_STD"]},
        protected_files=["amazon.py"], primary_metric="NDCG@10", metric_direction="maximize",
        secondary_metrics=["Recall@10", "Hit@10"], random_seeds=[42], min_seed_wins=1,
        min_delta=.001, max_iterations=4, max_repairs=1, llm_call_budget=12, experiment_timeout=120,
        gpu_budget=dict(experiment_seconds=600, campaign_seconds=3600), verification_loss="bce_logits",
        protocol=dict(split="validation", ranking="full-unseen-train-catalog", tie_break="item_id",
                      items=15, users=2, validation_users=2, confirmation_users=2, k=10),
        training_config=dict(device="cpu", model="bpr-mf", batch_size=8, n_users=2, n_items=15,
                             epochs=1, lr=.01, train_file=str(train), max_len=1))


def test_composition_and_fixed_parity(task):
    torch.manual_seed(91)
    rng = random.Random(91)
    model = BPRMF(task.training_config)
    users, pos, neg = torch.arange(2), torch.tensor([1, 6]), torch.tensor([5, 2])
    items = torch.stack([pos, neg], -1)
    fixed = model.score_candidates(users, None, items)
    S.bind(model, S.DOT)
    assert torch.equal(model.score_candidates(users, None, items), fixed)
    values = [fixed]
    for op, side in zip(rng.sample(["square", "tanh"], 2), ["i", "u"]):
        tree = ["sum", ["mul", ["scale", rng.uniform(.4, .9), [op, side]],
                        "i" if side == "u" else "u"]]
        S.bind(model, spec(tree))
        model.zero_grad()
        scores = model.score_candidates(users, None, items)
        assert all(not torch.allclose(scores, old) for old in values)
        margin = model(users, pos, neg)
        torch.testing.assert_close(margin, scores[:, 0]-scores[:, 1])
        torch.nn.functional.softplus(-margin).mean().backward()
        assert all(p.grad.isfinite().all() and p.grad.count_nonzero() for p in model.parameters())
        values.append(scores)


@pytest.mark.parametrize("tree", [
    ["sum", ["__import__", "u", "i"]], ["mul", "u", "i"],
    ["mean", ["sum", ["mul", "u", "i"]]], ["sum", "i"],
    ["sum", ["scale", float("nan"), ["mul", "u", "i"]]],
    ["sum", ["scale", 5, ["mul", "u", "i"]]],
    ["sum", ["scale", True, ["mul", "u", "i"]]],
    ["sum", ["tanh", ["tanh", ["tanh", ["tanh", ["tanh", ["mul", "u", "i"]]]]]]],
])
def test_reject_tree(tree):
    with pytest.raises(ValueError):
        S.normalize(spec(tree))


def test_limits_and_tensor_contract():
    tree = ["mul", "u", "i"]
    for _ in range(3):
        tree = ["add", tree, tree]
    with pytest.raises(ValueError, match="limit"):
        S.normalize(spec(["sum", tree]))
    with pytest.raises(ValueError, match="resource"):
        S.bound(21, 64*1670, 256, False)
    score = S.compile_score(S.DOT)
    a = torch.ones(2, 3)
    for b in (a.double(), torch.ones(1, 3), a*float("nan")):
        with pytest.raises(ValueError):
            score(a, b)


def test_parser_menu_and_numeric(task):
    value = 37
    assert value not in NUMERIC[S.MODEL]["DIM"]
    old = dict(DIM=32, INIT_STD=.1)
    view = dict(champion_summary=dict(experiment_id="base", primary_metric=.1),
                backbone_structure={S.MODEL: dict(editable=old)}, legal_changes=[],
                score_contract=S.contract(S.DOT))
    raw = reply(S.VERSION)["plan_enhanced"]
    class Provider:
        def complete(self, op, context):
            return raw
    agent = ResearchAgent(Provider())
    assert agent.propose_structured(task, view)["change"]["variable"] == "score"
    fixed = replace(task, mutation_mode="NUMERIC_ONLY")
    with pytest.raises(ValueError):
        agent.propose_structured(fixed, view)
    raw["change"] = dict(file=S.MODEL, variable="DIM", value=value)
    raw["hypothesis"]["target_component"] = "DIM"
    assert agent.propose_structured(task, view)["change"]["value"] == value
    with pytest.raises(ValueError, match="registered"):
        agent.propose_structured(fixed, view)
    for invalid in (32, 257, 2.5, True, -1):
        raw["change"]["value"] = invalid
        with pytest.raises(ValueError):
            agent.propose_structured(task, view)
    raw["change"] = dict(file="evaluate.py", variable="DIM", value=value)
    with pytest.raises(ValueError, match="forbidden"):
        agent.propose_structured(task, view)
    raw["hypothesis"]["target_component"] = "score"
    raw["change"] = dict(file=S.FILE, variable="score", value=spec(["sum", ["mul", "u", "i"]]))
    with pytest.raises(ValueError, match="unchanged"):
        agent.propose_structured(task, view)
    raw["change"]["value"] = S.DOT
    raw["parent_commit"] = "agent"
    with pytest.raises(ValueError):
        agent.propose_structured(task, view)


def test_numeric_child_preserves_expression_snapshot(task, tmp_path):
    workspace = Workspace(tmp_path, task)
    parent = workspace.snapshot({"experiment_id": "root"}, None, None)
    plan = reply(S.VERSION)["plan_enhanced"]
    for index in (1, 2):
        raw = plan["change"]
        settings = workspace.structure(Path(parent["source"]))[S.MODEL]["editable"]
        change = S.change_for(raw, settings, parent["score_spec"], task.training_config)
        row = dict(experiment_id=str(index), parent_commit=parent["git_commit"],
                   parent_score_sha256=parent["score_sha256"], parent_score_spec=parent["score_spec"],
                   structured_proposal=plan, proposal_sha256=S.sha(plan), change=change)
        child = workspace.snapshot(row, parent, change)
        assert child["changed_files"] == [change["file"]]
        assert child["score_spec"] == reply(S.VERSION)["plan_enhanced"]["change"]["value"]
        if index == 2:
            assert child["manifest"][S.FILE] == parent["manifest"][S.FILE]
        parent = child
        plan = reply("fixed")["plan_enhanced"]
        plan["change"]["value"] = .073


def test_real_workers_resume_and_integrity(task, tmp_path, monkeypatch):
    config = CampaignSpec("Offline CPU", 3600, skill_mode="STATIC", invalid_retries=0)
    candidate = reply(S.VERSION)
    numeric = reply("fixed")
    numeric["plan_enhanced"]["change"]["value"] = .073
    runner = Harness.initialize(tmp_path/"isolated", task, config=config,
                                replies=[candidate, candidate, numeric, candidate])
    assert runner.run("baseline")["champion"] == 0
    original = PyTorchAdapter.train
    receipts = []

    def crash_after_train(adapter, job, row):
        original(adapter, job, row)
        path = Path(job["directory"])/"weights.pt"
        receipts.append((path, path.stat().st_mtime_ns))
        raise KeyboardInterrupt

    with monkeypatch.context() as m:
        m.setattr(PyTorchAdapter, "train", crash_after_train)
        with pytest.raises(KeyboardInterrupt):
            runner.run("run")
    state = runner.run("resume")
    base, row = history(runner.root)
    assert state["calls"] == 2 and row["new_memory_items"]["episode"] == row["experiment_id"]
    assert row["changed_files"] == [S.FILE] and row["verification"]["G2"]["status"] == "PASS"
    proof = row["score_witnesses"]["42"]
    assert proof["train"] == proof["evaluate"]
    path, timestamp = receipts[0]
    assert path.stat().st_mtime_ns == timestamp and str(path) == row["checkpoint"]
    checkpoint = torch.load(path, weights_only=True, map_location="cpu")
    binding = checkpoint["binding"]
    assert binding["score_sha256"] == row["score_sha256"] and binding["commit"] == row["git_commit"]
    for field, value in (("score_sha256", base["score_sha256"]), ("seed", 43),
                         ("manifest", base["manifest"]), ("commit", base["git_commit"])):
        with pytest.raises(ValueError, match="structure"):
            S.unpack(checkpoint, dict(binding, **{field: value}))
    view = json.loads((runner.root/row["experiment_id"]/"research_context_0.json").read_text(encoding="utf-8"))
    assert "legal_changes" not in view and view["score_contract"]["parent"] == base["score_spec"]
    assert len([a for a in row["attempts"] if a["stage"] == "train"]) == 1
    assert runner.run("resume")["seconds"] == state["seconds"]
    champ = state["champion"]
    assert runner.run("run")["champion"] == champ
    duplicate = history(runner.root)[2]
    assert not duplicate["attempts"] and not duplicate["trials"]
    assert "duplicate" in duplicate["reason"] or "unchanged" in duplicate["reason"]
    state = runner.run("run")
    third = history(runner.root)[3]
    assert third["trials"] and third["numeric_settings"][S.MODEL]["INIT_STD"] == .073
    assert third["score_spec"] == (base, row)[champ]["score_spec"]
    assert third["changed_files"] == [S.MODEL]
    champ = state["champion"]
    db = Store(runner.root)
    try:
        manager = ExperimentManager(runner.root, db)
        with pytest.raises(ValueError, match="parent"):
            manager.workspace.check_change(dict(row, parent_score_sha256="x"), base)
        with pytest.raises(ValueError, match="second submission"):
            manager.advance(dict(row, phase="CANDIDATE", parent_iteration=champ))
        with pytest.raises(ValueError, match="second submission"):
            manager.advance(dict(row, phase="CANDIDATE", parent_iteration=champ,
                                 git_commit=None, source=None))
        parent = manager.champion()
        manager.create(False)
    finally:
        db.db.close()
    Path(task.evaluation_entrypoint).write_text("raise RuntimeError()")
    assert runner.run("resume")["champion"] == champ
    failed = history(runner.root)[-1]
    assert failed["parent_commit"] == parent["git_commit"] and failed["parent_score_sha256"] == parent["score_sha256"]
    assert failed["verification"]["G0"]["status"] == "FAIL" and not failed["attempts"]
