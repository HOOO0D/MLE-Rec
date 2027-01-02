"""Synthetic CPU fixtures only. No data, service, or held-out evaluation required."""
import math
import random

import pytest

torch = pytest.importorskip("torch")

from mle_rec.experiment.recommendation.datasets.amazon import ROOT
from calibration.audit import split
from calibration.curves import materialize
from dynamics.probe import METHODS, TrainProbe, initialize, observing, tensors_hash
from dynamics.run import check_stream, fit, strata, verify_data


@pytest.fixture
def fixture(tmp_path, monkeypatch):
    monkeypatch.syspath_prepend(str(ROOT))
    users = list(range(140))
    histories = {i:[(i+k)%140 for k in range(7)] for i in users}
    part = split(users,histories)
    protocols = materialize(part,tmp_path)
    probe = TrainProbe(part.train,len(part.vocab),50)
    return part, (tmp_path,protocols,probe,strata(tmp_path,part.train,protocols))


def model():
    from amazon import build
    torch.manual_seed(123)
    return build(dict(model="sasrec",modular=True,max_len=50,n_items=140,device="cpu"))


def test_only_item_changes(fixture):
    for method in METHODS[:-1]:
        m = model()
        before = {k:p.clone() for k,p in m.named_parameters()}
        state = torch.get_rng_state()
        initialize(m,method,123)
        assert torch.equal(torch.get_rng_state(),state)
        for name,p in m.named_parameters():
            if name!="item_embedding.weight":
                assert torch.equal(p,before[name])
        w = m.item_embedding.weight
        assert not w[0].count_nonzero()
        if method=="I4":
            assert w.abs().max() <= math.sqrt(6/(140+50))
        else:
            scale = dict(I0=1.,I1=.1,I2=.02,I3=1/math.sqrt(50))[method]
            torch.testing.assert_close(w,before["item_embedding.weight"]*scale,rtol=0,atol=0)


def test_probe_is_training_only_and_side_effect_free(fixture):
    part, (_, _, probe, _) = fixture
    m = model()
    m.blocks[0].eval()
    flags = [module.training for module in m.modules()]
    for p in m.parameters():
        p.grad = torch.ones_like(p)
    before = tensors_hash(m.state_dict().values())
    state, python = torch.get_rng_state(), random.getstate()
    assert TrainProbe(part.train,140,50).sha256 == probe.sha256
    for u,ids,items in zip(probe.users.tolist(),probe.ids.tolist(),probe.items.tolist()):
        assert items[0]==part.train[u][-1] and ids[-3:]==part.train[u][:-1]
        assert len(set(items))==101 and not set(items[1:]).intersection(part.train[u])
    with observing(m):
        assert not m.training
        data, grad, hist = probe.evaluate(m)
        with torch.no_grad():
            scores = m.score_candidates(probe.users,probe.ids,probe.items)
            assert data["margin_mean"]==pytest.approx((scores[:,0]-scores[:,1]).mean().item(),abs=1e-6)
            assert data["scaled_rms"]==pytest.approx(data["input_rms"]*math.sqrt(50))
            assert sum(hist["positive"])==sum(hist["negative"])==140
            assert grad["attention"]>0
    assert flags==[module.training for module in m.modules()]
    assert before==tensors_hash(m.state_dict().values())
    assert all(torch.all(p.grad==1) for p in m.parameters())
    assert torch.equal(torch.get_rng_state(),state) and random.getstate()==python


@pytest.mark.parametrize("method",["I0","I4","bpr-mf"])
def test_diagnostics_exact_trajectory(fixture,method):
    _, args = fixture
    kwargs = dict(method=method,seed=42,points=(0,1,3),device="cpu")
    a,data = fit(*args,**kwargs)
    b,_ = fit(*args,**kwargs,diagnostics=False)
    assert a==b
    if method=="I4":
        original,_ = fit(*args,**dict(kwargs,method="I0"),diagnostics=False)
        check_stream(a,original)
        assert a["initial"]!=original["initial"]
    start,one,end = data["dynamics"]
    assert start["loss"] is None and start["optimizer_steps"]==start["item_update_coverage"]==0
    assert end["optimizer_steps"]==(3 if method=="bpr-mf" else 6)
    assert end["cumulative_positions"]==140*3*(4 if method=="bpr-mf" else 3)
    assert one["item_update_coverage"]>0
    assert all(m["probe_gradient"]>=0 and
               (m["train_gradient"] is None)==(m["epoch"]==0) for m in data["modules"])
    assert {r["stage"] for r in data["validation"]}=={"search","confirmation"}
    assert len(data["validation"])==6
    assert all(r["peak_mib"] is None for r in data["dynamics"])


def test_reject_changed_development_data(fixture):
    part,(folder,protocols,_,_) = fixture
    meta = dict(csv_sha256="abc")
    with pytest.raises(ValueError,match="fingerprint"):
        verify_data(part,meta,folder,protocols,dict(meta,selection_sha256="changed"))
