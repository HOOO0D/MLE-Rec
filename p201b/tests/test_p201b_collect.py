"""No sockets. Verify the real batch transaction boundary with an injected TLS peer."""
import json
import pytest
from acceptance import p201b_collect as c


def test_limits_and_hosts():
    assert len({v[0] for v in c.RULES.values()}) == 7
    assert sum(v[0] for v in c.LIMIT.values()) == 50
    assert sum(v[1] for v in c.LIMIT.values()) == 44
    assert all(c.endpoint('ebi_'+str(i))[1]=='www.ebi.ac.uk' for i in range(10))
    for bad in ('https://arxiv.org/', 'PMC000','abc_1','ebi_1&private','PMC1/secret'):
        with pytest.raises(ValueError):
            c.endpoint(bad)
    for rows in ([dict(group='rules',charged=1)]*14,[dict(group='body',charged=18*c.MIB)]):
        with pytest.raises(ValueError):
            c.quota(rows,'rules','arxiv.org')


@pytest.mark.parametrize('code',[301,401,403,429,500])
def test_no_redirect_or_auth(code):
    receipt = {}
    with pytest.raises(ValueError):
        c.decode(('HTTP/1.1 %s No\r\nLocation: https://invalid.invalid\r\n\r\ncontent'%code).encode(), receipt)
    assert receipt=={'http_status':code}


def test_one_shot_closed_and_metered(tmp_path,monkeypatch):
    hits=[]
    def fake(stream, host, path):
        hits.append(host)
        stream.rec.update(tls_in=2048,tls_out=512,sent=True)
        return c.decode(b'HTTP/1.1 200 OK\r\nContent-Type: text/plain\r\nContent-Length: 5\r\n\r\nrules',stream.rec)
    monkeypatch.setattr(c.Stream,'fetch',fake)
    root=tmp_path/'lit'
    with pytest.raises(ValueError):
        c.run(root,['ebi'],authorization='')
    c.run(root,['ebi','ebi'],authorization=c.APPROVAL)
    assert hits==[c.http.PMC] and c.load(root/'01.done.json')['charged']==2560
    with pytest.raises(ValueError,match='review'):
        c.run(root,['ebi_1'],authorization=c.APPROVAL)
    c.save(root/'02.reserve.json',{})
    with pytest.raises(ValueError,match='incomplete ledger'):
        c.run(root,['epmc'],authorization=c.APPROVAL)
    assert len(hits)==1


def test_timeout_unknown_blocks_batch(tmp_path,monkeypatch):
    def fake(stream,host,path):
        stream.rec.update(sent=True,tls_out=60)
        raise TimeoutError
    monkeypatch.setattr(c.Stream,'fetch',fake)
    root=tmp_path/'lit'
    with pytest.raises(ValueError,match='unresolved'):
        c.run(root,['ebi','epmc'],authorization=c.APPROVAL)
    rec=c.load(root/'01.done.json')
    assert rec['charged']==rec['max_tls_bytes'] and rec['status']=='UNKNOWN'
    with pytest.raises(ValueError,match='incomplete'):
        c.run(root,['arxiv'],authorization=c.APPROVAL)


def test_deadline(tmp_path):
    c.save(tmp_path/'batch.json',dict(plan=c.VERSION,approval=c.APPROVAL,start=c.time.time()-901,
                                    tick=c.time.monotonic()-901))
    with pytest.raises(ValueError,match='time quota'):
        c.run(tmp_path,['ebi'],authorization=c.APPROVAL)
    assert not list(tmp_path.glob('*.reserve.json'))
