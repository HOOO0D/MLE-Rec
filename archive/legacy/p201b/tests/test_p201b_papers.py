"""B local rights: status/fixture tests only. No mock article is issued as a real record."""
from copy import deepcopy
import pytest

from mle_rec import paper_evidence as paper, sources
from mle_rec.skills import digest


def test_no_model_permission_from_local_license(monkeypatch):
    corpus, pin = paper.fixture()
    data = corpus['payload']
    rights = paper._local_rights(data['documents'],data['fragment'],data['location'],[digest(1),digest(2)])
    assert rights['export']==[] and rights['recipient']==paper.LOCAL
    with pytest.raises(ValueError):
        paper.approve(corpus,pin,True,offline_only=True)
    with pytest.raises(ValueError):
        paper.approve(corpus,pin,False,offline_only=True)
    # Pure routing unit: replace parser with an isolated policy stub, not a signed fixture.
    monkeypatch.setattr(paper,'open_corpus',lambda _:dict(origin='live',permissions=rights))
    assert paper.approve(corpus,pin,True,offline_only=True)==paper.SOURCE
    with pytest.raises(ValueError):
        paper.approve(corpus,pin,True)
    with pytest.raises(ValueError):
        paper.approve(corpus,'0'*64,True,offline_only=True)


def test_no_relabel_and_no_fallback():
    snapshot,_=paper.fixture()
    data=deepcopy(snapshot['payload'])
    data['permissions']=paper._local_rights(data['documents'],data['fragment'],data['location'],[digest(1),digest(2)])
    with pytest.raises(ValueError,match='local-only'):
        paper.open_corpus(sources.seal(data))
    with pytest.raises(ValueError,match='independent'):
        paper.freeze_local(data, 'f'*64)
    with pytest.raises(ValueError,match='receipt pins'):
        paper._local_rights([],{}, {}, [digest(1),digest(1)])


def test_preflight_failure_never_becomes_a_paper():
    a=dict(status='NETWORK_FAILED', sent=False, id=1, group='rules')
    b=dict(a,id=2)
    with pytest.raises(ValueError,match='acquisition mismatch'):
        paper.local_review(a,b,'negative sampling',pins=['0'*64]*2)
    with pytest.raises((ValueError,KeyError)):
        paper.local_review(a,b,'negative sampling',pins=[digest(a),digest(b)])
