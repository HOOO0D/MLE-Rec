import hashlib
import json
import random
import sys
from pathlib import Path

import torch


def build_model(source, config):
    sys.path.insert(0, str(source))
    from bridge import Margin
    return Margin(config)


def verification_batch(config, seed):
    from bridge import pairs
    from negative_sampling import BootstrapTripletSampler, build_positive_sets
    positives = build_positive_sets(pairs(Path(config["train_file"])), config["n_users"])
    sampler = BootstrapTripletSampler(positives, config["n_items"])
    u, i, j = torch.tensor(sampler.sample(8, random.Random(seed))).T
    forbidden = torch.nn.utils.rnn.pad_sequence(
        [torch.tensor(sorted(positives[x])) for x in u.tolist()], batch_first=True, padding_value=-1)
    return dict(args=[u, i, j], input_shapes=[[8]] * 3, output_shape=[8],
                target=torch.ones(8), negatives=j[:, None], forbidden_ids=forbidden)


def compute_loss(prediction, batch, config):
    from bpr_model import bpr_loss
    return bpr_loss(prediction, torch.zeros_like(prediction))


def smoke_test(model, config):
    if not torch.isfinite(model.base.user_embedding.weight).all():
        raise ValueError("nonfinite embedding")


def digest(model):
    h = hashlib.sha256()
    for key, tensor in sorted(model.state_dict().items()):
        h.update(key.encode())
        h.update(tensor.cpu().contiguous().numpy().tobytes())
    return h.hexdigest()


def train(model, train_path, config, seed):
    from bridge import pairs
    from train import train_one_epoch
    from negative_sampling import BootstrapTripletSampler, build_positive_sets
    data = pairs(train_path)
    if train_path != Path(config["train_file"]) or len(data) != config["n_train"]:
        raise ValueError("training file mismatch")
    base = model.base
    before = digest(base)
    sampler = BootstrapTripletSampler(build_positive_sets(data, config["n_users"]), config["n_items"])
    optimizer = torch.optim.SGD(base.parameters(), lr=config["lr"])
    stats = train_one_epoch(base, sampler, optimizer, config["batch_size"], config["steps_per_epoch"],
                            random.Random(seed), config["l2_weight"], "cpu")
    stats.update(initial=before, final=digest(base))
    if stats["initial"] == stats["final"]:
        raise ValueError("no parameter update")
    Path("epoch.json").write_text(json.dumps(stats, allow_nan=False))
