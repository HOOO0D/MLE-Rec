"""Verify RC bytes or materialize a separate source tree without changing the checkout."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess

ROOT = Path(__file__).resolve().parents[1]
INDEX = Path("docs/p8/release_candidate.json")


def materialize(output=None):
    index = json.loads((ROOT/INDEX).read_text(encoding="utf-8"))
    if output:
        output.mkdir(parents=True, exist_ok=False)
    for name, sha in index["files"].items():
        source = (ROOT/name).resolve()
        if not source.is_relative_to(ROOT) or source.relative_to(ROOT).as_posix() != name:
            raise ValueError("invalid release path")
        data = source.read_bytes()
        if hashlib.sha256(data).hexdigest() != sha:
            if not output or name not in index["from_base"]:
                raise ValueError(f"release mismatch: {name}")
            data = subprocess.check_output(["git", "show", index["base_commit"]+":"+name], cwd=ROOT)
            if hashlib.sha256(data).hexdigest() != sha:
                raise ValueError(f"base mismatch: {name}")
            print("Using verified base blob for", name)
        if output:
            dest = output/name
            dest.parent.mkdir(exist_ok=True, parents=True)
            with dest.open("xb") as stream:
                stream.write(data)
    if output:
        (output/INDEX).write_bytes((ROOT/INDEX).read_bytes())
    print(index["version"], len(index["files"]), "files verified")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, help="new directory only")
    materialize(parser.parse_args().output)
