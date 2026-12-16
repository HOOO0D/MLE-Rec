"""Prediction-only worker. Never receives a label, ordering key or metric function."""
from itertools import islice
from pathlib import Path

import torch


def predict(model, request):
    from architecture import ModelContract
    ref = ModelContract.reference(model, request["config"]) if request["reference"] else None
    device = next(model.parameters()).device
    with Path(request["features"]).open() as stream, Path("scores.bin").open("xb") as output:
        while lines := list(islice(stream, 256)):
            batch = torch.tensor([list(map(int, line.split())) for line in lines], device=device)
            args = (batch[:, 0], batch[:, 102:], batch[:, 1:102])
            scores = model.score_candidates(*args)
            if (scores.shape != (len(lines), 101) or scores.dtype != torch.float32 or
                    not torch.isfinite(scores).all()):
                raise ValueError("invalid predictions")
            if ref is not None:
                torch.testing.assert_close(scores, ref.score_candidates(*args), rtol=1e-5, atol=1e-6)
            output.write(scores.cpu().numpy().astype("<f4").tobytes())
