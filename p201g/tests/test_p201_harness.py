"""Local-only: synthetic audit events, CPU jobs and a disposable SQLite ledger."""
import json
from pathlib import Path
import time
from types import SimpleNamespace as Obj

import pytest

import mle_rec
from mle_rec import campaign, deepseek, harness, live_budget, sampling, scoring, worker_guard
from mle_rec.adapters import PyTorchAdapter
from mle_rec.schemas import dump, fingerprint
from mle_rec.skills import digest
from mle_rec.storage import Store


def test_environment_is_positive_selection(tmp_path, monkeypatch):
    class OnlySystemRoot:
        def __getitem__(self, k):
            assert k == "SYSTEMROOT"
            return "C:\\Windows"

        def __iter__(self):
            pytest.fail("must not enumerate parent variables")

    monkeypatch.setattr(worker_guard, "os", Obj(name="nt", environ=OnlySystemRoot(),
                                              defpath="unused", pathsep=";"))
    env = worker_guard.environment(tmp_path, {"device": "cpu"})
    assert set(env) == {"SYSTEMROOT", "WINDIR", "SYSTEMDRIVE", "PATH", "TMPDIR", "TEMP", "TMP",
                        "HOME", "USERPROFILE", "LOCALAPPDATA", "APPDATA", "CUDA_VISIBLE_DEVICES",
                        "HF_HUB_OFFLINE", "TRANSFORMERS_OFFLINE"}
    assert env["CUDA_VISIBLE_DEVICES"] == "-1" and Path(env["HOME"]).parent == tmp_path


def job_fixture(tmp_path):
    folder = tmp_path / "arm" / "campaign" / "exp" / "train"
    entry = tmp_path / "entry.py"
    entry.write_text('''
import os, sys, torch
from pathlib import Path
assert sys.flags.isolated and sys.flags.no_site
assert "P201_PARENT_CANARY" not in os.environ and os.environ["CUDA_VISIBLE_DEVICES"] == "-1"
assert Path.home().parent == Path.cwd()
for event, arg in [("socket.__new__", None), ("socket.connect", None), ("socket.getaddrinfo", None),
                   ("subprocess.Popen", None), ("os.system", None), ("open", ".env.example"),
                   ("open", "//remote/path"), ("open", "/proc/1/environ")]:
    try:
        sys.audit(event, arg)
    except PermissionError:
        continue
    raise AssertionError(event)

def build_model(source, config):
    return torch.nn.Linear(1, 1)

def train(model, data, config, seed):
    optimizer = torch.optim.Adam(model.parameters(), lr=.01)
    model(torch.ones((2, 1))).mean().backward()
    optimizer.step()
''', encoding="utf-8")
    task = Obj(training_config=dict(device="cpu"), adapter="torch", train_entrypoint=str(entry),
               dataset_path="synthetic", collect_diagnostics=False)
    ws = Obj(sampling=False, generated=False, policy=Obj(level="L0"))
    job = dict(directory=str(folder), stage="train", limit=55, seed=17, deadline=time.time()+60)
    return PyTorchAdapter(task, ws), job, dict(source=str(tmp_path)), folder


def test_guarded_cpu_worker_and_receipt_reuse(tmp_path, monkeypatch):
    monkeypatch.setenv("P201_PARENT_CANARY", "not-for-workers")
    adapter, job, record, folder = job_fixture(tmp_path)
    result = adapter.train(job, record)
    assert result["status"] == "OK", adapter.logs(job)
    output = json.loads((folder / "output.json").read_bytes())
    assert output["worker_guard"] == worker_guard.VERSION and output["peak_gpu_memory"] == 0
    assert (folder / "weights.pt").is_file() and adapter.train(job, record) == result
    with pytest.raises(ValueError, match="job spec changed"):
        adapter.train(dict(job, deadline=job["deadline"] + 60), record)


def test_wall_expired_before_dispatch_and_unknown_worker(tmp_path):
    adapter, job, record, folder = job_fixture(tmp_path)
    job["deadline"] = 0
    result = adapter.train(job, record)
    assert result["status"] == "TIMEOUT" and not (folder / "pid").exists()
    missing = folder.parent / "lost"
    missing.mkdir()
    (missing / "started").touch()
    result = adapter.train(dict(job, directory=str(missing)), record)
    assert result["status"] == "INTERRUPTED" and result["seconds"] == job["limit"]
    assert not (missing / "pid").exists()


@pytest.fixture
def manager(tmp_path, monkeypatch):
    monkeypatch.setattr(harness, "settings", lambda: pytest.fail("legacy settings"))
    monkeypatch.setattr(harness, "Memory", lambda *_: None)
    root = tmp_path / "arms" / "a" / "campaign"
    root.mkdir(parents=True)
    plan = live_budget.design("LIVE-A")
    limits = plan["roles"]["main"]
    runtime = dict(version="p201-a", gate_protocol="full-paired-v2", unit="LIVE-A", live=False, provider=deepseek.profile(), budget=plan)
    batch = dict(runtime=runtime)
    (tmp_path / "batch.json").write_text(dump(batch), encoding="utf-8")
    arm = dict(protocol="p7-v15", runtime=runtime, role="main")
    task = Obj(adapter="torch", provider="deepseek", mutation_policy={}, mutation_mode=scoring.VERSION,
               context_mode="ENHANCED_CONTEXT", distill_interval=3, dataset_name="synthetic",
               backbone_name="BPR-MF", training_config=dict(device="cpu", model="bpr-mf"),
               allowed_modifications={scoring.MODEL: ["DIM", "INIT_STD"]}, protected_files=["amazon.py"],
               max_iterations=limits["rounds"], llm_call_budget=limits["calls"],
               gpu_budget=dict(campaign_seconds=limits["cpu_seconds"], experiment_seconds=600),
               campaign_id="campaign", primary_metric="NDCG@10", random_seeds=[42, 43])
    state = dict(study=dict(batch=digest(batch), comparison=arm), calls=0, iterations=4, active=4,
                 seconds=0, started_at=time.time(), champion=None, protocol_hash="contract",
                 campaign=dict(stage="BENCHMARK", max_wall_seconds=limits["wall_seconds"]))
    db = Store(root, create=True)
    db.initialize({}, state)
    monkeypatch.setattr(db, "load", lambda: (task, state))
    try:
        with pytest.raises(ValueError, match="transport not authorized"):
            harness.ExperimentManager(root, db)
        with deepseek.simulated(lambda body: pytest.fail("unexpected transport")):
            yield harness.ExperimentManager(root, db)
    finally:
        db.db.close()


@pytest.mark.parametrize("phase,op,prefix", [("PROPOSAL", "plan_enhanced", "research"),
                                            ("REFLECTION", "reflect_enhanced", "reflection")])
def test_round_four_resume_no_second_prompt(manager, monkeypatch, phase, op, prefix):
    m = manager
    assert isinstance(m.agent.provider, deepseek.DeepSeek) and not m.agent.provider.live
    row = dict(experiment_id="four", iteration=4, phase=phase, provider_calls=0, repairs=0)
    folder = m.root / row["experiment_id"]
    folder.mkdir()
    path = folder / (prefix + "_context_0.json")
    path.write_text(dump(dict(active_skills=[])), encoding="utf-8")
    entry = dict(file=path.name, sha256=fingerprint(path))
    if phase == "PROPOSAL":
        row["research_contexts"] = [entry]
    else:
        row["reflection_context"] = entry
    m.db.save(m.state, row, "phase")

    def accepted():
        receipt = m.db.get(4)["llm_calls"][0]
        assert receipt["status"] == "PENDING" and receipt["settlement"] == "RESERVED"
        assert receipt["reserved_output"] == 4096 and receipt["currency"] == "CNY"
        assert 0 < m.agent.provider.campaign_timeout <= 45
        m.agent.provider.receipt.update(status="OK", sent=True, reported_model="deepseek-flash",
                                        input_tokens=100, output_tokens=10)
        return dict(proposal_status="ABSTAIN", plan="insufficient evidence") if phase == "PROPOSAL" else {}

    campaign.invoke(m, row, op, accepted)
    # Interrupt immediately after the durable result but before the phase transition.
    recovered = harness.ExperimentManager(m.root, m.db)
    monkeypatch.setattr(recovered, "check_inputs", lambda *_: None)
    recovered.advance(m.db.get(4))
    saved = m.db.get(4)
    assert saved["phase"] == "MEMORY_UPDATE" and len(saved["operation_results"]) == 1
    assert len(list(folder.iterdir())) == 1 and live_budget.summary(m.root)["calls"] == 1
    path.write_text("{}", encoding="utf-8")
    with pytest.raises(ValueError, match="cached view integrity"):
        recovered._cached_view(row, op)


def test_interrupt_after_reservation_pauses(manager):
    m = manager
    row = dict(experiment_id="four", iteration=4, phase="PROPOSAL", provider_calls=0, repairs=0)
    m.db.save(m.state, row, "phase")
    m.charge_call(row, "plan_enhanced")
    for _ in range(2):
        with pytest.raises(campaign.Pause):
            live_budget.check(m)
    assert m.state["calls"] == 1 and m.state["status"] == "PAUSED"
    assert m.db.get(4)["llm_calls"][0]["status"] == "UNKNOWN_AFTER_INTERRUPT"


def test_runtime_gate_and_unique_induction_boundary(manager, monkeypatch):
    m = manager
    with pytest.raises(ValueError):
        harness._runtime(m.task, None)
    with pytest.raises(ValueError):
        harness._runtime(m.task, dict(m.comparison, skill_cycle="bootstrap-v1"))
    with pytest.raises(ValueError):
        harness._runtime(Obj(provider="mock"), m.comparison)
    with pytest.raises(ValueError, match="transport not authorized"):
        harness._runtime(Obj(**dict(vars(m.task), dataset_name="public")),
                         dict(m.comparison, runtime=dict(m.runtime, live=True)))
    with pytest.raises(ValueError):
        harness._runtime(m.task, dict(m.comparison, runtime=dict(m.runtime, gate_protocol="v1")))
    m.runtime.update(unit="LIVE-C", budget=live_budget.design("LIVE-C"))
    limits = m.runtime["budget"]["roles"]["main"]
    m.task.max_iterations, m.task.llm_call_budget = limits["rounds"], limits["calls"]
    m.task.mutation_mode = sampling.VERSION
    m = harness.ExperimentManager(m.root, m.db)
    m.state["campaign"].update(actions={"steps": 6}, skill_mode="LEARNED_V1")
    assert [i for i in range(1, 7) if m._may_learn(dict(iteration=i, trials=[1]))] == [3]
    assert not m._may_learn(dict(iteration=3, trials=[]))
    for role in ("A", "B"):
        m.comparison.update(role=role)
        assert not m._may_learn(dict(iteration=3, trials=[1]))
    m.comparison.update(role="main")
    m.state.update(iterations=3, active=None, champion=0)
    monkeypatch.setattr(m, "champion", lambda: dict(experiment_id="base", git_commit="commit",
                                                    method_sha256="sha"))
    order = []
    monkeypatch.setattr(mle_rec, "study_runner", Obj(load=lambda base: ({}, None)), raising=False)
    monkeypatch.setattr(mle_rec, "live_cycle", Obj(verify=lambda *args: order.append(args[-1]["iterations"])),
                        raising=False)
    monkeypatch.setattr(campaign, "boundary", lambda _, i: order.append(i))
    for i in range(4, 7):
        assert not m.budget.exhausted()
        assert m.create(False)["iteration"] == i
        m.state["active"] = None
    assert order == [3, 4, 5, 6]
    assert m.budget.exhausted() == "iterations"


def test_worker_reservation_gate_cap_and_recovery(manager, monkeypatch):
    m = manager
    m.task.experiment_timeout = 90
    m.state.update(main_deadline=time.time() + 15, seconds=m.task.gpu_budget["campaign_seconds"] - 8)
    row = dict(experiment_id="four", iteration=4, phase="VERIFICATION", job=None, gpu_seconds=0,
               verification=harness.V.reports("four"), trials=[], attempts=[], artifact_paths=[])
    with pytest.raises(harness.V.GateError, match="G0 approval missing"):
        m.run_job(row, "verify")
    row["verification"]["G0"]["status"] = harness.V.PASS
    monkeypatch.setattr(m, "check_inputs", lambda *_: None)

    def verify(job, r):
        assert m.db.get(4)["job"] == job
        assert job["deadline"] == m.state["main_deadline"] and job["limit"] == 8
        m.check_reservation(r)
        with pytest.raises(ValueError, match="reservation integrity"):
            m.check_reservation(dict(r, job=dict(job, limit=9)))
        return dict(status="TIMEOUT", seconds=8)

    monkeypatch.setattr(m.adapter, "verify", verify)
    with pytest.raises(harness.V.GateError, match="TIMEOUT"):
        m.run_job(row, "verify")
    assert row["job"] is None and m.state["reason"] == "worker timeout"
    assert m.budget.remaining()["seconds"] == 0 and m.budget.exhausted() == "seconds"
    with pytest.raises(ValueError, match="budget exhausted"):
        m.run_job(row, "verify")
