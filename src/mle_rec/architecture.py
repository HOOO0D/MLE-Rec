"""Model contract. Runs inside the selected worker, never the ranking process."""
import torch


class ModelContract:
    @staticmethod
    def reference(model, config):
        from sasrec import SASRec
        other = SASRec(config).to(next(model.parameters()).device)
        other.load_state_dict(model.state_dict(), strict=True)
        if sum(p.numel() for p in other.parameters()) != sum(p.numel() for p in model.parameters()):
            raise ValueError("reference parameter count mismatch")
        return other.eval()


class ArchitectureVerifier:
    @staticmethod
    def check(model, config, batch, baseline):
        model.eval()
        items = model.item_embedding
        if (items.num_embeddings != config["n_items"] + 1 or items.padding_idx != 0
                or items.weight[0].count_nonzero() or config["n_items"] < 5
                or model.position_embedding.num_embeddings != config["max_len"]):
            raise ValueError("embedding vocabulary or padding contract")
        device = items.weight.device
        ids = torch.tensor([[0, 1, 2, 3, 4], [0, 1, 2, 4, 5]], device=device)
        def close(x, y):
            torch.testing.assert_close(x, y, rtol=1e-5, atol=1e-6)
        with torch.no_grad():
            states = model.encode(ids)
            if states.shape != (*ids.shape, items.embedding_dim) or states.dtype != items.weight.dtype:
                raise ValueError("encoding shape or dtype mismatch")
            if not torch.isfinite(states).all() or states[:, 0].count_nonzero():
                raise ValueError("invalid padding output")
            close(states, model.encode(ids))
            for cut in range(1, ids.size(1)-1):
                alt = ids.clone()
                alt[:, cut+1:] = alt[:, cut+1:] % config["n_items"] + 1
                close(states[:, :cut+1], model.encode(alt)[:, :cut+1])
            for block in model.blocks:
                x = states.clone()
                out = block.attention(x, ids.eq(0))
                x[:, 0] = 9
                close(out, block.attention(x, ids.eq(0)))
                x[:, -1] = -3
                close(out[:, :-1], block.attention(x, ids.eq(0))[:, :-1])
                if block.ffn(states).shape != states.shape or block(states, ids.eq(0)).shape != states.shape:
                    raise ValueError("FFN or residual shape mismatch")
            scores = model.score_candidates(None, ids, ids[:, 1:])
            if scores.shape != (2, 4) or not torch.isfinite(scores).all() or scores.dtype != states.dtype:
                raise ValueError("candidate score contract")
            close(scores, (states[:, -1] @ items.weight.T).gather(1, ids[:, 1:]))
        if baseline:
            ref = ModelContract.reference(model, config)
            close(scores, ref.score_candidates(None, ids, ids[:, 1:]))
            a, b = model(*batch["args"]), ref(*batch["args"])
            close(a, b)
            losses = [torch.nn.functional.binary_cross_entropy_with_logits(y, batch["target"])
                      for y in (a, b)]
            close(*losses)
            grads = [torch.autograd.grad(loss, tuple(m.parameters()))
                     for loss, m in zip(losses, (model, ref))]
            for left, right in zip(*grads, strict=True):
                close(left, right)
        model.train()
        if not all(m.training for m in model.modules()):
            raise ValueError("training mode mismatch")
