"""P25.4 offline verification and independent export. Never import the application."""
import argparse
from hashlib import sha256
import io
import json
from pathlib import Path
import stat
import sys
import sysconfig
import zipfile

ROOT = Path(__file__).absolute().parents[2]
INDEX = "docs/p25/p254.json"
PIN = "80fcf6402cac39168a60c50d2a2566e044046acde9b37eb5894983505f71472c"
OLD = "docs/p25/p24b.json"
OLD_PIN = "0392384ea6bd3832b3e3dc9485bc068b46e8823f7217a54a15635b6b3bcdabba"
ARCHIVE = "docs/p25/p24b-originals.zip"


def check(ok, message):
    if not ok:
        raise ValueError(message)


def read(base, name, expected):
    path = base / name
    check(path.is_relative_to(base) and path.resolve() == path, "non-local input")
    info = path.lstat()
    check(stat.S_ISREG(info.st_mode) and info.st_nlink == 1, "invalid input")
    data = path.read_bytes()
    check(sha256(data).hexdigest() == expected, "pinned input drift: " + name)
    return data


def exact(directory, expected):
    """Inspect names only, reject unknown directories before descending."""
    allowed = {directory / name for name in expected}
    parents = {p for file in allowed for p in file.parents if p.is_relative_to(directory)}
    todo = [directory]
    while todo:
        for p in todo.pop().iterdir():
            check(p.resolve() == p and (p in parents or p in allowed), "unexpected entry: " + p.name)
            if p in parents:
                check(p.is_dir(), "expected directory")
                todo.append(p)


def legacy_inputs():
    """Recover the old file set without mixing changed source into a historical release."""
    old = json.loads(read(ROOT, OLD, OLD_PIN))["files"]
    archive = read(ROOT, ARCHIVE, json.loads(read(ROOT, INDEX, PIN))["tools"][ARCHIVE])
    with zipfile.ZipFile(io.BytesIO(archive)) as z:
        names = set(z.namelist())
        check(names <= old.keys() and len(names) == len(z.infolist()), "invalid historical subset")
        data = {n: z.read(n) if n in names else read(ROOT, n, h) for n, h in old.items()}
    check(all(sha256(data[n]).hexdigest() == h for n, h in old.items()), "historical file drift")
    return data


def verify(base, detached):
    raw = read(base, INDEX, PIN)
    manifest = json.loads(raw)
    files = manifest["files"]
    if detached:
        exact(base, set(files) | {INDEX, "ops/p25/mainline.py"})
        check((base / "ops/p25/mainline.py").read_bytes() == Path(__file__).read_bytes(), "builder drift")
    else:
        prefix = "src/mle_rec/"
        exact(base / prefix, [n[len(prefix):] for n in files if n.startswith(prefix)])
    data = {n: read(base, n, h) for n, h in files.items()}
    # Reuse the authenticated P7 anchors, dependency checks and frozen protocol constants.
    entry = "acceptance/p201_rc.py"
    ns = dict(__file__=str(base / entry), __name__="p254_verifier")
    exec(compile(data[entry], entry, "exec"), ns)
    v = ns["validator"]()
    expected = json.loads(read(ROOT, OLD, OLD_PIN))
    expected["files"] = files
    check(ns["describe"](v, data) == expected, "protocol or environment drift")
    return data | {INDEX: raw, "ops/p25/mainline.py": Path(__file__).read_bytes()}


def main():
    check(sys.flags.isolated and sys.flags.no_site and sys.dont_write_bytecode, "use -I -B -S")
    sys.path.append(sysconfig.get_path("purelib"))
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--verify", type=Path, help="exact exported tree")
    mode.add_argument("--output", type=Path, help="new P25.4 tree")
    mode.add_argument("--legacy", type=Path, help="new P24b tree including historical verifier inputs")
    args = parser.parse_args()
    path = args.output or args.verify or args.legacy
    if path:
        path = path.absolute()
        check(path.resolve() == path and path.is_relative_to(ROOT) and (args.verify or path != ROOT),
              "choose a separate workspace path")
    if args.legacy:
        data = legacy_inputs()
        data[OLD] = read(ROOT, OLD, OLD_PIN)
        data["docs/p201/candidate-a.json"] = data[OLD]
        for name in ("ops/p25/rebuild.py", "ops/p25/dependencies.py", "docs/p25/imports.json"):
            data[name] = read(ROOT, name, json.loads(read(ROOT, INDEX, PIN))["tools"][name])
    else:
        data = verify(path if args.verify else ROOT, bool(args.verify))
    if args.output or args.legacy:
        path.mkdir(parents=True, exist_ok=False)
        for name, raw in data.items():
            dest = path / name
            dest.parent.mkdir(parents=True, exist_ok=True)
            with dest.open("xb") as stream:
                stream.write(raw)
        exact(path, data)
        if args.legacy:
            for name, raw in data.items():
                read(path, name, sha256(raw).hexdigest())
        else:
            verify(path, True)
    print("P24b restored" if args.legacy else "P25.4 verified", len(data), OLD_PIN if args.legacy else PIN)


if __name__ == "__main__":
    main()
