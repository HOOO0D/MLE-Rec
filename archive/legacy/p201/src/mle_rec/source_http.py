"""Read-only, fixed public endpoints. No proxy, cookies, credentials or redirects."""
import hashlib
from http.client import HTTPSConnection
import ipaddress
import json
import queue
import re
import socket
import ssl
import threading
import time
from urllib.parse import urlencode
from xml.etree import ElementTree as ET

from .schemas import require
from .skills import digest, now

PMC = "www.ebi.ac.uk"
REST = "/europepmc/webservices/rest/"
RAW = "raw.githubusercontent.com"
TECH = {
    "python": ("python/cpython/v3.12.3/Doc/library/random.rst", "documentation"),
    "pytorch": ("pytorch/pytorch/v2.2.2/torch/nn/modules/activation.py", "code"),
}
MAX_BYTES = 2 * 1024 * 1024
TIMEOUT = 10
MIME = {"search": {"application/json"}, "body": {"application/xml", "text/xml"},
        "tech": {"text/plain"}}


def resolve(host, timeout):
    # Bound the DNS wait independently. DNS worker never opens a connection.
    result = queue.Queue(1)

    def lookup():
        try:
            result.put(socket.getaddrinfo(host, 443, socket.AF_INET, socket.SOCK_STREAM))
        except OSError:
            result.put([])

    threading.Thread(target=lookup, daemon=True).start()
    try:
        rows = result.get(timeout=timeout)
    except queue.Empty:
        raise TimeoutError("DNS timeout") from None
    addresses = [ipaddress.ip_address(row[4][0]) for row in rows]
    require(addresses and all(a.is_global and not a.is_multicast and not a.is_reserved
                              for a in addresses), "non-public destination")
    return str(addresses[0])


def check_endpoint(host, path, timeout):
    require(0 < timeout <= TIMEOUT and (
        host == RAW and path in {"/"+key for key, _ in TECH.values()}
        or host == PMC and (re.fullmatch(REST+r"PMC[1-9][0-9]{0,11}/fullTextXML", path)
            or re.fullmatch(REST+r"search\?query=%28[a-z]+(?:\+[a-z]+){0,7}%29\+AND\+OPEN_ACCESS%3AY"
                            r"&format=json&resultType=core&pageSize=[1-5]", path))),
        "forbidden endpoint")


def https(host, path, timeout):
    check_endpoint(host, path, timeout)
    end = time.monotonic() + timeout

    def remaining():
        left = end - time.monotonic()
        if left <= 0:
            raise TimeoutError("source deadline")
        return left

    address = resolve(host, remaining())
    context = ssl.create_default_context()
    conn = HTTPSConnection(host, context=context, timeout=remaining())
    # Connect to the checked IP, while verifying TLS and Host against the fixed DNS name.
    with socket.create_connection((address, 443), timeout=remaining()) as raw:
        raw.settimeout(remaining())
        with context.wrap_socket(raw, server_hostname=host) as tls:
            conn.sock = tls
            def expire():
                try:
                    tls.shutdown(socket.SHUT_RDWR)
                except OSError:
                    pass
            timer = threading.Timer(remaining(), expire)
            timer.start()
            try:
                conn.request("GET", path, headers={"Accept-Encoding": "identity",
                             "User-Agent": "MLE-Rec-public-research/1", "Connection": "close"})
                with conn.getresponse() as response:
                    headers = {k.lower(): v for k, v in response.getheaders()}
                    require(int(headers.get("content-length", 0)) <= MAX_BYTES, "response too large")
                    body = response.read(MAX_BYTES+1)
                    remaining()
                    return response.status, headers, body
            finally:
                timer.cancel()
                conn.close()


def checked_get(transport, host, path, kind, timeout, usage):
    check_endpoint(host, path, timeout)
    start = time.monotonic()
    status, headers, data = transport(host, path, timeout)
    usage.update(status_code=status, bytes=len(data))
    require(time.monotonic()-start <= timeout, "source timeout")
    require(status != 429, "rate limited")
    require(status == 200, "redirect or HTTP error")
    require(headers.get("content-encoding", "identity").lower() == "identity"
            and headers.get("transfer-encoding", "identity").lower() in ("chunked", "identity"),
            "compressed response denied")
    require(headers.get("content-type", "").split(";")[0].strip().lower() in MIME[kind],
            "invalid source media type")
    require(0 < len(data) <= MAX_BYTES and int(headers.get("content-length", len(data))) == len(data),
            "invalid source size")
    return data


def clean(text, limit):
    require(isinstance(text, str), "invalid source field")
    return " ".join(text.split())[:limit]


def source_id(source, identifier):
    return "SRC-" + digest([source, identifier])[:24]


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def record(source, identifier, title, version, credit, rights, abstract="", line=None):
    return dict(source=source, identifier=identifier, source_id=source_id(source, identifier),
                title=title, version=version, fetched_at=now(), credit=credit, rights=rights,
                abstract=abstract, line=line)


def papers(raw, limit):
    payload = json.loads(raw.decode("utf-8"))
    rows = payload["resultList"]["result"]
    require(isinstance(rows, list) and len(rows) <= 100, "invalid scholarly response")
    found = {}
    for row in rows:
        pmcid = row.get("pmcid", "")
        if not re.fullmatch(r"PMC[1-9][0-9]{0,11}", pmcid):
            continue
        title = clean(row["title"], 240)
        require(title, "missing article title")
        credit = clean(row.get("authorString", ""), 240)
        license_name = clean(row.get("license", ""), 60).lower()
        allowed = license_name in ("cc by", "cc0", "cc by 4.0", "cc by 3.0") and credit
        abstract = clean(row.get("abstractText") or "", 1000) if allowed else ""
        rights = license_name if allowed else "metadata_only"
        version = digest([row["title"], credit, rights, row.get("abstractText") if allowed else None,
                          row.get("firstPublicationDate")])
        found.setdefault(pmcid, record("europepmc", pmcid, title, version, credit, rights, abstract))
    return list(found.values())[:limit]


def _article(raw, pmcid):
    # JATS only. Never resolve external DTDs, XInclude or entity definitions.
    text = raw.decode("utf-8")
    require("<!ENTITY" not in text.upper() and "\x00" not in text, "unsafe article XML")
    root = ET.fromstring(text)
    for elem in root.iter():
        elem.tag = elem.tag.rsplit("}", 1)[-1]
    require(root.tag == "article", "expected article XML")
    meta = root.find("./front/article-meta")
    require(meta is not None and any((a.text or "").removeprefix("PMC") == pmcid[3:]
            and a.get("pub-id-type") in ("pmc", "pmcid") for a in meta.findall("article-id")),
            "article identity changed")
    links = [a.get("{http://www.w3.org/1999/xlink}href", "")
             for a in meta.findall("./permissions/license")]
    return root, meta, links


def _permitted(url):
    return re.fullmatch(r"https?://creativecommons\.org/(licenses/by/[34]\.0|publicdomain/zero/1\.0)/?", url)


def article(raw, pmcid):
    root, _, links = _article(raw, pmcid)
    if not links or not all(_permitted(url) for url in links):
        return [], "metadata_only"
    # Text paragraphs only. Exclude separately attributed tables/figures/media.
    paragraphs = []
    def visit(node):
        for child in node:
            if child.tag == "sec":
                visit(child)
            elif child.tag == "p" and not any(e.tag in ("fig", "table-wrap", "graphic", "media",
                                                         "permissions") for e in child.iter()):
                paragraphs.append(" ".join("".join(child.itertext()).split()))
    body = root.find("body")
    if body is not None:
        visit(body)
    return paragraphs, links[0]


def paper_excerpt(raw, pmcid, start):
    """P20.1: one complete JATS paragraph. Count all section paragraphs, even ineligible ones."""
    root, meta, links = _article(raw, pmcid)
    require(len(links) == 1 and _permitted(links[0]) and len(root.findall("body")) == 1
            and len(root.findall("./front/article-meta")) == len(meta.findall("permissions")) == 1,
            "unapproved or ambiguous paper permissions or body")
    ids = [a.text for a in meta.findall("article-id") if a.get("pub-id-type") in ("pmc", "pmcid")]
    require(all(i in (pmcid, pmcid[3:]) for i in ids), "ambiguous paper identity")
    versions = meta.findall("article-version")
    require(len(versions) <= 1, "ambiguous article version")

    def text(node):
        return " ".join("".join(node.itertext()).split())

    def paragraphs(node, sections=(), restricted=False):
        require(len(sections) <= 12, "section nesting too deep")
        restricted |= node.find("permissions") is not None
        for child in node:
            if child.tag == "sec":
                title = child.find("title")
                part = dict(id=child.get("id"), title=text(title) if title is not None else None)
                yield from paragraphs(child, (*sections, part), restricted)
            elif child.tag == "p":
                yield child, list(sections), restricted

    for n, (p, sections, restricted) in enumerate(paragraphs(root.find("body")), 1):
        if n != start:
            continue
        require(not restricted and all(x.tag in {"p", "italic", "bold", "sup", "sub", "xref",
                "underline", "sc", "named-content", "styled-content"} for x in p.iter()),
                "not a plain article paragraph")
        excerpt = text(p)
        require(0 < len(excerpt) <= 768, "missing or oversized article paragraph")
        # Never substitute the publication's first page for an unknown excerpt page.
        return excerpt, links[0], dict(sections=sections, paragraph=n, paragraph_id=p.get("id"),
            page=p.get("page"), article_version=text(versions[0]) if versions else None,
            normalization="jats-itertext-collapse-space-v1", start=0, end=len(excerpt))
    raise ValueError("paragraph not found")


def search_path(request):
    return REST + "search?" + urlencode(dict(query=f"({request['query']}) AND OPEN_ACCESS:Y",
                         format="json", resultType="core", pageSize=request["limit"]))


def search(request, get):
    query = request["query"]
    source = request["source"]
    if source == "europepmc":
        path = search_path(request)
        return papers(get(PMC, path, "search"), request["limit"])
    key, kind = TECH[source]
    raw = get(RAW, "/"+key, "tech")
    words = query.lower().split()
    for n, line in enumerate(raw.decode("utf-8").splitlines(), 1):
        if all(w in line.lower() for w in words):
            return [record(source, key, key.rsplit("/", 1)[1], sha(raw),
                           key.split("/")[1], "operator_excerpt", line=n)]
    return []


def fetch(doc, request, get):
    kind = request["kind"]
    if kind == "body":
        if doc["rights"] == "metadata_only":
            return [], "", "metadata_only"
        raw = get(PMC, REST+doc["identifier"]+"/fullTextXML", "body")
        parts, rights = article(raw, doc["identifier"])
    else:
        key, expected = TECH[doc["source"]]
        require(kind == expected, "wrong technical source type")
        raw = get(RAW, "/"+key, "tech")
        require(sha(raw) == doc["version"], "technical source changed")
        parts, rights = raw.decode("utf-8").splitlines(), doc["rights"]
    return parts, sha(raw), rights
