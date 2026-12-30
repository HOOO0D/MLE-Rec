"""Trusted LIVE-C controller for the prior-review protocol.

Use only the reviewed registration. StudyRunner owns execution, accounting
and recovery. A new registration requires a fresh directory and pin.
"""
import hashlib
import json
import os
from pathlib import Path
import sys
import time
import ctypes
import threading

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
REGISTRATION = ROOT / "docs/p27/protocol-273.json"
PIN = "b93226d15e58d64bbf67a7fabc4cdc9654baa74d6177b172516dd3c73d3657a9"


def registration():
    raw = REGISTRATION.read_bytes()
    if REGISTRATION.resolve() != REGISTRATION or hashlib.sha256(raw).hexdigest() != PIN:
        raise RuntimeError("invalid LIVE-C registration")
    return json.loads(raw)


REVIEW = registration()
BASE = ROOT / "runs" / REVIEW["directory"]
OLD = ROOT / "runs/v26-1230/C"
PRIOR = "6cd4ac95e8dae40dbfb789b1745a9deef4b33ea444386c120d2ce6160579872c"
BATCH = REVIEW["batch"]
SOURCE_PIN = REVIEW["core"]
STAGE = REVIEW["stage"]
WALL = 13185
CELL = "LIVE-C_17"
POSTS = CHILDREN = 0
ARMED = False
DATE = REVIEW["review_date"]


def check(ok):
    if not ok:
        raise RuntimeError("LIVE-C batch verification failed")


def watchdog():
    # Windows x64 JOBOBJECT_EXTENDED_LIMIT_INFORMATION. Kill all descendants on close.
    from ctypes import wintypes as w
    check(ctypes.sizeof(ctypes.c_void_p) == 8)
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateJobObjectW.restype = w.HANDLE
    kernel.GetCurrentProcess.restype = w.HANDLE
    kernel.SetInformationJobObject.argtypes = [w.HANDLE, ctypes.c_int, w.LPVOID, w.DWORD]
    kernel.AssignProcessToJobObject.argtypes = [w.HANDLE, w.HANDLE]
    kernel.TerminateJobObject.argtypes = [w.HANDLE, w.UINT]
    job = kernel.CreateJobObjectW(None, None)
    check(job)
    limits = ctypes.create_string_buffer(144)
    w.DWORD.from_buffer(limits, 16).value = 0x2000
    check(kernel.SetInformationJobObject(job, 9, limits, len(limits)))
    check(kernel.AssignProcessToJobObject(job, kernel.GetCurrentProcess()))
    timer = threading.Timer(WALL, kernel.TerminateJobObject, (job, 124))
    timer.daemon = True
    timer.start()


def guard(event, args):
    global POSTS, CHILDREN
    if event == "subprocess.Popen":
        c2.offline(event, args)
        CHILDREN += 1
    elif event in ("os.system", "os.exec", "os.spawn", "os.startfile", "os.posix_spawn"):
        raise PermissionError
    elif event.startswith("socket.") and event != "socket.gethostname":
        check(ARMED)
        if event == "socket.getaddrinfo":
            check(args[0] == "api.deepseek.com" and args[1] == 443)
    elif event == "http.client.connect":
        check(ARMED and args[1:3] == ("api.deepseek.com", 443))
    elif event == "http.client.send":
        client, data = args
        check(ARMED and client.host == "api.deepseek.com" and client.port == 443)
        if data.startswith(b"POST "):
            check(data.startswith(b"POST /chat/completions HTTP/1.1\r\n") and POSTS < 73)
            POSTS += 1


def runtime():
    check(sys.flags.isolated and sys.flags.no_site and sys.dont_write_bytecode)
    check(ROOT == Path(r"E:\AI\MLE-Rec") and Path(sys.executable) == Path(r"E:\AI\envs\torch-learning\python.exe"))
    check(BASE.resolve() == BASE and (BASE / "source").resolve() == BASE / "source")
    for name, pin in (("live_a.py", "101e276951fb786fc560d1ba315f1c397ccadcb10659ddb3a5bd1adf5c92016c"),
                      ("credentials.py", "4b8c9b84886eaf0c38cef1bf6f3d92ce4c3b0693a00dd6caef11ad0294f18bc9"),
                      ("c2_baseline.py", "45fdcc503b6246b15a7e55d64377a61c5af6d2ec0046d51c68b5ebadf7d84e9e"),
                      ("c3_live.py", "d80964f0367a3cc508ca569d29b3a4aeec81a6fba1542847dbb764ff386d0e5c")):
        check(hashlib.sha256((HERE / name).read_bytes()).hexdigest() == pin)
    sys.path.insert(0, str(HERE))
    import credentials
    global c2
    import c2_baseline as c2
    import live_a as app
    app.pinned(ROOT / "archive/legacy/docs/p201c/live_c_design.md","5b66f1efcc6936fe0f45a29caacf53ef9be2ef2c9e16675d8d4acb333df89dd8")
    app.pinned(ROOT / "archive/legacy/docs/p201d52/handoff.md","7fe378149fff738e58dc7ecd24f54750d70dde7aaee94e32a18e2cfa4609910a")
    app.pinned(ROOT / "archive/legacy/docs/p201d53/handoff.md","b7b56c707de3d517920e2bb3aff1990cc0682a55452c772499a1b10ca11f1c27")
    app.pinned(ROOT / "archive/legacy/docs/p201d54/handoff.md","756c2b1123120cdb9802ee875f126bd2ab7c1e6833639bfe581fa888bde3cebb")
    app.pinned(ROOT / "archive/legacy/docs/p201d54/offline_evidence.json","2180fc24f71deab7ee1d0b000186e3fadf258ae7cee82453f5b0fc9a3f9a55fb")
    app.pinned(ROOT / "archive/legacy/docs/p22/protocol.md","f2d2eafaa6c4b7dd6c7c6b61327be49bdce4dedb6de705af4da52650bf08b68e")
    app.pinned(ROOT / "docs/p24/protocol.md","203c1f2f9dc70e81ff33c080051a1a5411a9db77b7cf5921c9ac9e122791aa30")
    check(not credentials.ambient_conflict())
    sys.addaudithook(credentials.protect_children)
    sys.addaudithook(guard)
    app.DATE, app.CELL = DATE, CELL
    app.BASE, app.SOURCE, app.BATCH = BASE, BASE / "source", BASE / "C"
    app.CANDIDATE, app.PIN = SOURCE_PIN, BATCH
    os.chdir(app.SOURCE)
    os.environ.update(CUDA_VISIBLE_DEVICES="-1", OMP_NUM_THREADS="1", HF_HUB_OFFLINE="1",
                      TRANSFORMERS_OFFLINE="1", GIT_OPTIONAL_LOCKS="0")
    sys.path.append(str(Path(sys.executable).parent / "Lib/site-packages"))
    import runpy
    release = app.SOURCE / "ops/p25/release.py"
    app.pinned(release, REVIEW["builder"])
    verifier = runpy.run_path(str(release))
    check(verifier["PIN"] == SOURCE_PIN and len(verifier["verify"](app.SOURCE, True)) == 200)
    sys.path[:0] = [str(app.SOURCE / "src"), str(app.SOURCE)]
    from mle_rec import study_runner as runner, live_budget as lb, v15, deepseek
    from mle_rec.skills import digest
    check(runner.ROOT == app.SOURCE and app.BATCH.resolve() == app.BATCH)
    check(digest(runner.read(app.BATCH / "batch.json")) == BATCH)
    spec, template = runner.load(app.BATCH)
    from mle_rec import live_cycle, live_protocol
    old = runner.read(OLD / "batch.json")
    check(digest(old) == PRIOR and digest(spec) == BATCH and spec["live"] is True)
    check(spec["cells"] == [dict(id=CELL, group="LIVE-C", seed=17, variant=None)])
    check(spec["inputs"] == json.loads(json.dumps(old["inputs"]).replace(OLD.parent.name, BASE.name)))
    check(spec["commitment"] == old["commitment"] == runner.read(BASE / "public/commitment.json"))
    check(not spec["initial_memory"] and not spec["static"] and not spec["validated"] and spec["corpus"] is None)
    check(spec["provider"] == old["provider"] == deepseek.profile())
    from mle_rec import ablation
    check(dict(old["cycle_design"], version="live-c-paired-v5", windows=REVIEW["windows"]) == spec["cycle_design"] and ablation.BPR_SPACE=="bpr-design-v2")
    check(spec["cycle_design"] == live_cycle.expanded_design(spec["runtime"]) and REVIEW["windows"] == [3,5,6])
    check(len(ablation.registry()) == 12)
    from mle_rec.experiment.config import read_config
    expected = read_config(app.SOURCE / "configs/experiments/skill_review.yaml")
    check(spec["experiment"] == expected and digest(expected) == REVIEW["experiment"])
    check(expected["experiment"]["name"] == REVIEW["profile"] and expected["budget"] == old["experiment"]["budget"])
    prior = old["runtime"]["budget"]
    limits = dict(prior, induction=dict(prior["induction"], iterations=REVIEW["windows"]))
    check(spec["runtime"] == dict(old["runtime"], price_date=DATE, price_calendar=REVIEW["calendar"],
                                  experiment_sha256=digest(expected), lifecycle="prior-review-v1", budget=limits))
    check(REVIEW["max_starts"] == 1 and REVIEW["max_posts"] == 73 and REVIEW["max_cny"] == 14.501888)
    check(spec["task"] == json.loads(json.dumps(old["task"]).replace(OLD.parent.name, BASE.name)))
    check({k for k in spec if spec[k] != old.get(k)} == {"runtime","code","inputs","root_sha256","task","template_sha256","experiment","cycle_design"})
    check(set(spec)==set(old))
    check(all(hashlib.sha256((app.SOURCE/n).read_bytes()).hexdigest()==h for n,h in spec["code"]["files"].items()))
    check(digest(runner.read(OLD/"sealed.json"))=="d3cecd7d50a2707e4bd3612ea11ae0619c098ae5f547b98c7c6882f851756dec")
    check(not sys.flags.optimize)
    for name in ("task.yaml","commitment.json","train.tsv","search.tsv","confirm.tsv"):
        path = BASE / "public" / name
        check(path.is_file() and path.resolve() == path)
    task,study,cfg,replies = v15.resolve(spec,template,spec["cells"][0])
    rt = live_cycle._contract(task,study,cfg,spec)
    check(spec["wall"] == WALL and rt["price_date"] == DATE and rt["price_calendar"] == "regular")
    check(rt["budget"]["global_cny"] == 14.501888 and sum(v["calls"] for v in rt["budget"]["roles"].values()) == 73)
    check(task.campaign_id == CELL and task.random_seeds == [42,43,44] and task.min_delta == .001 and replies is None)
    check(cfg.api_retries == cfg.invalid_retries == 0 and cfg.skill_mode == "LEARNED_V1" and not cfg.literature)
    check(app.current_day() == DATE)
    live_protocol.controls(spec,True,None,BATCH,DATE)
    for name,mod in list(sys.modules.items()):
        if name.split(".")[0] in {"mle_rec","acceptance","benchmark_p7","backbone"} and getattr(mod,"__file__",None):
            check(Path(mod.__file__).resolve().is_relative_to(app.SOURCE))
    return app,runner,lb,task,study,cfg


def main(args):
    global ARMED
    live = args == ["--authorize-live","--approve-batch",BATCH,"--price-date",DATE,"--stage",STAGE]
    check(live or args == ["--check"])
    app,runner,lb,task,study,cfg = runtime()
    from mle_rec import v15,live_protocol
    from mle_rec.schemas import fingerprint
    from acceptance.p8_campaign import check_baseline
    state = app.inspect(lb)
    stamp = BASE / "start.used"
    check(state["status"] == "FROZEN" and state["date_valid"] and not stamp.exists() and
          not any(state[k] for k in ("baseline","iterations","calls","sealed","blocked","active","reserved_calls","unknown")))
    watchdog()
    print(json.dumps(state),flush=True)
    if not live:
        return 0
    check(app.credentials.credential()[0] == "PRESENT")
    with stamp.open("x",encoding="utf-8") as f:
        json.dump(dict(stage=STAGE,authority=REVIEW["authorization"],batch=BATCH,candidate=SOURCE_PIN,start=time.time(),
                       scope="one LIVE-C_17 with conditional paired validation, up to 73 POSTs",external_controls_attested=REVIEW["external_controls_attested"]),f)
        f.flush()
        os.fsync(f.fileno())
    check(app.execute(runner,"baseline-only",state))
    ready = app.inspect(lb)
    folder = app.BATCH / "arms" / CELL / CELL
    live_protocol.check_resume(folder,task,study,cfg)
    s,rows = lb._read(folder / "harness.sqlite3")
    check(ready["status"] == "READY" and ready["baseline"] and not ready["calls"] and
          not ready["iterations"] and not ready["blocked"] and len(rows) == 1 and s["champion"] == 0)
    check_baseline(rows[0],task)
    v15.check_start(app.BATCH,task,folder,rows[0])
    check(fingerprint(app.BATCH / "baseline.json") == "1484bc98d7d00b0acab944ae9399e17f255a3097188d80949635a30792675f33")
    check(app.current_day() == DATE and s["started_at"] + WALL > time.time() + 45)
    print("BASELINE MATCH",flush=True)
    ARMED = True
    try:
        with app.credentials.injected():
            runner.run_cell(app.BATCH,CELL,authorize_live=True,approve_batch=BATCH,price_date=DATE,resume=True)
    finally:
        ARMED = False
    bill = lb.summary(app.BATCH)
    final,_ = lb._read(folder / "harness.sqlite3")
    print(json.dumps(dict(status=final["status"],iterations=final["iterations"],calls=bill["calls"],
        blocked=bill["blocked"],posts=POSTS,checked_children=CHILDREN)),flush=True)
    settled = not any(bill[k] for k in ("blocked", "reserved_calls", "unknown", "overrun"))
    return 0 if final["status"] == "COMPLETED" and settled and bill["calls"] == POSTS else 2


if __name__ == "__main__":
    try:
        code = main(sys.argv[1:])
    except BaseException as error:
        trace = error.__traceback__
        locations = []
        while trace:
            locations.append([Path(trace.tb_frame.f_code.co_filename).name, trace.tb_lineno])
            trace = trace.tb_next
        print(json.dumps(dict(error=type(error).__name__,locations=locations)))
        code = 2
    sys.exit(code)