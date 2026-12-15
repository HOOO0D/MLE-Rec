from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

from .harness import Harness
from .reporting import export
from .schemas import TaskSpec, dump, require
from .storage import Store


def main() -> int:
    parser = argparse.ArgumentParser(description="Serial validation-only AutoResearch")
    parser.add_argument("--root", type=Path, default=Path("runs"))
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("init").add_argument("config", type=Path)
    for name in ("baseline", "step", "run", "pause", "resume", "champion", "history", "report",
                 "status"):
        p = commands.add_parser(name)
        p.add_argument("campaign_id")
        if name == "run":
            p.add_argument("-n", "--count", type=int, required=True)
    args = parser.parse_args()
    cmd = args.command
    if cmd == "init":
        h = Harness.initialize(args.root, TaskSpec.load(args.config))
        print(h.root)
        return 0
    require(re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_-]*", args.campaign_id), "invalid id")
    h = Harness(args.root / args.campaign_id)
    if cmd == "pause":
        h.pause()
        print("Pause requested at phase boundary")
        return 0
    if cmd in ("baseline", "run", "step", "resume"):
        s = h.run("run" if cmd == "step" else cmd, getattr(args, "count", 1))
        print(dump({k: s[k] for k in ("status", "iterations", "champion", "seconds", "calls", "reason")}))
        return int(s["status"] == "FAILED")
    db = Store(h.root)
    try:
        if cmd == "report":
            with h.lock:
                t, s = db.load()
                print(export(h.root, t, s, db.history()))
        else:
            _, s = db.load()
            if cmd == "champion":
                print(dump(None if s["champion"] is None else db.get(s["champion"])))
            elif cmd == "history":
                print(dump(db.history()))
            else:
                print(dump(s))
    finally:
        db.db.close()
    return 0


def entry() -> int:
    try:
        return main()
    except KeyboardInterrupt:
        print("Interrupted. Use resume to reconcile the active job.", file=sys.stderr)
        return 130
    except Exception as exc:
        print(f"{type(exc).__name__}: {exc}", file=sys.stderr)
        return 1
