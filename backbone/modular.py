"""SASRec variant with five small seams. State keys match sasrec.py exactly."""
import math

import torch
from torch import nn

import components as ops
from sasrec import SASRec as Reference, Attention, SASRecBlock, DIM, HEADS, BLOCKS, DROPOUT


class ModularAttention(Attention):
    def forward(self, x, padding):
        b, length, dim = x.shape
        width = dim // self.num_heads

        def heads(layer):
            return layer(x).reshape(b, length, self.num_heads, width).transpose(1, 2)

        logits = heads(self.Q) @ heads(self.K).transpose(-2, -1) / math.sqrt(width)
        scores = ops.attention(logits)
        if scores.shape != logits.shape or scores.dtype != logits.dtype:
            raise ValueError("attention output contract")
        future = torch.ones(length, length, dtype=torch.bool, device=x.device).triu(1)
        mask = future | padding[:, None, None, :]
        blocked = mask.all(dim=-1, keepdim=True)
        scores = scores.masked_fill(mask, -torch.inf).masked_fill(blocked, 0)
        weights = scores.softmax(dim=-1).masked_fill(blocked, 0)
        return (weights @ heads(self.V)).transpose(1, 2).reshape(b, length, dim)


class Activation(nn.Module):
    def forward(self, hidden):
        return ops.ffn(hidden)


class Block(SASRecBlock):
    def __init__(self):
        nn.Module.__init__(self)
        self.attention = ModularAttention()
        self.ln_1 = nn.LayerNorm(DIM, eps=1e-8)
        self.ln_2 = nn.LayerNorm(DIM, eps=1e-8)
        self.ffn = nn.Sequential(nn.Linear(DIM, DIM), Activation(), nn.Linear(DIM, DIM))
        self.dropout = nn.Dropout(DROPOUT)

    def forward(self, x, padding):
        branch = self.attention(ops.normalization(self.ln_1(x)), padding)
        x = ops.residual(x, self.dropout(branch))
        x = ops.residual(x, self.dropout(self.ffn(ops.normalization(self.ln_2(x)))))
        return x.masked_fill(padding.unsqueeze(-1), 0)


class SASRec(Reference):
    def __init__(self, config):
        nn.Module.__init__(self)
        self.max_len = config["max_len"]
        self.item_embedding = nn.Embedding(config["n_items"] + 1, DIM, padding_idx=0)
        self.position_embedding = nn.Embedding(self.max_len, DIM)
        self.dropout = nn.Dropout(DROPOUT)
        self.blocks = nn.ModuleList(Block() for _ in range(BLOCKS))
        self.ln = nn.LayerNorm(DIM, eps=1e-8)

    def encode(self, ids):
        padding = ids.eq(0)
        positions = torch.arange(ids.size(1), device=ids.device)
        x = ops.embedding(self.item_embedding(ids)*math.sqrt(DIM), self.position_embedding(positions))
        x = self.dropout(x.masked_fill(padding.unsqueeze(-1), 0))
        for layer in self.blocks:
            x = layer(x, padding)
        return self.ln(x).masked_fill(padding.unsqueeze(-1), 0)
