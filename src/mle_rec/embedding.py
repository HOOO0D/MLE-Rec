"""Local CPU encoder for one pinned BGE-small-zh-v1.5 BERT checkpoint."""
import hashlib
import json
from pathlib import Path
import unicodedata
from typing import Protocol

from .schemas import require
from .skills import digest


class Encoder(Protocol):
    fingerprint: str
    dimension: int

    def encode(self, texts: list[str]) -> list[list[float]]: ...


REVISION = "7999e1d3359715c523056ef9478215996d62a620"
FILES = {
    "config.json": "3853a7979202c348751b753e36f579c41d8da7d36af617d3d907e1fc9b441f2a",
    "tokenizer.json": "48cea5d44424912a6fd1ea647bf4fe50b55ab8b1e5879c3275f80e339e8fae26",
    "model.safetensors": "354763b9b1357bc9c44f62c6be2276321081ed2567773608c0d0785b61d5a026",
}
DEFAULT = "~/.cache/huggingface/hub/models--BAAI--bge-small-zh-v1.5/snapshots/" + REVISION


class BGE:
    dimension = 512
    fingerprint = digest([REVISION, FILES, "cased-wordpiece-cls-l2-128-cpu-v1", dimension])

    def __init__(self, directory=DEFAULT):
        import torch

        def read(name):
            path = Path(directory).expanduser()/name
            require(path.is_file(), "BGE unavailable: missing " + name)
            raw = bytearray(path.read_bytes())
            require(hashlib.sha256(raw).hexdigest() == FILES[name], "BGE digest mismatch: " + name)
            return raw

        self.config = json.loads(read("config.json"))
        self.vocab = json.loads(read("tokenizer.json"))["model"]["vocab"]
        require(len(self.vocab) == self.config["vocab_size"] and
                self.tokens("测试中文") == [101, 3844, 6407, 704, 3152, 102], "BGE token mismatch")
        # No pickle, plugins or checkpoint-provided code. Only the exact pinned bytes
        # reach this restricted reader for contiguous float32 safetensors.
        raw = read("model.safetensors")
        start = 8 + int.from_bytes(raw[:8], "little")
        self.weights = {}
        for key, entry in json.loads(raw[8:start]).items():
            if key in ("__metadata__", "embeddings.position_ids"):
                continue
            require(entry["dtype"] == "F32", "unexpected tensor type")
            a, b = entry["data_offsets"]
            tensor = torch.frombuffer(raw, dtype=torch.float32, offset=start+a, count=(b-a)//4)
            self.weights[key] = tensor.view(entry["shape"])

    def tokens(self, text):
        # Split Chinese characters and punctuation, then greedy WordPiece.
        vocab = self.vocab
        result = [vocab["[CLS]"]]
        words = []
        for c in text[:1024]:
            if c.isspace() or unicodedata.category(c).startswith("C"):
                words.append(" ")
            elif ("\u3400" <= c <= "\u9fff" or unicodedata.category(c).startswith("P")
                  or c in "+<=>^$|~"):
                words.extend((" ", c, " "))
            else:
                words.append(c)
        for word in "".join(words).split():
            if len(word) > 100:
                result.append(vocab["[UNK]"])
                continue
            pieces = []
            i = 0
            while i < len(word):
                end = min(len(word), i+100)
                while end > i:
                    part = ("##" if i else "") + word[i:end]
                    if part in vocab:
                        break
                    end -= 1
                if end == i:
                    pieces = [vocab["[UNK]"]]
                    break
                pieces.append(vocab[part])
                i = end
            result.extend(pieces)
            if len(result) >= 127:
                break
        return result[:127] + [vocab["[SEP]"]]

    def encode(self, texts):
        import torch
        from torch.nn import functional as F
        weights = self.weights
        cfg = self.config

        def norm(x, key):
            return F.layer_norm(x, (self.dimension,), weights[key+".weight"],
                                weights[key+".bias"], cfg["layer_norm_eps"])

        def linear(x, key):
            return F.linear(x, weights[key+".weight"], weights[key+".bias"])

        output = []
        with torch.inference_mode():
            for offset in range(0, len(texts), 16):
                sequences = [torch.tensor(self.tokens(s)) for s in texts[offset:offset+16]]
                ids = torch.nn.utils.rnn.pad_sequence(sequences, batch_first=True)
                b, n = ids.shape
                mask = ids[:, None, None, :] != 0
                x = norm(weights["embeddings.word_embeddings.weight"][ids]
                         + weights["embeddings.token_type_embeddings.weight"][0]
                         + weights["embeddings.position_embeddings.weight"][:n], "embeddings.LayerNorm")
                for layer in range(cfg["num_hidden_layers"]):
                    key = f"encoder.layer.{layer}."
                    qkv = [linear(x, key+"attention.self."+name).view(b, n, 8, 64).transpose(1, 2)
                           for name in ("query", "key", "value")]
                    attn = F.scaled_dot_product_attention(*qkv, attn_mask=mask)
                    attn = attn.transpose(1, 2).reshape(b, n, self.dimension)
                    x = norm(x + linear(attn, key+"attention.output.dense"),
                             key+"attention.output.LayerNorm")
                    hidden = F.gelu(linear(x, key+"intermediate.dense"))
                    x = norm(x + linear(hidden, key+"output.dense"), key+"output.LayerNorm")
                output.extend(F.normalize(x[:, 0], dim=1).tolist())
        return output
