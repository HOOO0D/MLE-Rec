"""C1. Single synthetic reflection through the frozen A provider, never a study run."""
import hashlib
import json
import os
from pathlib import Path
import sys
import tempfile
import threading
import time
from types import SimpleNamespace
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
DEST = ROOT / "runs/c1-deepseek-20261222"
DATE = "2026-12-22"


def check(ok):
    if not ok:
        raise ValueError("C1 precondition failed")


def load(live):
    check(sys.flags.isolated and sys.flags.no_site and sys.dont_write_bytecode)
    check(ROOT == Path(r"E:\AI\MLE-Rec") and Path(sys.executable) == Path(r"E:\AI\envs\torch-learning\python.exe"))
    for name, pin in (("live_a.py", "101e276951fb786fc560d1ba315f1c397ccadcb10659ddb3a5bd1adf5c92016c"),
                      ("credentials.py", "4b8c9b84886eaf0c38cef1bf6f3d92ce4c3b0693a00dd6caef11ad0294f18bc9")):
        check(hashlib.sha256((HERE / name).read_bytes()).hexdigest() == pin)
    sys.path.insert(0, str(HERE))
    import live_a as app
    import credentials
    check(not credentials.ambient_conflict())
    sys.addaudithook(credentials.protect_children)

    def guard(event, args):
        if event.startswith("socket.") and event != "socket.gethostname":
            if not live or credentials.KEY not in os.environ:
                raise PermissionError
        if credentials.KEY in os.environ and event in ("subprocess.Popen", "os.system", "os.spawn", "os.exec"):
            raise PermissionError

    sys.addaudithook(guard)
    app.SOURCE = ROOT / "runs/rc201a2"
    check(app.SOURCE.resolve() == app.SOURCE and DEST.resolve() == DEST)
    os.chdir(app.SOURCE)
    os.environ.update(CUDA_VISIBLE_DEVICES="-1", HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1",
                      GIT_OPTIONAL_LOCKS="0", OMP_NUM_THREADS="1")
    sys.path.append(str(Path(sys.executable).parent / "Lib/site-packages"))
    app.verify_source()
    sys.path[:0] = [str(app.SOURCE / "src"), str(app.SOURCE)]
    return app, credentials


def fixture():
    # Public schema labels only. All numbers and identifiers are constructed locally.
    return dict(
        task_specification=dict(task_type="next_rating_basket", backbone_name="BPR-MF",
            metric_direction="maximize", dataset_name="MovieLens-100K", random_seeds=[42, 43, 44],
            primary_metric="NDCG@10", secondary_metrics=["Recall@10", "Hit@10"],
            min_delta=0.001, min_seed_wins=2),
        champion_summary=dict(experiment_id="LIVE-A_17-0000", primary_metric=0.20,
                              secondary_metrics={"Recall@10": 0.3, "Hit@10": 0.4}),
        outcome=dict(experiment_id="LIVE-A_17-0001", promotion_status="REJECTED",
            failure_type="PERFORMANCE_FAILURE", change=dict(file="bpr_mf.py", variable="DIM", value=16),
            hypothesis="Synthetic example only. All scores and experiments are fictional. "
                       "The hypothesis was that a smaller embedding would improve ranking.",
            scores_by_seed={str(s): {"NDCG@10": v, "Recall@10": 0.28, "Hit@10": 0.38}
                            for s, v in [(42, 0.18), (43, 0.19), (44, 0.17)]}),
        remaining_budget=dict(calls=1), evidence_index={"1": "EV:champion"})


def invoke(base, batch, context, live, cred):
    from mle_rec import campaign, deepseek, live_budget as lb
    from mle_rec.agent import ResearchAgent
    from mle_rec.harness import ExperimentManager
    from mle_rec.policy import BudgetManager
    from mle_rec.skills import digest
    from mle_rec.storage import Store
    rt = batch["runtime"]
    arm = dict(protocol="p7-v15", role="main", runtime=rt)
    study = dict(batch=digest(batch), comparison=arm)
    spec = dict(stage="BENCHMARK", max_wall_seconds=45, max_api_calls=1,
                max_api_tokens_if_supported=lb.TOKENS, max_api_estimated_cost=None,
                accounting="CNY", provider_fingerprint=digest(rt["provider"]), comparison_hash=digest(study))
    task = SimpleNamespace(provider="deepseek", campaign_id="C1", max_iterations=1,
                           llm_call_budget=1, context_bytes=65536,
                           gpu_budget=dict(campaign_seconds=45, experiment_seconds=45))
    state = dict(campaign=spec, campaign_hash=digest(spec), study=study, status="RUNNING", seconds=0,
                 calls=0, iterations=1, active=1, started_at=time.time(), champion=None, interventions=[])
    row = dict(phase="REFLECTION", iteration=1, repairs=0, provider_calls=0, experiment_id="C1-synthetic",
               actions=[], gpu_seconds=0, primary_metric=None, trials=[], parameters=0, verification={},
               promotion_status="PENDING")
    root = base / "arms/main/main"
    root.mkdir(parents=True)
    db = Store(root, create=True)
    try:
        db.initialize({}, state)
        db.save(state, row, "created")
        agent = ResearchAgent(deepseek.DeepSeek(arm))
        manager = SimpleNamespace(task=task, state=state, root=root, runtime=rt, db=db, comparison=arm,
                                  agent=agent, budget=BudgetManager(task, state))
        manager.charge_call = ExperimentManager.charge_call.__get__(manager)

        def request():
            call = db.get(1)["llm_calls"][0]
            check(call == agent.provider.receipt and call["settlement"] == "RESERVED" and state["calls"] == 1)
            with deepseek.authorized():
                if live:
                    with cred.injected():
                        return agent.reflect_structured(context)
                with patch.dict(os.environ, {cred.KEY: "offline_only_canary"}):
                    return agent.reflect_structured(context)

        try:
            campaign.invoke(manager, row, deepseek.REFLECT, request)
        except campaign.Pause:
            if not live:
                raise
        else:
            state.update(status="COMPLETED", active=None)
            db.save(state, row, "c1_complete")
    finally:
        db.db.close()
    bill = lb.summary(base)
    check(len(bill["receipts"]) == 1)
    return dict(phase="C1", mode="real" if live else "offline_mock", synthetic=True,
                batch=digest(batch), campaign_started=False, retries=0,
                unsettled=bill["reserved_calls"], blocked=bill["blocked"], receipt=bill["receipts"][0])


def save(path, record):
    with path.open("x", encoding="utf-8") as stream:
        json.dump(record, stream, indent=2, ensure_ascii=False, allow_nan=False)
        stream.flush()
        os.fsync(stream.fileno())


def main(args):
    live = len(args) == 2 and args[0] == "--send-once"
    check(live or args in ([], ["--offline"]))
    app, cred = load(live)
    from mle_rec import deepseek, egress, live_budget as lb
    from mle_rec.skills import digest
    context = fixture()
    view = egress.outbound(deepseek.REFLECT, context, "LIVE-A", "main", True)
    rt = dict(version="p201-a", unit="LIVE-A", live=True, provider=deepseek.profile(),
              budget=lb.design("LIVE-A"), price_date=DATE, price_calendar="regular")
    batch = dict(version="p7-v15", runtime=rt, purpose="C1 synthetic reflection only", requests=1,
                 candidate=app.CANDIDATE, public_context=view, launcher=hashlib.sha256(Path(__file__).read_bytes()).hexdigest())
    pin = digest(batch)
    check(rt["provider"]["model"] == "deepseek-flash" and rt["budget"]["request_cny"] == 0.198656)
    if live:
        check(app.current_day() == DATE and args[1] == pin and not DEST.exists())
        check(cred.credential()[0] == "PRESENT")
        DEST.mkdir()  # Exclusive one-shot marker. No retry path even after a crash.
        save(DEST / "batch.json", batch)
        watchdog = threading.Timer(45, os._exit, args=(124,))
        watchdog.daemon = True
        watchdog.start()
        try:
            result = invoke(DEST, batch, context, True, cred)
            save(DEST / "connection_receipt.json", result)
        finally:
            watchdog.cancel()
    else:
        with tempfile.TemporaryDirectory(dir=ROOT / "runs", prefix="c1-mock-") as tmp, \
                patch.object(deepseek.http.client, "HTTPSConnection") as conn:
            save(Path(tmp) / "batch.json", batch)
            response = conn.return_value.getresponse.return_value.__enter__.return_value
            response.status = 200
            response.getheader.return_value = "offline"
            reply = dict(OBSERVED_FACT=[1], INTERPRETATION="Synthetic example only.",
                         HYPOTHESIS="Capacity may matter.", INCONCLUSIVE="No paired observations.")
            payload = dict(id="offline", model="deepseek-flash", choices=[dict(finish_reason="stop",
                           message=dict(role="assistant", content=json.dumps(reply)))],
                           usage=dict(prompt_tokens=500, completion_tokens=100, prompt_cache_hit_tokens=0,
                                      prompt_cache_miss_tokens=500))
            response.read1.side_effect = [json.dumps(payload).encode(), b""]
            result = invoke(Path(tmp), batch, context, False, cred)
            client = conn.return_value
            check(client.request.call_count == 1 and conn.call_args.args == ("api.deepseek.com",))
            method, endpoint, data, _ = client.request.call_args.args
            check(method == "POST" and endpoint == "/chat/completions" and len(data) <= 3072)
            check(json.loads(json.loads(data)["messages"][1]["content"]) == view)
            check(not result["blocked"] and result["unsettled"] == 0)
    print(json.dumps(result, ensure_ascii=True))
    return 2 if result["blocked"] else 0


if __name__ == "__main__":
    try:
        code = main(sys.argv[1:])
    except BaseException:
        if sys.argv[1:] == ["--offline"]:
            raise
        print("BLOCKED")
        code = 2
    sys.exit(code)
