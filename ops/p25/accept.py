"""Run the offline development tests in one process and keep a receipt per test."""
import argparse
import json
import os
from pathlib import Path
import sys
import sysconfig
from uuid import uuid4


ROOT = Path(__file__).resolve().parents[2]


def main():
    if not (sys.flags.isolated and sys.flags.no_site and sys.dont_write_bytecode) or sys.flags.optimize:
        raise SystemExit("use python -I -B -S")
    p = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    p.add_argument("--layer", choices=("unit", "security", "integration", "regression", "e2e"))
    p.add_argument("cases", nargs="*", help="optional pytest node IDs in tests/")
    args = p.parse_args()
    for item in args.cases:
        path = ROOT / item.partition("::")[0]
        if (not item.startswith("tests/test_") or path.parent != ROOT / "tests"
                or path.suffix != ".py" or path.resolve() != path or not path.is_file()):
            p.error("select a test file or node under tests/")
    for key in list(os.environ):
        if key.upper() not in {"PATH", "PATHEXT", "SYSTEMROOT", "SYSTEMDRIVE", "COMSPEC", "WINDIR",
                               "USERPROFILE", "HOME", "APPDATA", "LOCALAPPDATA", "PROGRAMDATA",
                               "NUMBER_OF_PROCESSORS", "PROCESSOR_ARCHITECTURE"}:
            del os.environ[key]
    os.chdir(ROOT)
    work = ROOT / "runs" / ("qa-" + uuid4().hex[:8])
    if work.resolve() != work:
        raise SystemExit("nonlocal output")
    work.mkdir(parents=True, exist_ok=False)
    print(work.relative_to(ROOT), flush=True)
    os.environ.update(TEMP=str(work), TMP=str(work), TMPDIR=str(work), CUDA_VISIBLE_DEVICES="-1",
                      OMP_NUM_THREADS="1", MKL_NUM_THREADS="1", OPENBLAS_NUM_THREADS="1",
                      PYTEST_DISABLE_PLUGIN_AUTOLOAD="1", HF_HUB_OFFLINE="1", GIT_TERMINAL_PROMPT="0")

    def offline(event, params):
        if event in ("socket.connect", "socket.getaddrinfo", "socket.sendto"):
            raise PermissionError("offline suite")
        if event == "open" and isinstance(params[0], (str, bytes)):
            path = Path(os.fsdecode(params[0]))
            if path.name.lower() == ".env" and not path.resolve().is_relative_to(work):
                raise PermissionError("private configuration")

    sys.addaudithook(offline)
    sys.path[:0] = [str(ROOT / "src"), str(ROOT), sysconfig.get_path("purelib")]
    import pytest

    class Receipts:
        def pytest_runtest_logreport(self, report):
            # Keep just test identity and outcome. A complete pass requires teardown too.
            out.write(json.dumps([report.nodeid, report.when, report.outcome]) + "\n")

    options = ["-q", "--tb=short", "-p", "no:cacheprovider", "--basetemp", str(work / "t"),
               "--junitxml", str(work / "results.xml")]
    if args.layer:
        options.extend(["-m", args.layer])
    # A single line-buffered handle avoids Windows sharing conflicts between events.
    with (work / "events.jsonl").open("x", buffering=1, encoding="utf8") as out:
        return pytest.main([*options, *(args.cases or ["tests"])], plugins=[Receipts()])


if __name__ == "__main__":
    raise SystemExit(main())
