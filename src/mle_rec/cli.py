from __future__ import annotations

import argparse
import json
import os
import re
import sqlite3
import sys
from contextlib import closing
from pathlib import Path

from filelock import FileLock

from .agent import OpenAICompatible
from .harness import Harness
from .llm import load_settings_file, settings
from .memory import Memory
from .reporting import export
from .schemas import TaskSpec, dump, require
from .storage import Store
from .study import validate


def knowledge_command(args) -> int:
    root = args.root.resolve()
    # 执行具体指令
    require((root / "knowledge.sqlite3").is_file(), "run a baseline in this root first")
    # sqlite3.connect(":memory:")是内存数据库（存于内存），链接关闭就会数据消失
    with FileLock(root / ".runner.lock", timeout=0), closing(sqlite3.connect(":memory:")) as db:
        memory = Memory(root, db)
        library = memory.skills
        cmd = args.command
        if cmd == "skills":
            # 列举相关Skill
            result = library.list(status=args.status)
        elif cmd == "episode":
            # 查看单次实验记录
            result = memory.episode(args.experiment_id)
        elif cmd == "study":
            # 查看研究报告
            row = db.execute("SELECT report FROM mem.studies WHERE id=?", (args.study_id,)).fetchone()
            require(row, "unknown study")
            result = json.loads(row[0])
        elif cmd == "recall":
            # 检索
            require(re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_-]*", args.campaign_id), "invalid id")
            store = Store(root / args.campaign_id)
            try:
                t, state = store.load()
                result = memory.retrieve(t, state, args.query)
            finally:
                store.db.close()
        elif cmd == "validate-skill":
            # 验证skill
            result = validate(root, memory, args.skill_id, args.version, TaskSpec.load(args.config))
        else:
            op = {"activate": library.activate, "organize": library.organize,
                  "counter": library.counter, "revise": library.revise,
                  "deprecate": library.deprecate}[cmd]
            with db:
                result = op(args.skill_id, args.version, *([args.value] if hasattr(args, "value") else []))
        print(dump(result))
        return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Serial validation-only AutoResearch")
    parser.add_argument("--root", type=Path, default=Path("runs"))
    parser.add_argument("--env-file", type=Path, help="explicit local MLE_REC_ settings file")
    commands = parser.add_subparsers(dest="command", required=True)
    check = commands.add_parser("llm-check", help="validate provider configuration offline")
    check.add_argument("--live", action="store_true",
                       help="send one billable JSON probe with no campaign data")
    commands.add_parser("init").add_argument("config", type=Path)
    commands.add_parser("skills").add_argument("--status")
    commands.add_parser("episode").add_argument("experiment_id")
    commands.add_parser("study").add_argument("study_id")
    recall = commands.add_parser("recall")
    recall.add_argument("campaign_id")
    recall.add_argument("query")
    actions = ("validate-skill", "activate", "organize", "deprecate", "counter", "revise")
    for action in actions:
        command = commands.add_parser(action)
        command.add_argument("skill_id")
        command.add_argument("version", type=int)
        if action == "validate-skill":
            command.add_argument("config", type=Path)
        if action in ("counter", "revise"):
            command.add_argument("value", help="experiment ID or new procedure")
    for name in ("baseline", "step", "run", "pause", "resume", "champion", "history", "report",
                 "status"):
        p = commands.add_parser(name)
        p.add_argument("campaign_id")
        if name == "run":
            p.add_argument("-n", "--count", type=int, required=True)
    args = parser.parse_args()
    cmd = args.command
    if args.env_file:
        load_settings_file(args.env_file)
    if cmd == "llm-check":
        if args.live:
            provider = OpenAICompatible()
            provider.complete("check", {})
            print(dump(dict(requests=1, **provider.receipt)))
        else:
            print(dump(dict(status="CONFIG_OK", requests=0, **settings())))
        return 0
    if cmd in (*actions, "skills", "episode", "study", "recall"):
        return knowledge_command(args)
    if cmd == "init":
        # 初始化Harness和任务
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
        message = str(exc)
        # API Key 检测
        key = os.getenv("MLE_REC_API_KEY")
        if key and key in message:
            message = "error details withheld (credential detected)"
        print(f"{type(exc).__name__}: {message}", file=sys.stderr)
        return 1
