"""Versioned search and read. No network fallback from frozen evidence."""
import json
import re
from xml.etree.ElementTree import ParseError

from . import source_http as http
from .schemas import dump, require
from .skills import digest, now

VERSION = "sources-v1"
PAPERS = "paper-corpus-v2"
NOTE = "offline_note"
BACKENDS = ("europepmc", *http.TECH)
# Only these composable public terms can cross the transport boundary.
WORDS = frozenset("""matrix factorization recommendation recommender systems model ranking
collaborative filtering implicit feedback Bayesian personalized learning gradient
stability normalization regularization saturation activation embeddings embedding
neural network item user negative sampling loss training optimization score
bounded weights vectors random seed reproducibility dropout similarity cosine
tanh sigmoid softmax relu linear threshold transformer attention deep sparse
prediction regression classification machine vanishing exploding clipping
clinical drug disease discovery biomedical interaction data missing bias
contrastive representation graph pairwise retrieval uncertainty calibration""".lower().split())


def local_action(operation, context):
    """Explicit offline policy for the Mock and local Study agents."""
    if operation == "source_query_enhanced":
        return context.get("offline_query") or {"skip": True}
    hit = context["untrusted_hits"][0]
    return dict(source_id=hit["source_id"], kind=context["offline_kind"],
                start=hit.get("line") or 1, count=1)


def local_citation(view, plan):
    if view.get("external_evidence"):
        item = view["external_evidence"][0]
        h = plan["hypothesis"]
        h["evidence_ids"].append(item["evidence_id"])
        h["external_claim"] = "Offline citation exercise: " + item["text"][:160]


def query(raw, sources):
    require(isinstance(raw, dict) and set(raw) == {"query", "purpose", "source", "limit"},
            "invalid public query")
    value = raw["query"]
    require(isinstance(value, str) and re.fullmatch("[a-z]+( [a-z]+){0,7}", value)
            and set(value.split()) <= WORDS, "forbidden public terms")
    require(raw["source"] in sources and type(raw["limit"]) is int and 1 <= raw["limit"] <= 5
            and isinstance(raw["purpose"], str) and 0 < len(raw["purpose"].strip()) <= 200
            and not re.search(r"[/\\:=\r\n]|[A-Za-z0-9_-]{32}", raw["purpose"]),
            "invalid source, purpose or count")
    return raw


def selection(raw, hits):
    require(isinstance(raw, dict) and set(raw) == {"source_id", "kind", "start", "count"},
            "invalid source selection")
    doc = next((d for d in hits if d["source_id"] == raw["source_id"]), None)
    require(doc is not None, "forbidden source id")
    kind, start, count = raw["kind"], raw["start"], raw["count"]
    require(type(start) is int and 1 <= start <= 100000 and type(count) is int and 1 <= count <= 3,
            "invalid reading range")
    source = doc["source"]
    kinds = (("body",) if source == NOTE else
             ("abstract", "body") if source == "europepmc" else (http.TECH[source][1],))
    require(kind in ("metadata", *kinds) and
            (kind not in ("metadata", "abstract") or start == count == 1), "invalid reading type")
    return doc


def fragment(doc, request, parts, content_version, rights, *, first=1):
    start, count = request["start"], request["count"]
    chosen = parts[start-first:start-first+count]
    text = "\n".join(chosen)
    if not text.strip():
        return dict(status="UNAVAILABLE", source_id=doc["source_id"], kind=request["kind"],
                    rights=rights, replay="no retained text")
    body = dict(source_id=doc["source_id"], identifier=doc["identifier"], source=doc["source"],
                title=doc["title"], credit=doc["credit"], version=doc["version"],
                content_version=content_version, kind=request["kind"], start=start, count=len(chosen),
                rights=rights, text=text[:768], truncated=len(text)>768,
                sha256=http.sha(text[:768].encode()))
    return dict(body, status="AVAILABLE", evidence_id="EV:external:"+digest(body),
                fetched_at=now(), trust="UNTRUSTED_REFERENCE")


def verify_fragment(item, doc):
    require(item["source_id"] == doc["source_id"], "wrong read binding")
    if item["status"] == "UNAVAILABLE":
        require(set(item) == {"status", "source_id", "kind", "rights", "replay"}, "invalid absence")
        return
    body = {k: v for k, v in item.items() if k not in ("status", "evidence_id", "fetched_at", "trust")}
    selection({k: item[k] for k in ("source_id", "kind", "start", "count")}, [doc])
    require(item["status"] == "AVAILABLE" and item["trust"] == "UNTRUSTED_REFERENCE"
            and item["evidence_id"] == "EV:external:"+digest(body)
            and item["sha256"] == http.sha(item["text"].encode()) and 0 < len(item["text"]) <= 768
            and all(item[k] == doc[k] for k in ("version", "title", "credit", "identifier", "source"))
            and (item["kind"] == "metadata" or doc["rights"] != "metadata_only"),
            "fragment integrity violation")
    if item["kind"] in ("metadata", "abstract"):
        key = "title" if item["kind"] == "metadata" else "abstract"
        require(item["text"] == doc[key][:768] and item["content_version"] == doc["version"],
                "metadata integrity violation")


def seal(payload):
    return {"payload": payload, "sha256": digest(payload)}


def open_snapshot(snapshot):
    require(isinstance(snapshot, dict) and set(snapshot) == {"payload", "sha256"}
            and digest(snapshot["payload"]) == snapshot["sha256"], "source snapshot integrity")
    data = snapshot["payload"]
    require(set(data) == {"version", "origin", "documents", "search_sha256", "read_sha256", "fragment"}
            and data["version"] == VERSION and data["origin"] in ("fixture", "live")
            and len(data["documents"]) <= 5 and bool(data["fragment"]) == bool(data["read_sha256"])
            and len(dump(data).encode()) <= 65536, "invalid source snapshot")
    seen = {}
    for d in data["documents"]:
        src, key = d["source"], d["identifier"]
        note = src == NOTE and data["origin"]=="fixture"
        if note:
            require(key=="synthetic-method-note-v1" and d["rights"]=="local_fixture"
                    and d["credit"]=="Self-authored offline fixture" and not d["abstract"]
                    and d["fetched_at"] is None and d["line"] is None, "invalid local note")
        require(set(d) == {"source", "identifier", "source_id", "title", "version", "fetched_at",
                           "credit", "rights", "abstract", "line"}
                and 0 < len(d["title"]) <= 240 and len(d["abstract"]) <= 1000
                and re.fullmatch("[a-f0-9]{64}", d["version"])
                and (note or src in BACKENDS) and d["source_id"] == http.source_id(src, key)
                and d["source_id"] not in seen and (note or (re.fullmatch(r"PMC[1-9][0-9]{0,11}", key)
                    if src == "europepmc" else key == http.TECH[src][0]))
                and not (d["abstract"] and d["rights"] == "metadata_only"), "invalid source record")
        seen[d["source_id"]] = d
    if data.get("fragment"):
        verify_fragment(data["fragment"], seen[data["fragment"]["source_id"]])
    return data


def is_paper(snapshot):
    return (isinstance(snapshot, dict) and isinstance(snapshot.get("payload"), dict)
            and snapshot["payload"].get("version") == PAPERS)


def open_frozen(snapshot):
    if is_paper(snapshot):
        from .paper_evidence import open_corpus
        return open_corpus(snapshot)
    return open_snapshot(snapshot)


def policy(raw, *, study=False):
    require(isinstance(raw, dict) and raw.get("version") == VERSION
            and raw.get("mode") in ("off", "local", "snapshot", "replay", "live")
            and set(raw) <= {"version", "mode", "sources", "snapshot", "max_requests",
                             "tech_excerpt", "offline_query", "offline_kind"}, "invalid source policy")
    mode = raw["mode"]
    require(not study or mode in ("off", "snapshot", "replay"), "study requires frozen sources")
    if mode in ("off", "local"):
        require(len(raw) == 2, "unexpected inactive settings")
        return raw
    paper = is_paper(raw.get("snapshot"))
    options = dict(sources=["europepmc"], max_requests=0 if paper else 2, tech_excerpt=False)
    options.update(raw)
    sources = options["sources"]
    require(isinstance(sources, list) and sources and all(s in BACKENDS or
            (s==NOTE and mode in ("snapshot","replay")) for s in sources)
            and type(options["max_requests"]) is int
            and (options["max_requests"] == 0 if paper else 1 <= options["max_requests"] <= 8)
            and type(options["tech_excerpt"]) is bool, "invalid source limits")
    if "offline_query" in options:
        query(options["offline_query"], sources)
    if mode == "live":
        require("snapshot" not in options, "cannot mix live and frozen")
    else:
        if paper:
            require(study and raw.get("sources") == ["europepmc"] and options["tech_excerpt"] is False
                    and not {"offline_query", "offline_kind"} & raw.keys(), "invalid paper channel")
        data = open_frozen(options.get("snapshot"))
        require(all(d["source"] in sources for d in data["documents"]), "forbidden snapshot source")
        item = data.get("fragment") or {}
        require(options["tech_excerpt"] or item.get("status") != "AVAILABLE"
                or item["kind"] not in ("documentation", "code"), "technical excerpt not authorized")
    return options


def enabled(state):
    return state.get("campaign", {}).get("literature", {}).get("mode") in ("live", "snapshot", "replay")


def metadata(doc):
    return {k: v for k, v in doc.items() if k != "abstract"}


class SourceTool:
    """The read capability is restricted to the immediately preceding result set."""
    def __init__(self, config, get=None):
        self.paper = is_paper(config.get("snapshot"))
        self.config = policy(config, study=self.paper)
        self.mode = config["mode"]
        self.get = get
        self.data = (open_frozen(config["snapshot"]) if self.mode in ("snapshot", "replay") else None)
        self.docs = []
        self.request = None

    def search(self, request):
        require(self.request is None and self.mode in ("live", "snapshot", "replay"), "search unavailable")
        self.request = query(request, self.config["sources"])
        if self.mode == "live":
            require(self.get is not None, "live not authorized")
            self.docs = http.search(request, self.get)
        elif self.mode == "replay":
            require(self.data["search_sha256"] == digest(request), "strict search miss")
            self.docs = self.data["documents"]
            require(all(d["source"] == request["source"] for d in self.docs)
                    and len(self.docs) <= request["limit"], "replay result mismatch")
        else:
            words = set(request["query"].split())
            def score(doc):
                text = doc["title"] + " " + doc["abstract"]
                part = self.data.get("fragment") or {}
                if part.get("source_id") == doc["source_id"]:
                    text += " " + part.get("text", "")
                return len(words & set(re.findall("[a-z]+", text.lower())))
            ranked = [(score(d), d) for d in self.data["documents"] if d["source"] == request["source"]]
            ranked.sort(key=lambda x: (-x[0], x[1]["source_id"]))
            self.docs = [d for n, d in ranked if n][:request["limit"]]
        hits = [dict(metadata(d), rank=i) for i, d in enumerate(self.docs, 1)]
        if self.paper:
            item = self.data["fragment"]
            for hit in hits:
                if hit["source_id"] == item["source_id"]:
                    hit["line"] = item["start"]
        return hits

    def read(self, request):
        doc = selection(request, self.docs)
        kind = request["kind"]
        if self.paper:
            require(kind == "body" and request["count"] == 1, "only a single paper paragraph")
            if self.data["read_sha256"] != digest(request):
                require(self.mode != "replay", "strict read miss")
                return fragment(doc, request, [], "", "range_not_retained")
            item = self.data["fragment"]
            verify_fragment(item, doc)
            return item
        if self.mode == "replay":
            require(self.data.get("read_sha256") == digest(request) and self.data.get("fragment"),
                    "strict read miss")
            item = self.data["fragment"]
            verify_fragment(item, doc)
            require(item["kind"] == kind and (item["status"] == "UNAVAILABLE" or
                    item["start"] == request["start"] and item["count"] <= request["count"]),
                    "wrong replay range")
            return item
        if kind in ("metadata", "abstract"):
            value = doc["title"] if kind == "metadata" else doc["abstract"]
            return fragment(doc, request, [value], doc["version"], doc["rights"])
        if self.mode == "snapshot":
            item = self.data.get("fragment")
            if self.data.get("read_sha256") == digest(request) and item:
                verify_fragment(item, doc)
                return item
            return fragment(doc, request, [], "", "range_not_retained")
        if kind in ("code", "documentation") and not self.config["tech_excerpt"]:
            return fragment(doc, request, [], "", "metadata_only")
        try:
            parts, version, rights = http.fetch(doc, request, self.get)
        except ParseError as exc:
            raise ValueError("malformed article XML") from exc
        return fragment(doc, request, parts, version, rights)


def capture(origin, request, docs, read=None, item=None):
    payload = dict(version=VERSION, origin=origin, documents=docs, search_sha256=digest(request),
                   read_sha256=digest(read) if read else None, fragment=item)
    result = seal(payload)
    open_snapshot(result)
    return result
