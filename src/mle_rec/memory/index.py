"""Vector index over permitted document identifiers."""
from __future__ import annotations

from dataclasses import dataclass
import math
import struct

from ..embedding import Encoder
from ..schemas import require
from ..skills import digest


VERSION = "memory-v1"


@dataclass(frozen=True)
class Document:
    channel: str
    id: str
    body: dict
    text: str
    metadata_rank: tuple | None = None

    @property
    def evidence_id(self):
        return "EV:memory:" + digest(self.id)[:20]


def vector(values, dimension):
    require(len(values) == dimension and all(math.isfinite(v) for v in values),
            "invalid vector dimension or values")
    length = math.sqrt(math.fsum(x*x for x in values))
    require(length > 0, "empty vector")
    return struct.pack(f"<{dimension}f", *(v/length for v in values))


def unpack(blob, dim):
    require(isinstance(blob, bytes) and len(blob) == 4*dim, "invalid vector bytes")
    values = struct.unpack(f"<{dim}f", blob)
    require(abs(math.fsum(x*x for x in values)-1) < .00001, "invalid unit vector")
    return values


class CosineIndex:
    """One lazily reconciled partition per campaign. All writes are atomic."""
    def __init__(self, db, owner, encoder: Encoder):
        self.db, self.owner, self.encoder = db, owner, encoder

    def search(self, docs, query, trace, rebuild=False):
        db, encoder = self.db, self.encoder
        dim = encoder.dimension
        model = digest([VERSION, encoder.fingerprint, dim, "projection-v1", "l2-f32"])
        hashes = {d.id: digest([model, d.text]) for d in docs}
        trace.update(encoder=encoder.fingerprint, dimension=dim,
                     index=digest([model, hashes]), encoded=0)
        db.execute("SAVEPOINT retrieval_index")
        try:
            db.execute("""CREATE TABLE IF NOT EXISTS mem.retrieval_v1(
                owner TEXT, id TEXT, hash TEXT, embedding BLOB, checksum TEXT, PRIMARY KEY(owner,id))""")
            vectors = {}
            stale = []
            for key, sha, blob, checksum in db.execute(
                    "SELECT id,hash,embedding,checksum FROM mem.retrieval_v1 WHERE owner=?", (self.owner,)):
                if rebuild or hashes.get(key) != sha:
                    stale.append((self.owner, key))
                    continue
                try:
                    require(digest([sha, blob.hex()]) == checksum, "vector checksum")
                    vectors[key] = unpack(blob, dim)
                except (ValueError, AttributeError):
                    stale.append((self.owner, key))
            db.executemany("DELETE FROM mem.retrieval_v1 WHERE owner=? AND id=?", stale)
            missing = [d for d in docs if d.id not in vectors]
            if missing:
                encoded = encoder.encode([d.text for d in missing])
                for doc, values in zip(missing, encoded, strict=True):
                    blob = vector(values, dim)
                    vectors[doc.id] = unpack(blob, dim)
                    sha = hashes[doc.id]
                    db.execute("INSERT INTO mem.retrieval_v1 VALUES(?,?,?,?,?)",
                               (self.owner, doc.id, sha, blob, digest([sha, blob.hex()])))
                trace["encoded"] = len(missing)
            scores = {}
            if docs:
                q, = encoder.encode([query])
                q = unpack(vector(q, dim), dim)
                scores = {key: math.fsum(x*y for x, y in zip(q, v, strict=True))
                          for key, v in vectors.items()}
        except BaseException:
            db.execute("ROLLBACK TO retrieval_index")
            raise
        finally:
            db.execute("RELEASE retrieval_index")
        return scores
