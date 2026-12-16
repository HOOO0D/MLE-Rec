"""Dot product from week01-pytorch/simple_recommender, margin from week02-bpr/bpr_model."""
import torch
from torch import Tensor, nn

DIM = 32
INIT_STD = 0.1


class BPRMF(nn.Module):
    def __init__(self, config: dict):
        super().__init__()
        if not 1 <= DIM <= 256 or not 0 < INIT_STD <= 1:
            raise ValueError("expected 1..256 dimensions and 0 < INIT_STD <= 1")
        self.init_std = INIT_STD
        self.user_embedding = nn.Embedding(config["n_users"], DIM)
        self.item_embedding = nn.Embedding(config["n_items"] + 1, DIM, padding_idx=0)
        nn.init.normal_(self.user_embedding.weight, std=INIT_STD)
        nn.init.normal_(self.item_embedding.weight[1:], std=INIT_STD)

    def score(self, users: Tensor, items: Tensor) -> Tensor:
        return (self.user_embedding(users) * self.item_embedding(items)).sum(dim=-1)

    def forward(self, users: Tensor, pos: Tensor, neg: Tensor) -> Tensor:
        return self.score(users, pos) - self.score(users, neg)

    def score_candidates(self, users: Tensor, history: Tensor, items: Tensor) -> Tensor:
        return self.score(users[:, None], items)
