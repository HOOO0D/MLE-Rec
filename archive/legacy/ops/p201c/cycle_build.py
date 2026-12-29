"""Bind the LIVE-C design to the pinned evidence candidate. No batch or credential access."""
import hashlib
import json
import os
from pathlib import Path
import runpy
import sys

ROOT = Path(__file__).resolve().parents[2]
BASE = ROOT / "runs/e-3038ebf09d/source"
EVIDENCE = "3038ebf09df38dafcb7e556e2dbea4be9dec502888aa898160d5de4fd3aa3697"
FILES = tuple(f"src/mle_rec/{name}.py" for name in
              "learned deepseek egress harness live_cycle live_protocol research_trace paired_cycle v15_report".split())
FILES += ("tests/test_p201_cycle.py", "tests/test_p201_provider.py", "tests/test_p201_runtime.py")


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
    app.SOURCE, app.CANDIDATE = BASE, EVIDENCE
    os.chdir(BASE)
    app.verify_source()
    rc = runpy.run_path(str(BASE / "acceptance/p201_rc.py"))
    validator = rc["validator"]()
    data = rc["snapshot"](validator, BASE, flat=True)
    for file in FILES:
        path = ROOT / "p201cv2" / file
        check(path.resolve() == path)
        data[file] = path.read_bytes()
    raw = validator["_encode"](rc["describe"](validator, data))
    old = json.loads((BASE / rc["MANIFEST"]).read_bytes())["files"]
    files = json.loads(raw)["files"]
    check(files.keys() == old.keys() and {k for k in files if files[k] != old[k]} == set(FILES))
    pin = hashlib.sha256(raw).hexdigest()
    SOURCE = ROOT / "runs" / ("cv-" + pin[:10]) / "source"
    check(SOURCE.resolve() == SOURCE)
    if not SOURCE.exists():
        SOURCE.mkdir(parents=True)
        for name, content in data.items():
            validator["_new"](SOURCE / name, content)
        validator["_new"](SOURCE / rc["MANIFEST"], raw)
    check(rc["snapshot"](validator, SOURCE, flat=True) == data)
    app.SOURCE, app.CANDIDATE = SOURCE, pin
    os.chdir(SOURCE)
    app.verify_source()
    sys.path[:0] = [str(SOURCE / "src"), str(SOURCE)]
    return pin


if __name__ == "__main__":
    print(build())
