"""Pre-mutation acceptance on a real Amazon split, CPU only."""
import json
import sys
import tempfile
import os
from pathlib import Path

import torch
import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT/"benchmarks/recommendation/backbones"), str(ROOT/"src/mle_rec"), str(ROOT/"src")]
from mle_rec.experiment.recommendation.evaluation import sampled as evaluate
import modular
import sasrec
from mle_rec.experiment.recommendation.training import train
from architecture import ArchitectureVerifier


def check(path):
    spec = yaml.safe_load(path.read_text(encoding="utf-8"))
    cfg = dict(spec["training_config"], device="cpu", train_file=str(path.with_name("train.tsv")))
    torch.set_num_threads(1)
    result = []
    for seed in spec["random_seeds"]:
        torch.manual_seed(seed)
        ref = sasrec.SASRec(cfg)
        torch.manual_seed(seed)
        model = modular.SASRec(cfg)
        for name, value in ref.state_dict().items():
            torch.testing.assert_close(value, model.state_dict()[name], rtol=0, atol=0)
        batch = train.verification_batch(cfg, seed)
        ArchitectureVerifier.check(model, cfg, batch, True)
        with torch.inference_mode():
            metrics = [evaluate.evaluate(m.eval(), path.with_name("validation.tsv"),
                                         spec["protocol"], seed) for m in (model, ref)]
        if metrics[0] != metrics[1]:
            raise ValueError("validation mismatch")
        result.append(dict(seed=seed, validation=metrics[0], identical_validation=True,
                           parameters=sum(p.numel() for p in model.parameters()),
                           checks=["initial weights", "forward", "scores", "loss", "gradients", "parameter count"]))
    return result


if __name__ == "__main__":
    path = Path(sys.argv[1]).resolve()
    with tempfile.TemporaryDirectory() as temp:
        cwd = Path.cwd()
        try:
            os.chdir(temp)
            print(json.dumps(check(path), indent=2))
        finally:
            os.chdir(cwd)
