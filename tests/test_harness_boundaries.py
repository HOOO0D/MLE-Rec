"""Cross-module invariants for the serial Harness and its compatibility API."""
from types import SimpleNamespace

import pytest

from mle_rec import harness, policy, verification as gates
from mle_rec.experiment import control
from mle_rec.harness import budget, jobs, promotion, state
from mle_rec.storage import EDGES


@pytest.mark.regression
def test_single_policy_and_budget_implementation():
    assert harness.BudgetManager is policy.BudgetManager is budget.BudgetManager
    assert harness.PromotionPolicy is policy.PromotionPolicy is promotion.PromotionPolicy
    assert control.charge_call is budget.charge_call
    assert control.confirm is promotion.confirm
    assert state.EDGES is EDGES


@pytest.mark.security
def test_invalid_phase_cannot_submit_or_write():
    manager = SimpleNamespace(comparison=None, task=SimpleNamespace(provider="mock"),
                              champion=lambda: None)
    row = {"phase": "CREATED"}
    with pytest.raises(ValueError, match="illegal transition"):
        state.transition(manager, row, "PROMOTED")
    assert row == {"phase": "CREATED"}
    with pytest.raises(RuntimeError, match="unknown phase"):
        state.advance(manager, {"phase": "COMPLETED"})


@pytest.mark.security
@pytest.mark.parametrize("stage,gate", [("train", "G3"), ("evaluate", "G3"), ("confirm", "G4")])
def test_recovered_worker_settles_original_lease_before_failure(tmp_path, stage, gate):
    events = []
    job = dict(directory=str(tmp_path), stage=stage, limit=20, deadline=42, seed=43)
    row = dict(iteration=1, trials=[{"seed": 42}], job=job, gpu_seconds=1,
               verification=gates.reports("trial"), attempts=[], artifact_paths=[])
    for key in ("G0", "G1", "G2", "G3"):
        row["verification"][key]["status"] = gates.PASS
    def execute(reservation, record):
        assert reservation is job and record is row
        events.append("execute")
        return dict(status="TIMEOUT", seconds=6)

    adapter = SimpleNamespace(verify=execute, train=execute, evaluate=execute)
    ledger = {"seconds": 2}
    manager = SimpleNamespace(runtime=True, adapter=adapter, state=ledger,
                              budget=budget.BudgetManager(None, ledger),
                              check_inputs=lambda record: events.append("inputs"),
                              champion=lambda: None, task=object())
    # Isolate receipt handling from the live protocol's independent eligibility checks.
    from mle_rec import live_protocol
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(live_protocol, "search_eligibility", lambda *args: events.append("eligible"))
        with pytest.raises(gates.GateError, match="TIMEOUT") as failure:
            jobs.run_job(manager, row, stage)
    assert failure.value.gate == gate
    assert events == (["eligible"] if stage == "confirm" else []) + ["inputs", "execute"]
    assert row["job"] is None and ledger["seconds"] == 8 and row["gpu_seconds"] == 7
    assert row["attempts"] == [dict(job, gate=gate, status="TIMEOUT", seconds=6)]
    assert row["verification"][gate]["resource_usage"]["worker_seconds"] == 6


@pytest.mark.security
@pytest.mark.parametrize("failure", ["gate", "checkpoint", "parent"])
def test_promotion_rechecks_evidence_before_champion_change(failure):
    parent = {"experiment_id": "original"}
    status = {"champion": 0}
    row = dict(iteration=1, trials=[{"seed": 42}], verification=gates.reports("trial"))
    for key in ("G0", "G1", "G2", "G3", "G4"):
        row["verification"][key]["status"] = gates.PASS
    if failure == "gate":
        row["verification"]["G4"]["status"] = gates.FAIL

    def check_inputs(record):
        if failure == "parent" and record is parent:
            raise ValueError("parent changed")

    def load_weights(trial):
        if failure == "checkpoint":
            raise ValueError("checkpoint changed")

    manager = SimpleNamespace(runtime=None, state=status, check_inputs=check_inputs,
                              adapter=SimpleNamespace(load_weights=load_weights))
    with pytest.raises((gates.GateError, ValueError), match="G4|checkpoint changed|parent changed"):
        state.advance(SimpleNamespace(**vars(manager), champion=lambda: parent),
                      dict(row, phase="PROMOTION"))
    assert status == {"champion": 0}
