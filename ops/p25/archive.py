"""Validate the P25.8 archive and reassemble a pre-consolidation offline source tree."""
import argparse
import csv
from hashlib import sha256
import io
import json
from pathlib import Path
import stat
import sys
import zipfile


ROOT = Path(__file__).absolute().parents[2]
ARCHIVE = ROOT / "archive"
PIN = "31cf0086a39a293d0398e84941feb0d5739fe09ea29658b13f139236577026be"
BASE = "559cff67e01071268313e7bca62d223f5677dc937d707a10c289b571b76916f3"
INVENTORY = "c88c9f4d4b0c442d01b8beabead72c8e204e487d664d1ac861b3f315f5e12685"


def check(condition, message):
    if not condition:
        raise ValueError(message)


def local(path):
    check(path.is_relative_to(ROOT) and path.resolve() == path, "nonlocal path")
    info = path.lstat()
    check(not getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT,
          "unexpected reparse point")
    return info


def pinned(path, expected, *, normalize=False):
    info = local(path)
    check(stat.S_ISREG(info.st_mode) and info.st_nlink == 1, "invalid file")
    raw = path.read_bytes()
    if normalize:
        raw = raw.replace(b"\r\n", b"\n")
    check(sha256(raw).hexdigest() == expected, "file drift: " + path.name)
    return raw


def exact(folder, files):
    allowed = {folder / n for n in files}
    dirs = {p for f in allowed for p in f.parents if p.is_relative_to(folder)}
    stack = [folder]
    while stack:
        parent = stack.pop()
        check(stat.S_ISDIR(local(parent).st_mode), "expected a directory")
        for path in parent.iterdir():
            check(path in allowed or path in dirs, "unlisted entry: " + path.name)
            if path in dirs:
                stack.append(path)


def load():
    manifest = json.loads(pinned(ARCHIVE / "manifest.json", PIN))
    files = manifest["files"]
    legacy = ARCHIVE / "legacy"
    exact(legacy, files)
    data = {n: pinned(legacy / n, h) for n, h in files.items()}
    raw = pinned(ROOT / "docs/p25/inventory.csv", INVENTORY, normalize=True)
    old = {r["path"]: r["sha256"] for r in csv.DictReader(raw.decode("utf-8-sig").splitlines())
           if r["path"] != ".env.example"}
    check(files.items() <= old.items(), "source map drift")
    with zipfile.ZipFile(io.BytesIO(pinned(ARCHIVE / "base.zip", BASE))) as z:
        names = z.namelist()
        check(len(names) == len(set(names)) and set(names) == old.keys() - files.keys(),
              "historical base inventory drift")
        for name in names:
            blob = z.read(name)
            check(sha256(blob).hexdigest() == old[name], "historical base drift")
            data[name] = blob
    return data, old, len(files)


def main():
    check(sys.flags.isolated and sys.flags.no_site and sys.dont_write_bytecode, "use -I -B -S")
    p = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    mode = p.add_mutually_exclusive_group()
    mode.add_argument("--restore", type=Path, help="new directory directly under runs")
    mode.add_argument("--verify", type=Path, help="exact restored inventory")
    args = p.parse_args()
    data, old, moved = load()
    if args.restore or args.verify:
        root = ROOT / "runs"
        dest = (args.restore or args.verify).absolute()
        check(dest.parent == root and dest.name not in ("", ".", "..")
              and dest.resolve() == dest, "choose a direct child of runs")
        if args.restore:
            root.mkdir(exist_ok=True)
            local(root)
            dest.mkdir(exist_ok=False)
            for name, raw in data.items():
                file = dest / name
                check(file.is_relative_to(dest) and file.resolve() == file, "invalid restore path")
                file.parent.mkdir(parents=True, exist_ok=True)
                with file.open("xb") as stream:
                    stream.write(raw)
        exact(dest, old)
        for name, h in old.items():
            pinned(dest / name, h)
    print("Verified", moved, "archived inputs and", len(old), "historical source files", PIN)


if __name__ == "__main__":
    main()
