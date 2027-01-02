"""Fixed training-only comparisons. No optimizer steps or writes to parameter gradients."""
from collections import defaultdict
from contextlib import contextmanager
import hashlib
import math
import random

import numpy as np
import torch
from torch.nn import functional as F

from mle_rec.experiment.recommendation.evaluation.sampled import ranks
from mle_rec.experiment.recommendation.datasets.amazon import negatives

METHODS = ("I0", "I1", "I2", "I3", "I4", "bpr-mf")
PROBE_SEED = 6801
# Dense around zero to resolve small initial logits. Outer bins include both tails.
EDGES = .03*np.sinh(np.linspace(-8, 8, 161))


@torch.no_grad()
def initialize(model, method, seed):
    """Rescale the original normal draw, keeping all other weights and RNG states."""
    w = model.item_embedding.weight
    if method not in METHODS or (method=="bpr-mf") != hasattr(model, "user_embedding"):
        raise ValueError("wrong initialization for this model")
    if method in ("I1", "I2", "I3"):
        w[1:].mul_({"I1":.1, "I2":.02, "I3":1/math.sqrt(w.size(1))}[method])
    if method == "I4":
        generator = torch.Generator(device=w.device).manual_seed(seed)
        torch.nn.init.xavier_uniform_(w[1:], generator=generator)
    if w[0].count_nonzero().item():
        raise ValueError("nonzero padding")


def tensors_hash(tensors):
    h = hashlib.sha256()
    for t in tensors:
        h.update(t.detach().cpu().contiguous().numpy().tobytes())
    return h.hexdigest()


@contextmanager
def observing(model):
    modes = [(m,m.training) for m in model.modules()]
    device = model.item_embedding.weight.device
    with torch.random.fork_rng(devices=[device.index] if device.type=="cuda" else []):
        model.eval()
        try:
            yield
        finally:
            for m, mode in modes:
                m.training = mode


def group(name):
    if name.startswith("blocks."):
        part = name.split(".")[2]
        return "block_norm" if part.startswith("ln") else part
    return name.split(".")[0]


def grouped_norm(names, tensors):
    squares = defaultdict(list)
    for name, t in zip(names, tensors, strict=True):
        squares[group(name)].append(t.detach().square().sum())
    return {k:torch.stack(v).sum().sqrt() for k,v in squares.items()}


def distribution(prefix, values):
    x = values.detach().cpu().numpy().astype(np.float64)
    if not np.isfinite(x).all():
        raise ValueError("nonfinite "+prefix)
    result = {prefix+"_mean":float(x.mean()), prefix+"_std":float(x.std())}
    for p, value in zip((1,5,25,50,75,95,99), np.percentile(x,[1,5,25,50,75,95,99])):
        result[f"{prefix}_p{p}"] = float(value)
    return result


def scale(prefix, values):
    x = values.detach().float()
    return {prefix+"_mean":x.mean().item(), prefix+"_std":x.std(correction=0).item(),
            prefix+"_rms":x.square().mean().sqrt().item()}


def histogram(x):
    return np.histogram(x.detach().cpu().numpy(), bins=[-np.inf,*EDGES,np.inf])[0].tolist()


class TrainProbe:
    """One in-sample last transition per user. All negatives exclude their entire prefix."""
    def __init__(self, rows, n, max_len):
        rng = random.Random(PROBE_SEED)
        users = list(range(len(rows)))
        rng.shuffle(users)
        candidates, ids = [], []
        for u in users:
            row = rows[u]
            candidates.append([row[-1], *negatives(n, set(row), rng)])
            tail = row[:-1][-max_len:]
            ids.append([0]*(max_len-len(tail))+tail)
        self.users, self.ids, self.items = map(torch.tensor, (users,ids,candidates))
        self.sha256 = tensors_hash((self.users,self.ids,self.items))

    def evaluate(self, model):
        sequential = hasattr(model, "position_embedding")
        device = model.item_embedding.weight.device
        output, hidden = [], []
        names, params = zip(*model.named_parameters())
        for start in range(0,len(self.users),128):
            users, ids, items = [x[start:start+128].to(device) for x in (self.users,self.ids,self.items)]
            with torch.set_grad_enabled(start==0):
                if sequential:
                    h = model.encode(ids)[:,-1]
                else:
                    h = model.user_embedding(users)
                scores = (h[:,None,:]*model.item_embedding(items)).sum(-1)
                hidden.append(h.detach().cpu())
                output.append(scores.detach().cpu())
                if start==0:
                    a, b = scores[:,0], scores[:,1]
                    objective = ((F.softplus(-a)+F.softplus(b)).mean()/2 if sequential
                                 else F.softplus(b-a).mean())
                    grads = torch.autograd.grad(objective, params)
                    grad_norm = {k:v.item() for k,v in grouped_norm(names,grads).items()}
                    del grads
        scores = torch.cat(output)
        rank = ranks(scores,self.items)
        pos, neg = scores[:,0], scores[:,1]
        margin = pos-neg
        logits = scores[:,:2].flatten()
        prob = logits.sigmoid()
        hit = rank<=10
        data = dict(probe_n=len(rank), probe_accuracy=(margin>0).float().mean().item(),
                    probe_pairwise_all=(pos[:,None]>scores[:,1:]).float().mean().item(),
                    probe_ndcg=(hit/torch.log2(rank.double()+1)).mean().item(),
                    probe_hit=hit.float().mean().item(), probe_rank=rank.float().mean().item(),
                    bce_positive=F.softplus(-pos).mean().item(), bce_negative=F.softplus(neg).mean().item(),
                    pair_loss=F.softplus(-margin).mean().item(),
                    sigmoid_low=(prob<.01).float().mean().item(), sigmoid_high=(prob>.99).float().mean().item(),
                    **distribution("positive",pos), **distribution("negative",neg),
                    **distribution("abs_logit",logits.abs()), **distribution("margin",margin),
                    **scale("hidden",torch.cat(hidden)))
        data["probe_bce"] = (data["bce_positive"]+data["bce_negative"])/2
        with torch.no_grad():
            w = model.item_embedding.weight[1:]
            data.update(scale("item",w), **distribution("item_norm",w.norm(dim=1)))
            if sequential:
                p = model.position_embedding.weight
                ids = self.ids.to(device)
                valid = ids.ne(0)
                x = model.item_embedding(ids[valid])
                positions = p[valid.nonzero()[:,1]]
                scaled = x*math.sqrt(w.size(1))
                data.update(scale("position",p), **distribution("position_norm",p.norm(dim=1)),
                            **scale("input",x), **scale("scaled",scaled),
                            **scale("active_position",positions), **scale("combined",scaled+positions))
                data["scaled_to_position"] = data["scaled_rms"]/data["active_position_rms"]
        return data, grad_norm, dict(positive=histogram(pos),negative=histogram(neg))


class Updates:
    def __init__(self, model):
        self.names, self.params = zip(*model.named_parameters())
        self.initial = [p.detach().clone() for p in self.params]
        self.start_norm = grouped_norm(self.names, self.initial)
        self.previous = self.initial

    @torch.no_grad()
    def record(self, identity, probe_norm, batch_norm):
        initial = grouped_norm(self.names,[p-q for p,q in zip(self.params,self.initial)])
        recent = grouped_norm(self.names,[p-q for p,q in zip(self.params,self.previous)])
        prev_norm = grouped_norm(self.names,self.previous)
        rows = [dict(**identity, module=k, probe_gradient=probe_norm[k],
                     train_gradient=batch_norm.get(k), relative_update=(v/self.start_norm[k]).item(),
                     interval_update=(recent[k]/prev_norm[k]).item()) for k,v in initial.items()]
        i = self.names.index("item_embedding.weight")
        w = self.params[i][1:]
        def coverage(ref):
            return (w!=ref[i][1:]).any(dim=1).float().mean().item()
        result = dict(item_update_coverage=coverage(self.initial), item_interval_coverage=coverage(self.previous))
        self.previous = [p.detach().clone() for p in self.params]
        return result, rows
