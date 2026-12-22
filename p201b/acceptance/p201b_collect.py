"""B-LIT-01: single operator, direct serial anonymous HTTPS, no model dependencies.

Run only in a verified flat B copy. Neither importing this module nor Study may
access the network. Source reviews are operator decisions, never LLM inputs.
"""
import argparse
from datetime import datetime, timezone
import html
from http.client import HTTPResponse
from io import BytesIO
import json
import os
from pathlib import Path
import re
import socket
import ssl
import time
from urllib.parse import urlencode
from xml.etree import ElementTree as ET

from filelock import FileLock
from mle_rec import paper_evidence as paper, source_http as http, sources
from mle_rec.schemas import require
from mle_rec.skills import digest

VERSION = 'B-LIT-01'
MIB = 1048576
LIMIT = {'rules': (14, 6), 'search': (16, 8), 'identity': (10, 4), 'body': (8, 24), 'review': (2, 2)}
# Public rules only. No open URL parameter, credentials, proxies, cookies or redirects.
RULES = {
    'ebi': ('www.ebi.ac.uk', '/about/terms-of-use/'),
    'ebi_api': ('www.ebi.ac.uk', '/europepmc/webservices/rest/application.wadl'),
    'epmc': ('europepmc.org', '/RestfulWebService'),
    'epmc_lic': ('europepmc.org', '/Copyright'),
    'epmc_dev': ('europepmc.org', '/developers'),
    'arxiv': ('arxiv.org', '/help/api/tou'),
    'arxiv_lic': ('arxiv.org', '/help/license'),
    'export': ('export.arxiv.org', '/robots.txt'),
    'alex': ('api.openalex.org', '/'),
    'crossref': ('api.crossref.org', '/swagger.json'),
    'crossref_api': ('api.crossref.org', '/swagger-ui/index.html'),
    'pmc': ('pmc.ncbi.nlm.nih.gov', '/about/copyright/'),
    'pmc_oa': ('pmc.ncbi.nlm.nih.gov', '/tools/oa-service/'),
    'ebi_robots': ('www.ebi.ac.uk', '/robots.txt'),
}
TOPICS = ('bayesian personalized ranking', 'negative sampling recommendation',
          'popularity negative sampling', 'popularity bias collaborative filtering',
          'long tail recommendation', 'hard negative sampling recommendation',
          'implicit feedback recommendation', 'recommendation training dynamics',
          'llm agent experience learning', 'agent memory skill evolution')
SEEDS = '1205.2618,1809.08162,2410.17276,2306.01348,2006.04275,2509.25140'
APPROVAL = '12bad42f3c1ff7488b773c7bb1b1c7c4415856823af291cc1e6236dfbe55e8f0'


def utc():
    return datetime.now(timezone.utc).isoformat()


def save(path, obj):
    with path.open('x', encoding='utf8') as out:
        json.dump(obj, out, ensure_ascii=False, indent=2, sort_keys=True, allow_nan=False)
        out.flush()
        os.fsync(out.fileno())


def load(path):
    return json.loads(path.read_bytes())


def endpoint(key):
    if key in RULES:
        return ('rules', *RULES[key])
    if key == 'arxiv_ids':
        return 'identity', 'export.arxiv.org', '/api/query?id_list=' + SEEDS + '&max_results=6'
    if re.fullmatch('PMC[1-9][0-9]{0,11}', key):
        return 'body', http.PMC, http.REST + key + '/fullTextXML'
    require(re.fullmatch(r'(ebi|crossref|alex|export)_[0-9]', key), 'unapproved query')
    service, idx = key.split('_')
    terms = TOPICS[int(idx)]
    if service == 'ebi':
        return 'search', http.PMC, http.search_path(dict(query=terms, limit=5))
    if service == 'crossref':
        return 'search', 'api.crossref.org', '/works?' + urlencode({
            'query.title':terms, 'rows':5, 'select':'DOI,title,author,issued,license'})
    if service == 'alex':
        return 'search', 'api.openalex.org', '/works?' + urlencode({
            'search':terms, 'per_page':5, 'select':'id,doi,title,authorships,primary_location'})
    return 'search', 'export.arxiv.org', '/api/query?' + urlencode({
        'search_query':'all:"' + terms + '"', 'max_results':5})


class Stream:
    """MemoryBIO meters ciphertext in both directions incl. TLS handshake & HTTP framing."""
    def __init__(self, host, deadline, cap, rec):
        self.deadline, self.cap, self.rec = deadline, cap, rec
        self.rx, self.tx = ssl.MemoryBIO(), ssl.MemoryBIO()
        ctx = ssl.create_default_context()
        self.tls = ctx.wrap_bio(self.rx, self.tx, server_hostname=host)

    def time_left(self):
        left = self.deadline - time.monotonic()
        if left <= 0:
            raise TimeoutError
        return left

    def left(self):
        n = self.cap - self.rec['tls_in'] - self.rec['tls_out']
        require(n > 0, 'transmission limit')
        self.sock.settimeout(self.time_left())
        return n

    def flush(self):
        while self.tx.pending:
            chunk = self.tx.read(self.left())
            # Charge before send: a partial write cannot be released as free.
            self.rec['tls_out'] += len(chunk)
            self.sock.sendall(chunk)

    def call(self, func, *args):
        while True:
            try:
                result = func(*args)
                self.flush()
                return result
            except ssl.SSLWantReadError:
                self.flush()
                part = self.sock.recv(min(16384, self.left()))
                if not part:
                    self.rx.write_eof()
                    raise EOFError
                self.rec['tls_in'] += len(part)
                self.rx.write(part)

    def fetch(self, host, path):
        addr = http.resolve(host, self.time_left())
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as self.sock:
            self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 16384)
            self.sock.settimeout(self.time_left())
            self.sock.connect((addr, 443))
            self.call(self.tls.do_handshake)
            request = ('GET '+path+' HTTP/1.1\r\nHost: '+host+'\r\nUser-Agent: PublicScholarlyReader/1.0'
                       '\r\nAccept-Encoding: identity\r\nConnection: close\r\n\r\n').encode('ascii')
            self.rec['sent'] = True
            require(self.call(self.tls.write, request) == len(request), 'partial request')
            raw = bytearray()
            while True:
                try:
                    part = self.call(self.tls.read, 16384)
                except EOFError:
                    break
                if not part:
                    break
                raw.extend(part)
            self.time_left()
            return decode(raw, self.rec)


def decode(raw, rec):
    class Cached:
        def makefile(self, *_):
            return BytesIO(raw)
    require(0 < raw.find(b'\r\n\r\n') <= 65536, 'HTTP header size')
    with HTTPResponse(Cached()) as response:
        response.begin()
        rec['http_status'] = response.status
        require(response.status == 200, 'HTTP refused')
        require(response.getheader('Content-Encoding', 'identity').lower() == 'identity'
                and response.getheader('Transfer-Encoding', 'identity').lower() in ('identity','chunked'),
                'invalid encoding')
        body = response.read()
        require(body and len(body) == int(response.getheader('Content-Length', len(body))), 'incomplete')
        rec.update(bytes=len(body), response_sha256=http.sha(body), media=response.headers.get_content_type())
        return body


def metadata(raw, host):
    if host == 'export.arxiv.org':
        require(b'<!ENTITY' not in raw.upper(), 'entity')
        root = ET.fromstring(raw.decode())
        for entry in root.findall('{*}entry'):
            yield dict(id=entry.findtext('{*}id','').split('/')[-1], title=entry.findtext('{*}title'),
                       authors=[a.findtext('{*}name') for a in entry.findall('{*}author')],
                       doi=entry.findtext('{*}doi'), license=entry.findtext('{*}license'))
        return
    data = json.loads(raw.decode())
    if host == http.PMC:
        for x in data['resultList']['result']:
            yield dict(id=x.get('pmcid') or x.get('id'), title=x.get('title'), authors=x.get('authorString'),
                       doi=x.get('doi'), license=x.get('license'), version=x.get('versionNumber'))
    elif host == 'api.crossref.org':
        for x in data['message']['items']:
            yield dict(id=x.get('DOI'), title=x['title'][0], authors=[(a.get('given','')+' '+a.get('family','')).strip()
                for a in x.get('author',[])], doi=x.get('DOI'), license=[l['URL'] for l in x.get('license',[])])
    else:
        for x in data['results']:
            yield dict(id=x['id'], title=x.get('title'), authors=[a['author']['display_name'] for a in x['authorships']],
                       doi=x.get('doi'), license=(x.get('primary_location') or {}).get('license'))


def rules_preview(raw):
    text = raw.decode('utf8', 'replace')
    text = re.sub(r'<(script|style)\b[^>]*>.*?</\1>', ' ', text, flags=re.I|re.S)
    text = html.unescape(re.sub(r'<[^>]+>', ' ', text))
    text = ' '.join(text.split())
    matches = re.finditer(r'license|licence|terms of use|requests? per|per second|automated|rate limit|copyright|reuse|commercial|restful|disallow|api key|text mining|bulk|open access',text,re.I)
    parts, end = [], 0
    for m in matches:
        if m.start() >= end and len(parts) < 12:
            end = m.end()+135
            parts.append(text[max(m.start()-66,0):end])
    return ' | '.join(parts)[:1700] or text[:260]


def eligible(raw, ident, doc):
    # Select a whole methods paragraph, not a rephrasing or a stitched excerpt.
    root, meta, _ = http._article(raw, ident)
    candidate = []
    count = len(root.findall('.//p'))
    for n in range(1, min(400, count)+1):
        try:
            text, rights, loc = http.paper_excerpt(raw, ident, n)
        except ValueError as exc:
            if str(exc) == 'paragraph not found':
                break
            if str(exc) in ('not a plain article paragraph','missing or oversized article paragraph'):
                continue
            raise
        score = sum(w for term,w in [('negative sampl',12),('negative item',9),('negative instance',7),
                  ('popularity',4),('unobserved',3),('sampling',3),('ranking',2),('recommend',2),('implicit',2)]
                  if term in text.lower())
        if score >= 6:
            candidate.append((score, -n, text, rights, loc))
    require(candidate, 'no suitable paragraph')
    _, neg, text, rights, loc = max(candidate)
    req = dict(source_id=doc['source_id'], kind='body', start=-neg, count=1)
    fragment = sources.fragment(doc, req, [text], http.sha(raw), rights, first=-neg)
    paper._check_body(fragment, doc)
    paper._locator(loc, fragment)
    return dict(fragment=fragment, location=loc)


def quota(rows, group, host):
    require(group in LIMIT and len(rows) < 50, 'request quota')
    sub = [r for r in rows if r['group'] == group]
    count, mib = LIMIT[group]
    require(len(sub) < count, 'stage request quota')
    # Reserve 120 KiB per attempt for lower layers (DNS/TCP and kernel buffering)
    # in addition to metered encrypted transport. No automatic retry or redirect.
    # Voluntarily stop earlier than the approved aggregate to allow additional
    # framing/transport headroom. Each socket also has a small receive window.
    cap = min(mib*MIB - sum(r['charged'] for r in sub), 18*MIB-sum(r['charged'] for r in rows),
              384*1024 if group == 'rules' else 512*1024 if group == 'search' else 2*MIB)
    require(cap >= 32768 and sum(r['charged'] for r in rows)+cap+50*120*1024 <= 50*MIB, 'byte quota')
    return cap


def run(root, keys, *, authorization, reviewed=(), delay=4):
    require(authorization == APPROVAL and delay >= 3 and root.resolve() == root.absolute(), 'unauthorized')
    if not root.exists():
        root.mkdir(exist_ok=False)
        save(root/'batch.json', dict(plan=VERSION, approval=authorization, start=time.time(), tick=time.monotonic()))
    with FileLock(root/'.serial',timeout=0):
        batch = load(root/'batch.json')
        require(batch['approval'] == APPROVAL and batch['plan'] == VERSION, 'wrong batch')
        def left():
            elapsed = (time.time()-batch['start'], time.monotonic()-batch['tick'])
            require(min(elapsed) >= 0 and abs(elapsed[0]-elapsed[1]) < 3, 'clock mismatch')
            return 900-max(elapsed)
        rows = [load(p) for p in sorted(root.glob('*.done.json'))]
        require(len(rows) == len(list(root.glob('*.reserve.json'))) and
                all(r['id'] == i+1 and r['status'] != 'UNKNOWN' and
                    load(root/('%02d.reserve.json'%r['id'])) == r['reservation'] for i,r in enumerate(rows)),
                'incomplete ledger; halt')
        for key in keys:
            group, host, path = endpoint(key)
            if any(r['key']==key or (r['host']==host and r['status'] in ('DENIED','NETWORK_FAILED')) for r in rows):
                print(key, 'SKIP previously attempted or stopped host')
                continue
            if group != 'rules':
                verified = {r['key']:r for r in rows if r['group']=='rules' and r['status']=='OK'}
                require(reviewed and set(reviewed)<=verified.keys() and any(verified[k]['host']==host for k in reviewed),
                        'prior host review required')
            if rows:
                wait = max(0, rows[-1]['end']+delay-time.time())
                require(wait < left(), 'time quota')
                time.sleep(wait)
            cap = quota(rows,group,host)
            seconds = min(10 if host==http.PMC else 20, left()-.25)
            require(seconds>0, 'time quota')
            seq = len(rows)+1
            prefix = root/('%02d'%seq)
            res = dict(id=seq, key=key, group=group, host=host, path=path, method='GET', timeout=seconds,
                       reviewed=list(reviewed), max_tls_bytes=cap, started_at=utc())
            doc = None
            if group == 'body':
                doc = next(d for r in rows if r['status']=='OK' for d in r.get('approved_docs',[])
                           if d['identifier']==key)
            save(prefix.with_suffix('.reserve.json'),res)
            rec = dict(res, reservation=res, status='UNKNOWN', sent=False, tls_in=0, tls_out=0, bytes=0, fee=0)
            start = time.monotonic()
            try:
                raw = Stream(host, min(start+seconds, start+left()),cap,rec).fetch(host,path)
                rec.update(fetched_at=utc(), status='OK')
                if group=='rules':
                    require(rec['media'] in ('text/html','application/xhtml+xml','text/plain','application/json',
                        'application/xml','application/vnd.sun.wadl+xml','application/vnd.oai.openapi+json'), 'rule MIME')
                    print(key, 'PUBLIC POLICY (untrusted):', rules_preview(raw),flush=True)
                elif group=='body':
                    require(rec['media'] in http.MIME['body'], 'body MIME')
                    rec['retained'] = eligible(raw,key,doc)
                else:
                    require(rec['media'] in ('application/json','application/atom+xml','application/vnd.crossref-api-message+json'), 'metadata MIME')
                    rec['metadata'] = list(metadata(raw,host))[:6]
                    if host==http.PMC:
                        rec['approved_docs'] = paper._search(raw,rec['fetched_at'],5)
                    print(key,[(x['id'],x['title'],x['license']) for x in rec['metadata']],flush=True)
            except (OSError,EOFError,ValueError,KeyError,TypeError,ET.ParseError) as exc:
                rec['failure'] = type(exc).__name__
                rec['status'] = ('NETWORK_FAILED' if not rec['sent'] else 'UNKNOWN' if 'http_status' not in rec
                                 else 'DENIED' if rec['http_status']!=200 else 'REJECTED')
            finally:
                used = rec['tls_in']+rec['tls_out']
                rec.update(seconds=time.monotonic()-start, end=time.time(), charged=cap if rec['status']=='UNKNOWN' else used)
                save(prefix.with_suffix('.done.json'),rec)
                rows.append(rec)
                print(seq,key,rec['status'],rec.get('http_status'),rec.get('failure'),used,round(left(),1),flush=True)
            require(rec['status']!='UNKNOWN' and left()>=0, 'unresolved request or deadline; halt')
        print('TOTAL',len(rows), 'TLS',sum(r['tls_in']+r['tls_out'] for r in rows), 'remaining wall', round(left(),1))


if __name__=='__main__':
    parser=argparse.ArgumentParser(allow_abbrev=False)
    parser.add_argument('root',type=Path)
    parser.add_argument('keys',nargs='+')
    parser.add_argument('--reviewed',nargs='+',default=[])
    parser.add_argument('--authorization',required=True)
    parser.add_argument('--delay',type=float,default=4)
    args=parser.parse_args()
    run(**vars(args))
