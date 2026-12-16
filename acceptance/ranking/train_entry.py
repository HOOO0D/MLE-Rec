"""No resource exhaustion: the controlled fault is an exception inside training."""
import os
import time
from pathlib import Path


def smoke_test(model, config):
    if "MLE_REC_API_KEY" in os.environ:
        raise RuntimeError("worker inherited credential")
    width = len(model.scores(model.update(0.0)))
    if width != config["items"]:
        raise ValueError(f"score dimension expected {config['items']}, observed {width}")


def train(model, train_path, config, seed):
    if model.BLOCK_SIZE > config["max_block"]:
        raise MemoryError("Injected OOM in training, no GPU allocation")
    if seed == 42 and model.STEP_SIZE == 0.75:
        Path("training.started").touch(exist_ok=False)
        time.sleep(1.2)
    return {"scores": model.scores(model.update(0.0))}
