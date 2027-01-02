"""BPR scoring, loss and regularization hooks for the isolated worker."""


def bind_design(entry, model, method, config, request, sampling, check_gradient):
    """Bind pair scores for every stage. Only training and verification consume the objective."""
    import torch
    import torch.nn.functional as F
    scoring = sampling.scores()
    settings = dict(DIM=model.user_embedding.embedding_dim, INIT_STD=model.init_std)
    score = scoring.validate(sampling.score_spec(method), settings, config)
    if "score" in method:
        scoring.bind(model, score)
    if request.get("parent_spec"):
        model.parent_score = scoring.compile_score(request["parent_spec"])
    if request["stage"] not in ("train", "verify"):
        return
    for p in model.parameters():
        p.register_hook(check_gradient)
    loss = method.get("LOSS", sampling.LOSS)
    reg = method.get("REGULARIZATION", sampling.REG)

    def objective(prediction, batch, cfg):
        residual = loss["margin"] - prediction
        if loss["kind"] == "softplus":
            value = F.softplus(residual).mean()
        else:
            positive = F.relu(residual)
            value = (positive if loss["kind"] == "hinge" else positive.square()).mean()
        if reg["kind"] != "none":
            users, pos, neg = batch["args"]
            rows = (model.user_embedding(users), model.item_embedding(pos), model.item_embedding(neg))
            penalty = sum((t.abs() if reg["kind"] == "l1" else t.square()).sum(-1) for t in rows)
            value = value + reg["weight"] * penalty.mean()
        return value

    entry.compute_loss = objective
    entry.design = dict(loss=loss, reg=reg)
