"""Single-change menu and typed design validation shared by planning and execution."""
from types import SimpleNamespace

from mle_rec import sampling, scoring
from mle_rec.schemas import require
from ..backbones import bpr_mf, sasrec

NUMERIC = {sasrec.MODEL: sasrec.SETTINGS, bpr_mf.MODEL: bpr_mf.SETTINGS}

# D5: stable global IDs; filtering a parent menu must never renumber other targets.
BPR_SPACE = "bpr-design-v2"


def generated(change):
    return isinstance(change, dict) and change.get("file") == sampling.FILE and change.get("variable") in sampling.DESIGNS


def canonical(change):
    require(generated(change) and set(change) == {"file", "variable", "value"}, "unknown design")
    return dict(change, value=sampling.design(change["variable"], change["value"]))


def design_rules():
    spec = scoring.contract(scoring.DOT)
    return dict(score={k:spec[k] for k in ("inputs", "output", "grammar", "limits", "cost")},
                REGULARIZATION="Object {kind,weight}. l1 or l2 with weight in [0.000001,0.1], or none "
                "with weight 0. Add weight times batch mean of sum of absolute or squared coordinates "
                "of user, positive and negative embeddings per triple.",
                LOSS="Object {kind,margin}. softplus, hinge or squared_hinge on margin minus the "
                "positive-negative score gap, averaged over triples. Margin in [0.01,2], "
                "also 0 for softplus. Regularization is additive.")


def transition(change, method, settings, contrast, config):
    """Recheck even inherited designs against the effective dimension before any job."""
    parent = sampling.normalize(method)
    numeric = dict(settings[scoring.MODEL])
    if generated(change):
        c = canonical(change)
        child = sampling.normalize(dict(parent, **{c["variable"]: c["value"]}))
        require(child != parent, "unchanged design")
    else:
        choice_id(change)
        require(change in bpr_options(parent, settings, contrast), "unavailable BPR change")
        child = dict(parent)
        if change["file"] == sampling.FILE:
            child["exponent"] = change["value"]
        else:
            numeric[change["variable"]] = change["value"]
    scoring.validate(sampling.score_spec(child), numeric, config)
    return child


def permitted(change, view):
    if not generated(change):
        return change in view["legal_changes"]
    contract = view["training_contract"]
    return (contract.get("research_space") == BPR_SPACE and
            canonical(change) not in contract["attempted_designs"])


def targets():
    return {**{(sampling.FILE, key): () for key in sampling.DESIGNS},
            (sampling.FILE, sampling.VARIABLE): sampling.DOMAIN,
            **{(scoring.MODEL, key): tuple(NUMERIC[scoring.MODEL][key]) for key in ("DIM", "INIT_STD")}}


def registry():
    return [dict(file=file, variable=key, value=v)
            for (file, key), values in targets().items() for v in values]


def choice_id(change):
    # Python equality alone aliases True, 1 and 1.0.
    for i, option in enumerate(registry(), 1):
        if change == option and type(change["value"]) is type(option["value"]):
            return i
    raise ValueError("invalid BPR choice")


def bpr_options(method, settings, contrast, config=None):
    parent = sampling.normalize(method)
    require(type(contrast) is bool and set(settings) == {scoring.MODEL}
            and set(settings[scoring.MODEL]) == {"DIM", "INIT_STD"}, "invalid BPR parent")
    for key, value in settings[scoring.MODEL].items():
        choice_id(dict(file=scoring.MODEL, variable=key, value=value))
    choices = [c for c in registry() if
            (contrast and c["value"] != parent["exponent"] if c["file"] == sampling.FILE
             else c["value"] != settings[scoring.MODEL][c["variable"]])]
    if config and "score" in parent:
        nodes = scoring.normalize(sampling.score_spec(parent))[1]
        def feasible(c):
            if c["variable"] == "DIM":
                try:
                    scoring.bound(nodes, config["batch_size"], c["value"], True)
                    scoring.bound(nodes, min(64, config["n_users"]) * config["n_items"], c["value"], False)
                except ValueError:
                    return False
            return True
        choices = [c for c in choices if feasible(c)]
    return choices


def bpr_contract(parent, config, attempted=()):
    info = sampling.contract(parent)
    settings = info.pop("fixed")
    method = sampling.normalize(parent["method"])
    info.update(score=sampling.score_spec(method)["tree"], loss=method.get("LOSS", sampling.LOSS),
                regularization=method.get("REGULARIZATION", sampling.REG), designs=design_rules(),
                attempted_designs=[canonical(c) for c in attempted if generated(c)],
                dimensions={k:config[k] for k in ("n_users", "n_items", "batch_size")})
    info.update(research_space=BPR_SPACE, settings=settings, contrast=parent["sampling_contrast"],
                intervention="Choose one numbered change OR one new design OR abstain. "
                "DIM is embedding dimension, INIT_STD is initialization standard deviation. "
                "NEGATIVE_SAMPLING_EXPONENT weights unseen items by (training frequency + 1) "
                "raised to the exponent. Zero means uniform. Keep all other parent settings unchanged.")
    return info


def preflight_task(view, *, generated_score):
    """Reconstruct only the public bounds. The Harness checks the actual task again."""
    cfg = dict(model="bpr-mf", device="cpu")
    if generated_score:
        score = view["score_contract"]
        # Preflight against the public rank bound (up to 64 users per batch).
        cfg.update(batch_size=score["batch_size"], n_items=score["items"], n_users=64)
    if view.get("training_contract", {}).get("research_space") == BPR_SPACE:
        cfg.update(view["training_contract"]["dimensions"])
    return SimpleNamespace(**view["task_specification"], provider="deepseek", training_config=cfg, mutation_policy={},
                           mutation_mode=scoring.VERSION if generated_score else sampling.VERSION,
                           adapter="torch", context_mode="ENHANCED_CONTEXT", protected_files=["amazon.py"],
                           allowed_modifications={scoring.MODEL: ["DIM", "INIT_STD"]})
