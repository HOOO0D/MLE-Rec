"""One offline front door for the MLE-Rec development checkout."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import runpy
import shutil
import subprocess
import sys
import sysconfig


ROOT = Path(__file__).resolve().parent
CELL = "LIVE-C_17"
BUILDER = "46222fa1113d03cc227b7090f2b7d6b190e0d719f15d1cc3411f1d6609664d47"
PROFILES = ("no_memory", "passive_memory", "related_memory", "active_memory", "memory_with_skill", "skill_review", "intent_review")


class DemoError(ValueError):
    """Safe local diagnostics only."""


def require(ok, message):
    if not ok:
        raise DemoError(message)


def offline(event, args):
    if event in ("socket.connect", "socket.getaddrinfo", "socket.sendto"):
        raise PermissionError("network disabled")
    if event == "open" and isinstance(args[0], (str, bytes)):
        if Path(os.fsdecode(args[0])).name.lower() == ".env":
            raise PermissionError("credential files disabled")


def prepare():
    require(sys.flags.isolated and sys.flags.no_site and sys.dont_write_bytecode
            and not sys.flags.optimize, "use python -I -B -S experiment.py")
    # Do not pass inherited service credentials to the verifier, Git or workers.
    allowed = {"SYSTEMROOT", "WINDIR", "PATH", "PATHEXT", "COMSPEC", "TEMP", "TMP",
               "TMPDIR", "USERPROFILE", "HOME", "HOMEDRIVE", "HOMEPATH", "LOCALAPPDATA",
               "APPDATA", "PROGRAMDATA", "SYSTEMDRIVE", "NUMBER_OF_PROCESSORS", "PROCESSOR_ARCHITECTURE"}
    for name in list(os.environ):
        if name.upper() not in allowed:
            del os.environ[name]
    os.environ.update(CUDA_VISIBLE_DEVICES="-1", OMP_NUM_THREADS="1", OPENBLAS_NUM_THREADS="1",
                      MKL_NUM_THREADS="1", HF_HUB_OFFLINE="1", GIT_TERMINAL_PROMPT="0",
                      GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1")
    sys.addaudithook(offline)
    sys.path.append(sysconfig.get_path("purelib"))
    from importlib.metadata import version
    versions = {p: version(p) for p in ("torch", "numpy", "PyYAML", "filelock", "pytest")}
    require(shutil.which("git"), "Git is required")
    builder = ROOT / "ops/p25/release.py"
    require(builder.resolve() == builder and hashlib.sha256(builder.read_bytes()).hexdigest() == BUILDER,
            "unexpected verifier")
    release = runpy.run_path(str(builder))
    files = release["verify"](ROOT, False)
    sys.path[:0] = [str(ROOT / "src"), str(ROOT)]
    return dict(core=release["PIN"], files=len(files), python=sys.version.split()[0],
                dependencies=versions, profiles=PROFILES, transport="simulated", device="cpu")


def config_path(name):
    require(re.fullmatch("[a-z][a-z0-9_]{0,47}", name), "invalid profile name")
    return ROOT / "configs/experiments" / (name + ".yaml")


def location(name):
    require(re.fullmatch("[a-z0-9][a-z0-9_-]{0,23}", name), "invalid demo name")
    folder = ROOT / "runs" / ("demo-" + name)
    require(folder.resolve() == folder, "nonlocal run")
    return folder


def freeze(folder, profile):
    from argparse import Namespace
    from acceptance.p17_sampler import fixture
    from mle_rec.experiment.config import apply
    from mle_rec.v15 import freeze_batch

    public = folder / "public"
    args = Namespace(root=folder / "batch", task=public / "task.json", commitment=public / "commitment.json",
                     experiment=config_path(profile), live=False, simulate=True, protocol=None, unit=None,
                     research_space=None, memory_condition=None)
    apply(args)
    folder.mkdir(parents=True, exist_ok=False)
    fixture(folder)
    return freeze_batch(args)


def load_demo(folder):
    from mle_rec.study_runner import load, read

    batch = folder / "batch"
    for path in (batch / "batch.json", batch / "freeze.json", batch / "experiment.lock.json",
                 folder / "public/task.json", folder / "public/commitment.json"):
        require(path.resolve() == path and path.is_file() and path.stat().st_nlink == 1, "invalid demo input")
    raw = read(batch / "batch.json")
    task = raw["task"]
    require(raw["live"] is False and raw["runtime"]["live"] is False and "experiment" in raw
            and raw["runtime"]["unit"] == "LIVE-C" and task["dataset_name"] == "synthetic"
            and task["provider"] == "offline_reply", "only synthetic LIVE-C demos are supported")
    for field, name in (("dataset_path", "train"), ("validation_path", "search"), ("confirmation_path", "confirm")):
        path = folder / "public" / (name + ".tsv")
        require(task[field] == str(path) and path.resolve() == path, "foreign demo split")
    spec, _ = load(batch)
    return spec


def transport(spec):
    # Reuse the versioned provider fixtures; no policy or response repair in this launcher.
    fixtures = runpy.run_path(str(ROOT / "tests/test_p201_runtime.py"))
    mode = spec["experiment"]["memory"]["retrieval"]
    if mode == "staged":
        return fixtures["DesignWire"]("LIVE-C")
    if mode == "off":
        class Abstain(fixtures["Wire"]):
            def decide(self, view):
                require(not view["history_directory"] and "previous" not in view, "history leaked")
                return fixtures["act"]("abstain", "No supported new contrast in the available evidence.", {})
        return Abstain("LIVE-C")
    return fixtures["MemoryWire"](spec["runtime"]["memory_condition"])


def results(folder, *, publish=False):
    from mle_rec import v15_report
    from mle_rec.skills import digest
    from mle_rec.study_runner import history, read

    batch = folder / "batch"
    spec = load_demo(folder)
    report = folder / "report/development.json"
    require(report.resolve() == report and (batch / "sealed.json").is_file(), "expected a sealed demo")
    if publish:
        v15_report.report(batch, report.parent)
        verified = read(report)
    else:
        verified = v15_report.development(batch, digest(read(batch / "sealed.json")))
    campaign, = verified["campaigns"]
    bill = campaign["budget"]
    require(campaign["synthetic"] and not bill["live"] and not bill["blocked"], "invalid settlement")
    require(report.is_file() and report.stat().st_nlink == 1 and digest(read(report)) == digest(verified),
            "saved report differs from the sealed study")
    rounds = []
    for row in history(batch / "arms" / CELL / CELL):
        steps = row.get("actions", [])
        rounds.append(dict(round=row["iteration"], parent=row["parent_iteration"],
                           variable=(row.get("change") or {}).get("variable"),
                           action=steps[-1]["name"] if steps else None,
                           measured_seeds=len(row["trials"]), search=row.get("primary_metric"),
                           delta=row.get("delta"), decision=row["promotion_status"],
                           failure=row.get("failure_type")))
    return dict(status=campaign["status"], profile=spec["experiment"]["experiment"]["name"],
                synthetic=True, calls_simulated=bill["calls"], real_requests=0, actual_cny=0,
                baseline=campaign["baseline"], best=campaign["best"], gain=campaign["gain"],
                measured=campaign["measured"], abstentions=campaign["abstentions"],
                skill_decision=campaign.get("study_decision"), rounds=rounds,
                report=report.relative_to(ROOT).as_posix())


def execute(args):
    info = prepare()
    if args.command == "check":
        return info
    if args.command == "plan":
        from mle_rec.experiment.config import read_config
        from mle_rec.skills import digest
        cfg = read_config(config_path(args.experiment))
        return dict(experiment=cfg, experiment_sha256=digest(cfg))
    from mle_rec import deepseek
    from mle_rec.study_runner import checkpoint, run_cell, seal

    folder = location(args.name)
    if args.command == "results":
        return results(folder)
    batch = folder / "batch"
    if args.command == "status":
        from mle_rec.live_budget import summary
        load_demo(folder)
        bill = summary(batch)
        require("main" in bill["roles"], "no baseline checkpoint")
        state = checkpoint(batch / "arms" / CELL / CELL)
        return dict(status=state["status"], synthetic=True, iterations=state["iterations"],
                    calls_simulated=bill["calls"], real_requests=0, actual_cny=0,
                    sealed=(batch / "sealed.json").is_file(), blocked=bill["blocked"],
                    remaining=bill["roles"]["main"]["remaining"])
    if args.command == "run":
        print("Freezing synthetic CPU demo...", file=sys.stderr, flush=True)
        freeze(folder, args.experiment)
        print("Training baseline and evaluating development splits...", file=sys.stderr, flush=True)

        def reject_model(_):
            raise DemoError("unexpected request during baseline")

        with deepseek.simulated(reject_model):
            state = run_cell(batch, CELL, baseline_only=True, simulate=True)
        require(state["status"] == "READY" and state["calls"] == 0, "baseline not ready")
        if args.baseline_only:
            return dict(status="READY", synthetic=True, calls_simulated=0, real_requests=0,
                        actual_cny=0, name=args.name)
    spec = load_demo(folder)
    state = checkpoint(batch / "arms" / CELL / CELL)
    require(state["status"] == "READY" and state["calls"] == state["iterations"] == 0
            and not (batch / "sealed.json").exists(), "only an untouched baseline can continue")
    print("Running scripted model responses, real CPU training and independent evaluation...",
          file=sys.stderr, flush=True)
    wire = transport(spec)
    with deepseek.simulated(wire):
        state = run_cell(batch, CELL, simulate=True, resume=True)
    require(state["status"] == "COMPLETED" and state["calls"] == len(wire.calls),
            "study incomplete, preserve the run for inspection")
    seal(batch)
    return results(folder, publish=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    commands = parser.add_subparsers(dest="command", required=True)
    for name, help_text in (("check", "check signed core, dependencies and Git"),
                            ("plan", "validate a configuration and show the effective limits"),
                            ("run", "run a new synthetic LIVE-C study with offline responses"),
                            ("continue", "continue a baseline with zero previous decisions"),
                            ("status", "check the real remaining demo budget and seal status"),
                            ("results", "verify the seal and display an existing demo report")):
        p = commands.add_parser(name, help=help_text, allow_abbrev=False)
        if name in ("run", "plan"):
            p.add_argument("--experiment", default="memory_with_skill",
                           help="YAML stem in configs/experiments, default memory_with_skill")
        if name in ("run", "continue", "status", "results"):
            p.add_argument("--name", required=True, help="run ID under runs/demo-<name>")
        if name == "run":
            p.add_argument("--baseline-only", action="store_true", help="stop before any simulated decisions")
    args = parser.parse_args()
    try:
        result = execute(args)
    except subprocess.SubprocessError:
        parser.error("local subprocess failed, check Git and available memory before inspecting the run")
    except FileExistsError:
        parser.error("output exists, use a fresh --name or inspect the existing run")
    except (ValueError, OSError, ImportError, KeyError, TypeError, RuntimeError, AssertionError) as e:
        # Untrusted configuration values, file contents and transport details stay local.
        reason = str(e) if isinstance(e, DemoError) else type(e).__name__
        parser.error(f"{args.command} failed ({reason}). Check the profile, core and run state.")
    print(json.dumps(result, ensure_ascii=True, allow_nan=False, indent=2))


if __name__ == "__main__":
    main()
