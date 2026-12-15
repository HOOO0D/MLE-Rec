"""Deterministic mock optimizer for harness tests."""
import time


def smoke_test(model, config):
    assert isinstance(model.update(0.0), float)


def train(model, train_path, config, seed):
    from constants import INITIAL_WEIGHT
    time.sleep(config.get("sleep", 0))
    weight = INITIAL_WEIGHT
    for _ in range(config["steps"]):
        weight = model.update(weight)
    return {"weight": weight}
