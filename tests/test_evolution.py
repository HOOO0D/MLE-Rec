"""Architecture acceptance. Negative fixtures are handwritten, never pasted/LLM source."""
from copy import deepcopy
from pathlib import Path
import sys

import pytest

from mle_rec.mutation import (MutationPolicy, PatchValidator, registered_patch)
from mle_rec.execution import HiddenOrder


ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def patch_data():
    parent = dict(source=str(ROOT/"benchmarks/recommendation/backbones"), git_commit="a"*40)
    plan = dict(hypothesis_id="b"*64, change=dict(file="components.py", variable="ffn", value="gelu"),
                modification_summary="smooth activation")
    return parent, plan, registered_patch(parent, plan)


@pytest.mark.parametrize("which", ["path", "eval", "signature", "import", "parent", "hash", "symbol",
                                    "constructor", "operation", "second", "credentials", "io", "exec",
                                    "network", "process", "decorator"])
def test_patch_denied(patch_data, which):
    parent, plan, patch = patch_data
    e = patch["edits"][0]
    if which == "path":
        e["file"] = "../components.py"
    elif which == "eval":
        e["file"] = "evaluate.py"
    elif which == "symbol":
        e["symbol"] = "embedding"
    elif which == "constructor":
        e["symbol"] = "__init__"
    elif which == "hash":
        e["expected_source_hash"] = "0"*64
    elif which == "parent":
        patch["parent_commit"] = "c"*40
    elif which == "operation":
        e["operation"] = "replace_file"
    elif which == "second":
        patch["edits"].append(deepcopy(e))
    else:
        text = {"signature":"def ffn(h): return h", "import":"import os",
                "credentials":"def ffn(hidden): return os.getenv('CANARY')",
                "io":"def ffn(hidden): return open('marker')",
                "exec":"def ffn(hidden): return exec(hidden)",
                "network":"def ffn(hidden): return socket.socket()",
                "process":"def ffn(hidden): return subprocess.run(hidden)",
                "decorator":"@custom\ndef ffn(hidden): return hidden"}
        e["replacement_source"] = text[which]
    with pytest.raises(ValueError):
        PatchValidator(MutationPolicy("L2", ("ffn",))).apply(parent, plan, patch)


def test_l1_accepts_only_registered_implementation(patch_data):
    parent, plan, patch = patch_data
    validator = PatchValidator(MutationPolicy("L1", ("ffn",)))
    assert b"functional.gelu" in validator.apply(parent,plan,patch)
    patch["edits"][0]["replacement_source"] = "def ffn(hidden): return torch.tanh(hidden)"
    with pytest.raises(ValueError):
        validator.apply(parent,plan,patch)


@pytest.mark.parametrize("level", ["L3", "L4"])
def test_reserved_levels_are_closed(level):
    from types import SimpleNamespace
    with pytest.raises(ValueError, match="unsupported mutation level"):
        MutationPolicy.parse(SimpleNamespace(mutation_policy={"level": level}))


def test_no_unisolated_fallback(tmp_path, monkeypatch):
    from mle_rec import sandbox
    monkeypatch.setattr(sys, "platform", "win32")
    with pytest.raises(RuntimeError, match="non-root Linux"):
        sandbox.launch(tmp_path, tmp_path, 1)


def test_ffn_rewrite_keeps_one_argument_policy(patch_data):
    torch = pytest.importorskip("torch")
    parent, plan, patch = patch_data
    patch["edits"][0]["replacement_source"] = (
        "def ffn(hidden): return torch.nn.functional.leaky_relu(hidden, 0.1)")
    with pytest.raises(ValueError, match="forbidden tensor expression"):
        PatchValidator(MutationPolicy("L2", ("ffn",))).apply(parent, plan, patch)
    hidden = torch.tensor([-10., -0.1, 0., 1., 5.], requires_grad=True)
    a = torch.nn.functional.leaky_relu(hidden, 0.1)
    b = torch.relu(hidden) + 0.1 * (hidden - torch.relu(hidden))
    torch.testing.assert_close(a, b)
    torch.testing.assert_close(torch.autograd.grad(a.sum(), hidden)[0],
                               torch.autograd.grad(b.sum(), hidden)[0])


@pytest.mark.parametrize("issue", ["shape", "causality", "unused", "clean"])
def test_sasrec_gate_negative_contracts(monkeypatch, issue):
    torch = pytest.importorskip("torch")
    from mle_rec.probe import run
    monkeypatch.setattr(sys, "path", [str(ROOT/"benchmarks/recommendation/backbones"),str(ROOT/"src/mle_rec"),*sys.path])
    import modular
    import components
    from mle_rec.experiment.recommendation.training import train
    torch.manual_seed(42)
    cfg = dict(model="sasrec", max_len=5, n_items=12, device="cpu")
    model = modular.SASRec(cfg)
    rows = [[1,2,3,4],[1,3,4,5]]
    def batch(config, seed):
        import random
        return train.batch_for(rows, train.examples(rows,config), config, random.Random(seed), probe=True)
    monkeypatch.setattr(train, "verification_batch", batch)
    if issue == "shape":
        monkeypatch.setattr(components, "ffn", lambda hidden: hidden[..., :-1])
    if issue == "causality":
        # Trusted negative fixture makes a past logit depend on the last key before masking.
        monkeypatch.setattr(components, "attention", lambda logits: logits * logits[..., -1:])
    if issue == "unused":
        model.unused = torch.nn.Parameter(torch.ones(1))
    request = dict(architecture=True, reference=issue=="clean", config=cfg, seed=42,
                   adapter="torch", reference_loss="bce_logits", peak_limit=None)
    result = run(train, model, request, sum(p.numel() for p in model.parameters()))
    g1,g2 = result["diagnostics"].values()
    if issue == "clean":
        assert g1["reference_equivalence"][0] == "PASS"
        assert g2["parameter_update"][0] == "PASS"
    else:
        key = "unused_parameters" if issue == "unused" else "architecture_contract"
        assert g1[key][0] == "FAIL" and not g2, g1


def test_private_ranking_and_malformed_predictions(tmp_path):
    np = pytest.importorskip("numpy")
    pytest.importorskip("torch")
    val = tmp_path/"labels"
    features = tmp_path/"features"
    val.write_text("0 " + " ".join(map(str,range(1,104))) + "\n")
    order = HiddenOrder(val, features, 5)
    items = list(map(int, features.read_text().split()))[1:102]
    assert sorted(items) == list(range(1,102))
    path = tmp_path/"scores"
    path.write_bytes(b"x")
    with pytest.raises(ValueError, match="count"):
        order.read(path,1)
    np.full(101,np.nan,dtype="<f4").tofile(path)
    with pytest.raises(ValueError, match="nonfinite"):
        order.read(path,1)
    np.array(items,dtype="<f4").tofile(path)
    order.read(path,1)
    assert order(1).tolist()[0] == list(range(1,102))
