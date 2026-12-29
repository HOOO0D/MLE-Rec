"""Frozen P7 training intervention. Loaded in isolation, no application imports."""
from array import array
from bisect import bisect_left, bisect_right
from collections import Counter
import hashlib
import json
import math
from pathlib import Path
import random
import struct

VERSION = "p7-sampler-v1"
FILE = "sampler.json"
VARIABLE = "NEGATIVE_SAMPLING_EXPONENT"
DOMAIN = (-1.0, 0.0, 0.5, 1.0)
LIMITS = dict(user_items=2_000_000, items=8192, draws=2_000_000)
DEFAULT = dict(version=VERSION, exponent=0.0)


def check(condition, message="invalid P7 sampling method"):
    if not condition:
        raise ValueError(message)


def encode(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("ascii")


def sha(data):
    return hashlib.sha256(data).hexdigest()


def source_hash():
    return sha(Path(__file__).read_bytes())


# Optional P22 fields share one immutable method artifact across all jobs.
# Defaults have exactly the original P7 bytes. No string is executed.
DESIGNS = ("score", "REGULARIZATION", "LOSS")
REG = dict(kind="none", weight=0.0)
LOSS = dict(kind="softplus", margin=0.0)


def scores():
    if __package__:
        from . import scoring
        return scoring
    # Standalone worker, load only the pinned sibling.
    import importlib.util
    spec = importlib.util.spec_from_file_location("score_ops", Path(__file__).with_name("scoring.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def default(key):
    return scores().DOT["tree"] if key == "score" else REG if key == "REGULARIZATION" else LOSS


def design(key, raw):
    check(key in DESIGNS, "unknown design")
    if key == "score":
        module = scores()
        return module.normalize(dict(version=module.VERSION, tree=raw))[0]["tree"]
    if key == "REGULARIZATION":
        check(type(raw) is dict and set(raw) == set(REG), "regularization fields")
        kind, w = raw["kind"], raw["weight"]
        check(type(w) in (int, float) and ((kind == "none" and w == 0)
              or (kind in ("l1", "l2") and 1e-6 <= w <= 0.1)), "regularization domain")
        return dict(kind=kind, weight=float(w))
    check(type(raw) is dict and set(raw) == set(LOSS), "loss fields")
    kind, m = raw["kind"], raw["margin"]
    check(type(m) in (int, float) and (m == 0 and kind == "softplus" or
          0.01 <= m <= 2 and kind in ("softplus", "hinge", "squared_hinge")), "loss domain")
    return dict(kind=kind, margin=float(m))


def score_spec(method):
    module = scores()
    return dict(version=module.VERSION, tree=method.get("score", module.DOT["tree"]))


def normalize(spec):
    check(isinstance(spec, dict) and set(DEFAULT) <= set(spec) <= set(DEFAULT).union(DESIGNS) and spec["version"]==VERSION)
    value = spec["exponent"]
    check(type(value) in (int, float) and value in DOMAIN)
    result = dict(version=VERSION, exponent=DOMAIN[DOMAIN.index(value)])
    for key in DESIGNS:
        if key in spec:
            obj = design(key, spec[key])
            if obj != default(key):
                result[key] = obj
    return result


def change_for(change, parent):
    check(isinstance(change, dict) and set(change)=={"file","variable","value"}
          and change["file"]==FILE and change["variable"]==VARIABLE, "forbidden sampler edit")
    spec = normalize(dict(version=VERSION, exponent=change["value"]))
    check(spec["exponent"] != normalize(parent)["exponent"], "unchanged sampler")
    return dict(file=FILE, variable=VARIABLE, value=spec["exponent"])


def contract(parent):
    return dict(version=VERSION, parent=parent["method"], parent_sha256=parent["method_sha256"],
                source_sha256=source_hash(), limits=LIMITS, smoothing=1, score="dot", loss="BPR softplus",
                fixed=parent["numeric_settings"], optimizer="Adam",
                intervention="Change only NEGATIVE_SAMPLING_EXPONENT. Training frequency + 1 raised "
                             "to this exponent over unseen items. Zero uses original uniform sampling. "
                             "Predict a measurable sampling or gradient change and a Search outcome.")


def options(spec):
    return [change_for(dict(file=FILE, variable=VARIABLE, value=x),spec)
            for x in DOMAIN if x != normalize(spec)["exponent"]]


def method_hash(spec):
    return sha(encode([normalize(spec), source_hash()]))


def binding(row, seed):
    return dict(method_sha256=row["method_sha256"], source_sha256=source_hash(),
                manifest=row["manifest"], commit=row["git_commit"], protocol=row["protocol_hash"],
                parent=row["parent_commit"], seed=seed)


def artifact(spec):
    return encode(normalize(spec)) + b"\n"


def verify_method(source, spec, expected):
    check((source/FILE).read_bytes()==artifact(spec) and method_hash(spec)==expected,
          "sampling method integrity")


def limits(users, items, draws):
    check(0 < items <= LIMITS["items"] and users > 0 and users*items <= LIMITS["user_items"]
          and 0 < draws <= LIMITS["draws"], "sampling resource limit")


def distribution(n, seen, counts, exponent):
    """Ascending eligible item IDs and unnormalized cumulative mass."""
    exponent = normalize(dict(version=VERSION, exponent=exponent))["exponent"]
    check(0 < n <= LIMITS["items"] and all(1 <= i <= n for i in seen))
    ids, cdf = array("I"), array("d")
    total = 0.
    for i in range(1,n+1):
        if i not in seen:
            freq = counts.get(i,0)
            check(type(freq) is int and 0 <= freq <= LIMITS["user_items"])
            total += (1+freq)**exponent
            ids.append(i)
            cdf.append(total)
    check(ids and math.isfinite(total), "no eligible negative")
    return ids, cdf


class Sampler:
    """Couple to the original uniform draw so SGD order and uniform subsets stay identical."""
    def __init__(self, rows, n, spec, seed, uniform, epochs):
        self.exponent = normalize(spec)["exponent"]
        self.events = sum(map(len,rows))
        limits(len(rows),n,self.events*epochs)
        self.n, self.uniform = n, uniform
        self.jitter = random.Random(f"{VERSION}/{seed}")
        self.counts = Counter(i for row in rows for i in row)
        self.tables = {}
        self.contrast = False
        for row in rows:
            key = frozenset(row)
            check(len(key)==len(row) and len(key)<n, "invalid training prefix")
            if key not in self.tables:
                ids,cdf = distribution(n,key,self.counts,self.exponent)
                different = any(self.counts[i]!=self.counts[ids[0]] for i in ids)
                self.contrast |= different
                self.tables[key] = (ids,cdf) if different and self.exponent else None
        check(not self.exponent or self.contrast, "equivalent uniform sampling")
        self.samples = hashlib.sha256()
        self.reference = hashlib.sha256()
        self.draws = self.changed = self.frequency_sum = 0

    def __call__(self,n,seen,rng):
        check(n==self.n and self.draws < LIMITS["draws"])
        table = self.tables[frozenset(seen)]
        original = item = self.uniform(n,seen,rng)
        if table:
            ids,cdf = table
            index = bisect_left(ids,original)
            check(index<len(ids) and ids[index]==original)
            u = (index+self.jitter.random())/len(ids)
            item = ids[min(bisect_right(cdf,u*cdf[-1]),len(ids)-1)]
        check(1<=item<=n and item not in seen, "invalid negative")
        self.samples.update(struct.pack("<I",item))
        self.reference.update(struct.pack("<I",original))
        self.changed += int(item!=original)
        self.frequency_sum += self.counts[item]
        self.draws += 1
        return item

    def witness(self, expected):
        check(self.draws==expected and expected>0, "sampler dispatch integrity")
        return dict(draws=self.draws, changed=self.changed, contrast=self.contrast,
                    samples=self.samples.hexdigest(), uniform=self.reference.hexdigest(),
                    mean_train_frequency=self.frequency_sum/self.draws)


def tensors(model):
    return {k:sha(v.detach().cpu().contiguous().numpy().tobytes()) for k,v in model.state_dict().items()}
