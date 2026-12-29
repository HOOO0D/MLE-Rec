"""Verify or export the current tree offline, or reconstruct its P25.4 predecessor."""
import argparse
from hashlib import sha256
import io
import json
from pathlib import Path
import sys
import sysconfig
import zipfile


ROOT = Path(__file__).absolute().parents[2]
INDEX = "docs/p25/p257.json"
PIN = "e59d18042f34673ec0c49e861ffe81cf7bd9b52a6324c5b76b9f1d83f6d75e7a"
BUILDER = "ops/p25/release.py"
PREVIOUS = "ops/p25/mainline.py"
ARCHIVE = "docs/p25/p254-originals.zip"


def pinned(root, name, expected):
    p = root / name
    if p != p.resolve() or not p.is_file() or p.stat().st_nlink != 1:
        raise ValueError("invalid input: " + name)
    data = p.read_bytes()
    if sha256(data).hexdigest() != expected:
        raise ValueError("pinned input drift: " + name)
    return data


def verifier(base, inputs):
    # Share the original strict inventory checks. Only execute authenticated verifier code.
    ns = dict(__name__="p254", __file__=str(base / PREVIOUS))
    exec(compile(inputs[PREVIOUS], PREVIOUS, "exec"), ns)
    return ns


def verify(base, detached):
    raw = pinned(base, INDEX, PIN)
    files = json.loads(raw)["files"]
    data = {n: pinned(base, n, h) for n, h in files.items()}
    helpers = verifier(base, data)
    exact = helpers["exact"]
    if detached:
        exact(base, set(files) | {INDEX, BUILDER})
        pinned(base, BUILDER, sha256(Path(__file__).read_bytes()).hexdigest())
    else:
        for prefix in ("src/mle_rec/", "benchmarks/"):
            exact(base / prefix, [n[len(prefix):] for n in files if n.startswith(prefix)])
    entry = "acceptance/p201_rc.py"
    ns = dict(__file__=str(base / entry), __name__="p257_verifier")
    exec(compile(data[entry], entry, "exec"), ns)
    expected = json.loads(data[helpers["OLD"]])
    expected["files"] = files
    helpers["check"](ns["describe"](ns["validator"](), data) == expected, "protocol or environment drift")
    return data | {INDEX: raw, BUILDER: Path(__file__).read_bytes()}


def restore(data):
    helpers = verifier(ROOT, data)
    index, check = helpers["INDEX"], helpers["check"]
    check(sha256(data[index]).hexdigest() == helpers["PIN"], "legacy index drift")
    old = json.loads(data[index])["files"]
    with zipfile.ZipFile(io.BytesIO(data[ARCHIVE])) as archive:
        names = set(archive.namelist())
        check(names <= old.keys() and len(names) == len(archive.infolist()), "invalid historical subset")
        result = {n: archive.read(n) if n in names else data[n] for n in old}
    check(all(sha256(result[n]).hexdigest() == h for n, h in old.items()), "legacy drift")
    return result | {index: data[index], PREVIOUS: data[PREVIOUS]}


def restore_p24b(data):
    previous = restore(data)
    helpers = verifier(ROOT, data)
    old, check = helpers["OLD"], helpers["check"]
    check(sha256(data[old]).hexdigest() == helpers["OLD_PIN"], "P24b index drift")
    files = json.loads(data[old])["files"]
    with zipfile.ZipFile(io.BytesIO(data[helpers["ARCHIVE"]])) as archive:
        names = set(archive.namelist())
        check(names <= files.keys() and len(names) == len(archive.infolist()), "invalid P24b subset")
        result = {n: archive.read(n) if n in names else previous[n] for n in files}
    check(all(sha256(result[n]).hexdigest() == h for n, h in files.items()), "P24b drift")
    result.update({old: data[old], "docs/p201/candidate-a.json": data[old]})
    for n in ("ops/p25/rebuild.py", "ops/p25/dependencies.py", "docs/p25/imports.json"):
        result[n] = data[n]
    return result


def main():
    if not (sys.flags.isolated and sys.flags.no_site and sys.dont_write_bytecode):
        raise ValueError("use -I -B -S")
    sys.path.append(sysconfig.get_path("purelib"))
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--verify", type=Path)
    mode.add_argument("--output", type=Path)
    mode.add_argument("--legacy", type=Path, help="new P25.4 tree")
    mode.add_argument("--p24b", type=Path, help="new P24b tree with its verifier")
    args = parser.parse_args()
    path = (args.verify or args.output or args.legacy or args.p24b or ROOT).absolute()
    if path.resolve() != path or not path.is_relative_to(ROOT):
        raise ValueError("choose a workspace path")
    data = verify(path if args.verify else ROOT, bool(args.verify))
    helpers = verifier(ROOT, data)
    if args.p24b:
        data = restore_p24b(data)
    elif args.legacy:
        data = restore(data)
    if args.output or args.legacy or args.p24b:
        path.mkdir(parents=True, exist_ok=False)
        for name, raw in data.items():
            dest = path / name
            dest.parent.mkdir(parents=True, exist_ok=True)
            with dest.open("xb") as stream:
                stream.write(raw)
        if args.p24b:
            helpers["exact"](path, data)
            for name, raw in data.items():
                pinned(path, name, sha256(raw).hexdigest())
        elif args.legacy:
            verifier(path, data)["verify"](path, True)
        else:
            verify(path, True)
    if args.p24b:
        print("P24b restored", len(data), helpers["OLD_PIN"])
    else:
        print("P25.4 restored" if args.legacy else "P25.7 verified", len(data),
              helpers["PIN"] if args.legacy else PIN)


if __name__ == "__main__":
    main()
