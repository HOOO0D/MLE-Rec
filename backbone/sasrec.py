"""Adapted from rec-learning/SASRec/{attention,model,trainer}.py."""
import math

import torch
from torch import Tensor, nn

DIM = 50
HEADS = 1
BLOCKS = 2
DROPOUT = 0.5


class Attention(nn.Module):
    def __init__(self):
        super().__init__()
        self.num_heads = HEADS
        self.Q = nn.Linear(DIM, DIM, bias=False)
        self.K = nn.Linear(DIM, DIM, bias=False)
        self.V = nn.Linear(DIM, DIM, bias=False)

    def forward(self, x: Tensor, padding: Tensor) -> Tensor:
        b, length, dim = x.shape
        width = dim // self.num_heads

        def heads(layer):
            return layer(x).reshape(b, length, self.num_heads, width).transpose(1, 2)

        scores = heads(self.Q) @ heads(self.K).transpose(-2, -1) / math.sqrt(width)
        future = torch.ones(length, length, dtype=torch.bool, device=x.device).triu(1)
        mask = future | padding[:, None, None, :]
        # Left padding can block every key. Never softmax an all -inf row.
        blocked = mask.all(dim=-1, keepdim=True)
        scores = scores.masked_fill(mask, -torch.inf).masked_fill(blocked, 0)
        weights = scores.softmax(dim=-1).masked_fill(blocked, 0)
        return (weights @ heads(self.V)).transpose(1, 2).reshape(b, length, dim)


class SASRecBlock(nn.Module):
    def __init__(self):
        super().__init__()
        self.attention = Attention()
        self.ln_1 = nn.LayerNorm(DIM, eps=1e-8)
        self.ln_2 = nn.LayerNorm(DIM, eps=1e-8)
        self.ffn = nn.Sequential(nn.Linear(DIM, DIM), nn.ReLU(), nn.Linear(DIM, DIM))
        self.dropout = nn.Dropout(DROPOUT)

    def forward(self, x: Tensor, padding: Tensor) -> Tensor:
        x = x + self.dropout(self.attention(self.ln_1(x), padding))
        x = x + self.dropout(self.ffn(self.ln_2(x)))
        return x.masked_fill(padding.unsqueeze(-1), 0)


class SASRec(nn.Module):
    def __init__(self, config: dict):
        super().__init__()
        if not (2 <= DIM <= 256 and 1 <= HEADS <= 16 and DIM % HEADS == 0
                and 1 <= BLOCKS <= 6 and 0 <= DROPOUT < 1):
            raise ValueError("invalid DIM (2..256), HEADS (1..16, divides DIM), "
                             "BLOCKS (1..6) or DROPOUT [0,1)")
        self.max_len = config["max_len"]
        self.item_embedding = nn.Embedding(config["n_items"] + 1, DIM, padding_idx=0)
        self.position_embedding = nn.Embedding(self.max_len, DIM)
        self.dropout = nn.Dropout(DROPOUT)
        self.blocks = nn.ModuleList(SASRecBlock() for _ in range(BLOCKS))
        self.ln = nn.LayerNorm(DIM, eps=1e-8)

    @property
    def depth(self) -> int:
        return len(self.blocks)

    def encode(self, ids: Tensor) -> Tensor:
        padding = ids.eq(0)
        positions = torch.arange(ids.size(1), device=ids.device)
        x = self.item_embedding(ids) * math.sqrt(DIM) + self.position_embedding(positions)
        x = self.dropout(x.masked_fill(padding.unsqueeze(-1), 0))
        for layer in self.blocks:
            x = layer(x, padding)
        return self.ln(x).masked_fill(padding.unsqueeze(-1), 0)

    def forward(self, ids: Tensor, pos: Tensor, neg: Tensor) -> Tensor:
        hidden = self.encode(ids)[pos.ne(0)]
        positive = (hidden * self.item_embedding(pos[pos.ne(0)])).sum(-1)
        negative = (hidden * self.item_embedding(neg[pos.ne(0)])).sum(-1)
        return torch.stack((positive, negative), dim=1)

    def score_candidates(self, users: Tensor, history: Tensor, items: Tensor) -> Tensor:
        last = self.encode(history)[:, -1:, :]
        return (last * self.item_embedding(items)).sum(dim=-1)
