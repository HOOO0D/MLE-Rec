"""Build the offline P23 from a verified P22.3b snapshot. No batch or credential access."""
import hashlib
import json
import os
from pathlib import Path
import runpy
import sys

ROOT = Path(__file__).resolve().parents[2]
BASE = ROOT / "runs/j22b-3b2ec0f8ba/source"
P22 = "3b2ec0f8ba785c6733e2b0020b69e8f4a921b1e57145f1d36ae77f0875fe6e8b"
ENTRY = "232a69cb3d21551512e047e784d570a1262cc27b8bc63db512a86de49db67aa5"
FILES = ("src/mle_rec/campaign.py",
         "src/mle_rec/live_cycle.py",
         "src/mle_rec/ablation.py",
         "src/mle_rec/context.py",
         "src/mle_rec/actions.py",
         "src/mle_rec/egress.py",
         "src/mle_rec/deepseek.py",
         "study_runner.py",
         "src/mle_rec/live_budget.py",
         "src/mle_rec/live_protocol.py",
         "src/mle_rec/harness.py",
         "src/mle_rec/research_trace.py",
         "tests/test_p201_runtime.py",
         "tests/test_p201_provider.py")


def build():
    global SOURCE
    if not (sys.flags.isolated and sys.flags.no_site and sys.dont_write_bytecode):
        raise RuntimeError("use -I -B -S")
    sys.path.insert(0, str(ROOT / "ops/p201c"))
    sys.path.append(str(Path(sys.executable).parent / "Lib/site-packages"))
    from c2_baseline import offline, check
    import live_a as app
    import credentials
    check(not credentials.ambient_conflict())
    sys.addaudithook(offline)
    os.environ.update(CUDA_VISIBLE_DEVICES="-1", OMP_NUM_THREADS="1", HF_HUB_OFFLINE="1",
                      TRANSFORMERS_OFFLINE="1", GIT_OPTIONAL_LOCKS="0")
    check(BASE.resolve() == BASE)
    app.ENTRY = ENTRY
    app.SOURCE, app.CANDIDATE = BASE, P22
    os.chdir(BASE)
    app.verify_source()
    rc = runpy.run_path(str(BASE / "acceptance/p201_rc.py"))
    check(set(FILES) <= rc["OVERLAY"])
    validator = rc["validator"]()
    data = rc["snapshot"](validator, BASE, flat=True)
    for file in FILES:
        path = ROOT / "p23" / file
        check(path.resolve() == path)
        data[file] = path.read_bytes()
    raw = validator["_encode"](rc["describe"](validator, data))
    old = json.loads((BASE / rc["MANIFEST"]).read_bytes())["files"]
    files = json.loads(raw)["files"]
    check(files.keys() == old.keys() and {k for k in files if files[k] != old[k]} == set(FILES))
    pin = hashlib.sha256(raw).hexdigest()
    SOURCE = ROOT / "runs" / ("p23-" + pin[:10]) / "source"
    check(SOURCE.resolve() == SOURCE)
    if not SOURCE.exists():
        SOURCE.mkdir(parents=True)
        for name, content in data.items():
            validator["_new"](SOURCE / name, content)
        validator["_new"](SOURCE / rc["MANIFEST"], raw)
    check(rc["snapshot"](validator, SOURCE, flat=True) == data)
    app.ENTRY = ENTRY
    app.SOURCE, app.CANDIDATE = SOURCE, pin
    os.chdir(SOURCE)
    app.verify_source()
    sys.path[:0] = [str(SOURCE / "src"), str(SOURCE)]
    return pin


if __name__ == "__main__":
    print(build())
