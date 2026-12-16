"""Convert the original pair of scores to the signed margin expected by the probe."""
from pathlib import Path
import torch
from bpr_model import BPRMF, bpr_loss
from settings import DIM


class Margin(torch.nn.Module):
    def __init__(self, config):
        super().__init__()
        self.base = BPRMF(config["n_users"], config["n_items"], DIM)

    def forward(self, users, positives, negatives):
        pos, neg = self.base(users, positives, negatives)
        return pos - neg


def pairs(path: Path) -> list[tuple[int, int]]:
    return [tuple(map(int, line.split())) for line in path.read_text().splitlines() if line]
