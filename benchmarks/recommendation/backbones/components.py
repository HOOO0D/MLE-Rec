"""SASRec tensor transformations. Each function has one fixed input/output contract."""
import torch


def attention(logits):
    return logits


def ffn(hidden):
    return torch.relu(hidden)


def embedding(item, position):
    return item + position


def residual(skip, branch):
    return skip + branch


def normalization(normalized):
    return normalized
