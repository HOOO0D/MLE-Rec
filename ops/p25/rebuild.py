"""Verify the consolidated P24b source or materialize a new isolated, offline copy."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import stat
import sys

ROOT = Path(__file__).absolute().parents[2]
PIN = "0392384ea6bd3832b3e3dc9485bc068b46e8823f7217a54a15635b6b3bcdabba"
INDEX = "docs/p25/p24b.json"
ENTRY = "acceptance/p201_rc.py"


def check(ok, message):
    if not ok:
        raise ValueError(message)


def pinned(name, digest):
    path = ROOT / name
    check(path.resolve() == path and path.is_relative_to(ROOT), "non-local input")
    info = path.lstat()
    check(stat.S_ISREG(info.st_mode) and info.st_nlink == 1, "expected ordinary file")
    raw = path.read_bytes()
    check(sha256(raw).hexdigest() == digest, "pinned input drift: " + name)
    return raw


def rebuild(output=None):
    check(sys.flags.isolated and sys.flags.no_site and sys.dont_write_bytecode,
          "run with -I -B -S")
    raw = pinned(INDEX, PIN)
    files = json.loads(raw)["files"]
    # Read only the authenticated inventory. Legacy tests and local modules remain outside it.
    data = {name: pinned(name, digest) for name, digest in files.items()}
    path = ROOT / ENTRY
    ns = dict(__name__="p24_verifier", __file__=str(path))
    exec(compile(data[ENTRY], str(path), "exec"), ns)
    v = ns["validator"]()
    check(v["_encode"](ns["describe"](v, data)) == raw, "candidate or environment drift")
    if output is not None:
        dest = v["_local"](output)
        check(dest.is_relative_to(ROOT) and dest != ROOT, "output must be inside this workspace")
        dest.mkdir(parents=True, exist_ok=False)
        for name, buf in data.items():
            v["_new"](dest / name, buf)
        check(ns["snapshot"](v, dest, flat=True) == data, "independent snapshot drift")
        v["_new"](dest / ns["MANIFEST"], raw)
        check((dest / ns["MANIFEST"]).read_bytes() == raw, "publication drift")
    print("P24b verified", len(data), PIN)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--output", type=Path, help="new destination, never overwrite an existing tree")
    args = parser.parse_args()
    if sys.flags.isolated and sys.flags.no_site:
        import sysconfig
        sys.path.append(sysconfig.get_path("purelib"))
    rebuild(args.output)
