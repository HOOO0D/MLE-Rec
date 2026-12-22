"""Permission-first retrieval. Index entries never contain authoritative text."""
from dataclasses import dataclass
from datetime import datetime
import json
import math
import struct
import time

from .embedding import BGE, DEFAULT, Encoder
from .schemas import dump, require
from .skills import digest, now

VERSION = "memory-v1"
CHANNELS = ("recent", "skills", "experiments", "failures", "semantic", "external")


def policy(config):
    require(isinstance(config, dict) and config.get("version") == VERSION and
            set(config) <= {"version", "mode", "k", "recent", "min_cosine", "rrf",
                            "model_dir", "grants"}, "invalid retrieval config")
    p = dict(k=3, recent=2, rrf=60, min_cosine=.5, grants={}, model_dir=DEFAULT)
    p.update(config)
    require(p.get("mode") in ("off", "legacy", "dense", "hybrid"), "invalid retrieval mode")
    for name, low, high in (("k", 1, 32), ("recent", 0, 5), ("rrf", 1, 1000)):
        require(type(p[name]) is int and low <= p[name] <= high, "invalid retrieval limit")
    require(type(p["min_cosine"]) in (int, float) and 0 <= p["min_cosine"] <= 1
            and isinstance(p["model_dir"], str) and p["model_dir"]
            and isinstance(p["grants"], dict) and all(isinstance(k, str) and isinstance(v, str)
            and len(v) == 64 for k, v in p["grants"].items()), "invalid retrieval settings")
    return p


def enabled(state):
    return state.get("campaign", {}).get("retrieval") is not None


def mode(state):
    comparison = (state.get("study") or {}).get("comparison")
    if comparison and not comparison["memory"]:
        return "off"
    return state["campaign"]["retrieval"]["mode"]


def delivery(row, view, proposal=None, reflection=None, *, tool=False):
    """Audit only what survived both context budgets and the arm projection."""
    trace = row["retrievals"][-1]
    ids = [item["experiment_id"] for item in view["recent_experiments"]]
    mapping = {}
    for item in view["active_skills"]:
        key = f"skill:{item['skill_id']}:{item['version']}"
        ids.append(key)
        if item.get("evidence_id"):
            mapping[item["evidence_id"]] = key
    for items in view["retrieved_memory"].values():
        for item in items:
            ids.append(item["id"])
            mapping[item["evidence_id"]] = item["id"]
    trace["provided"] = list(dict.fromkeys(ids))
    trace["view_sha256"] = digest(view)
    named = (proposal or {}).get("novelty_check", {}).get("related_experiment_ids", [])
    evidence = (proposal or {}).get("hypothesis", {}).get("evidence_ids", [])
    evidence = evidence + (reflection or {}).get("OBSERVED_FACT", [])
    trace["cited"] = sorted((set(named) | {mapping.get(e) for e in evidence}) & set(ids))
    if tool:
        trace["tool"] = True
    elif row["phase"] == "PROPOSAL":
        row["memory_retrieval"]["provided"] = trace["provided"]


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


def before(stamp, cutoff):
    return datetime.fromisoformat(stamp) <= datetime.fromisoformat(cutoff)


def documents(memory, task, state, p, exclude, cutoff, query):
    from .memory import scope_of, terms, lexical_score

    db = memory.db
    scope = scope_of(task, state)
    tokens = terms(query) if p["mode"] != "dense" else None
    campaign = task.campaign_id
    limit = state.get("active") or state["iterations"] + 1
    grants = {} if state.get("study") else p["grants"]
    allowed, own, docs = set(), [], []
    rows = db.execute("""SELECT id,campaign,iteration,scope,backbone,dataset,task,created_at,projection,
                         json_extract(facts,'$.phase'),json_extract(facts,'$.sealed'),
                         json_extract(facts,'$.hidden'),json_extract(facts,'$.memory_group')
                         FROM mem.episodes WHERE iteration>0 AND id!=? AND
                         (campaign=? OR id IN (SELECT value FROM json_each(?)))
                         ORDER BY iteration DESC,id""", (exclude, campaign, dump(list(grants))))
    for eid, owner, i, other, backbone, dataset, kind, created, raw, phase, sealed, hidden, group in rows:
        local = owner == campaign
        if (phase != "COMPLETED" or sealed or hidden or not before(created, cutoff)
                or group != (state.get("study") or {}).get("batch")):
            continue
        if local:
            if i >= limit or scope != other:
                continue
        elif (eid not in grants or grants[eid] != other
              or datetime.fromisoformat(created).timestamp() > state["started_at"]):
            continue
        row = json.loads(raw)
        require(row["experiment_id"] == eid and row["iteration"] == i, "inconsistent projection")
        label = ("CROSS_BACKBONE_REFERENCE" if backbone != task.backbone_name else
                 "SAME_SCOPE" if other == scope else "CONTEXT_REFERENCE")
        body = dict(id=eid, backbone=backbone, dataset=dataset, task=kind, applicability=label,
                    hypothesis=row["hypothesis"][:240], modification=row["modification_summary"][:160],
                    interpretation=(row.get("reflection") or "")[:160],
                    decision=row["promotion_status"], validation_delta=row.get("delta"))
        text = "\n".join(body[k] for k in ("hypothesis", "modification", "interpretation"))
        score = None if tokens is None else lexical_score(
            task, tokens, dict(row, backbone=backbone, dataset=dataset, task=kind), other == scope, not local)
        docs.append(Document("experiments", eid, body, text, score))
        if other == scope:
            allowed.add(eid)
        if local:
            own.append({k: row.get(k) for k in ("experiment_id", "iteration", "hypothesis",
                        "modification_summary", "promotion_status", "failure_type")})
    for eid, attempt, kind, data in db.execute(
            "SELECT episode,attempt,kind,data FROM mem.failures WHERE scope=?", (scope,)):
        if eid not in allowed:
            continue
        entry = json.loads(data)
        body = dict(id=f"failure:{eid}:{attempt}", episode=eid, kind=kind,
                    modification=entry["failed_modification"], check=entry["supporting_evidence"]["check"])
        docs.append(Document("failures", body["id"], body,
                             "\n".join([kind, body["check"], dump(body["modification"])[:320]])))
    for key, evidence, statement, updated in db.execute(
            "SELECT id,evidence,statement,updated_at FROM mem.semantic WHERE scope=?", (scope,)):
        refs = [e["id"] for e in json.loads(evidence)]
        if refs and set(refs) <= allowed and before(updated, cutoff):
            body = dict(id="semantic:"+key, statement=statement[:480], evidence=refs[:3])
            docs.append(Document("semantic", body["id"], body, body["statement"]))
    if not state["campaign"].get("actions", {}).get("skills", True):
        return own, sorted(docs, key=lambda d: d.id)
    frozen = {(a["skill_id"], a["version"]): a for a in state.get("skill_snapshot", [])}
    for skill in memory.skills.list(scope, "ACTIVE"):
        key = (skill["skill_id"], skill["version"])
        sources = skill["supporting_experiments"] + skill["counter_evidence"]
        advice = memory.skills.advice(skill)
        if (skill["validation_status"] == "ACTIVE" and frozen.get(key) == advice
                and sources and set(sources) <= allowed and before(skill["updated_at"], cutoff)):
            record_id = f"skill:{key[0]}:{key[1]}"
            text = "\n".join([advice["procedure"], *advice["preconditions"], advice["expected_outcome"]])
            docs.append(Document("skills", record_id, advice, text[:640]))
    return own, sorted(docs, key=lambda d: d.id)


def rank(docs, query, p, scores):
    from .memory import terms
    tokens = terms(query) if p["mode"] != "dense" else None
    lexical = {}
    for doc in docs:
        if tokens is None:
            break
        score = doc.metadata_rank
        if doc.channel != "experiments":
            score = (True, True, True, True, len(tokens & terms(doc.text)), False)
        if score and (p["mode"] == "legacy" or score[4]):
            lexical[doc.id] = score
    ordered = sorted(sorted(lexical), key=lexical.get, reverse=True)
    lex = {key: n for n, key in enumerate(ordered, 1)}
    dense = {key: n for n, key in enumerate(sorted(scores, key=lambda k: (-scores[k], k)), 1)
             if scores[key] >= p["min_cosine"]}
    ranking = []
    for doc in docs:
        key = doc.id
        a = lex.get(key) if p["mode"] != "dense" else None
        b = dense.get(key)
        if a or b:
            score = sum(1/(p["rrf"]+n) for n in (a, b) if n)
            ranking.append(dict(id=key, lexical=a, dense=b, cosine=scores.get(key), score=score))
    return sorted(ranking, key=lambda r: (-r["score"], r["id"]))


def search(memory, task, state, query, exclude, trace, *, rebuild=False, channel=None):
    from .memory import scope_of, size
    started = time.perf_counter()
    config = state["campaign"]["retrieval"]
    require(state["campaign"].get("campaign_id", task.campaign_id) == task.campaign_id,
            "different retrieval campaign")
    trace.clear()
    p = policy(config)
    p["mode"] = mode(state)
    result = {name: [] for name in CHANNELS}
    cutoff = state.get("retrieval_cutoff") if state.get("active") else now()
    cutoff = cutoff or now()
    trace.update(query=query[:512], mode=p["mode"], candidates=[], ranking=[], provided=[], cited=[],
                 filters=dict(scope=scope_of(task, state), campaign=task.campaign_id,
                              group=(state.get("study") or {}).get("batch"),
                              grant_count=len(p["grants"]), recent=p["recent"], k=p["k"],
                              active_only=True, sealed=False, rrf=p["rrf"], min_cosine=p["min_cosine"],
                              before_iteration=state.get("active") or state["iterations"]+1,
                              cutoff=cutoff, exclude=exclude, policy=digest(p)),
                 index=None)

    def append(key, item):
        result[key].append(item)
        if size(result) > task.memory_context_bytes:
            result[key].pop()
            return False
        return True

    study = state.get("study") or {}
    if (state.get("sealed") or (memory.base/"sealed.json").exists() or study.get("sealed") or (study.get("batch") and
            any((root/"sealed.json").is_file() for root in [memory.base, *memory.base.parents]))):
        trace["sealed"] = True
        trace["filters"]["sealed"] = True
        return result
    if (study.get("comparison", {}).get("static") and channel in (None, "skills")
            and state["campaign"].get("actions", {}).get("skills", True)):
        from .ablation import static_skills
        for advice in static_skills():
            if advice in state.get("skill_snapshot", []):
                require(append("skills", advice), "static skills exceed budget")
        if study["comparison"].get("protocol")=="p7-v15":
            for advice in study["skills"]:
                if advice.get("strategy")=="LEARNED_V1" and advice in state["skill_snapshot"]:
                    require(append("skills", advice), "validated skill exceeds budget")
    if p["mode"] == "off":
        return result
    recent, docs = documents(memory, task, state, p, exclude, cutoff, trace["query"])
    if channel:
        recent = []
        docs = [doc for doc in docs if doc.channel == channel]
    for row in recent[:p["recent"]]:
        if not append("recent", row):
            break
    result["recent"].reverse()
    trace["recent"] = [row["experiment_id"] for row in result["recent"]]
    seen = {row["experiment_id"] for row in result["recent"]}
    docs = [doc for doc in docs if doc.id not in seen]
    by_id = {doc.id: doc for doc in docs}
    require(len(docs) == len(by_id), "duplicate retrieval id")
    trace["candidates"] = list(by_id)
    scores = {}
    if p["mode"] in ("dense", "hybrid"):
        if memory.encoder is None or memory.encoder_path != p["model_dir"]:
            memory.encoder = BGE(p["model_dir"])
            memory.encoder_path = p["model_dir"]
        scores = CosineIndex(memory.db, task.campaign_id, memory.encoder).search(
            docs, trace["query"], trace, rebuild)
    ranking = rank(docs, trace["query"], p, scores)
    trace["ranking"] = ranking
    for item in ranking[:p["k"]]:
        doc = by_id[item["id"]]
        append(doc.channel, dict(doc.body, evidence_id=doc.evidence_id))
    trace["elapsed_ms"] = (time.perf_counter()-started)*1000
    return result
