"""Verified bootstrap for the MLE-Rec experiment entry."""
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
BUILDER = "9bc1b7e23e9d0d1295460865d103fb941ab531b0649f4c8ff58d0547696d9dd0"


class DemoError(ValueError):
    """Safe local diagnostics only."""


def require(ok, message):
    if not ok:
        raise DemoError(message)


_guard = None


def offline(event, args):
    if _guard is not None:
        return _guard(event, args)
    if event in ("socket.connect", "socket.getaddrinfo", "socket.sendto"):
        raise PermissionError("network disabled")
    if event == "open" and isinstance(args[0], (str, bytes)):
        if Path(os.fsdecode(args[0])).name.lower().startswith(".env"):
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
    profiles = tuple(sorted(Path(n).stem for n in files
                            if re.fullmatch(r"configs/experiments/[a-z][a-z0-9_]{0,47}\.yaml", n)))
    return release, files, dict(core=release["PIN"], files=len(files), python=sys.version.split()[0],
                dependencies=versions, profiles=profiles, transport="simulated", device="cpu")


def location(name, live=False):
    require(re.fullmatch("[a-z0-9][a-z0-9_-]{0,23}", name), "invalid run name")
    folder = ROOT / "runs" / (("live-" if live else "demo-") + name)
    require(folder.resolve() == folder, "nonlocal run")
    return folder


def main():
    global _guard
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    try:
        inherited = {key.upper() for key in os.environ}
        release, files, info = prepare()
        # Both bootstrap components are part of the verified inventory. No application
        # imports before the exact source tree and transport have been selected.
        cli = runpy.run_path(str(ROOT / "src/mle_rec/experiment/cli.py"))
        args = cli["parse"](parser, info["profiles"])
        folder = location(args.name, args.live) if hasattr(args, "name") else None
        source = ROOT
        credentials = None
        if args.live and folder:
            source = folder / "source"
            require(source.resolve() == source, "invalid live source")
            if args.command == "freeze":
                require(not (folder / "batch").exists(), "use a fresh name for a new batch")
                if not source.exists():
                    cli["stage"](folder, files)
            release["verify"](source, True)
            if args.command in ("run", "resume", "baseline"):
                require(ROOT == Path(r"E:\AI\MLE-Rec") and
                        Path(sys.executable) == Path(r"E:\AI\envs\torch-learning\python.exe"),
                        "unapproved controller environment")
                credentials = runpy.run_path(str(ROOT / "ops/p201c/credentials.py"))
                require(not inherited.intersection(credentials["LEGACY"] | credentials["SERVICE"] |
                                                   {credentials["KEY"]}), "conflicting service environment")
                sys.addaudithook(credentials["protect_children"])
        sys.path[:0] = [str(source / "src"), str(source)]
        from mle_rec.experiment import launch
        require(Path(launch.__file__).resolve() == source / "src/mle_rec/experiment/launch.py",
                "unexpected execution source")
        if credentials:
            from mle_rec.experiment.transport_guard import LiveGuard
            _guard = LiveGuard(ROOT)
        result = launch.execute(args, source, folder, info, credentials, _guard)
    except subprocess.SubprocessError:
        parser.error("local subprocess failed")
    except FileExistsError:
        parser.error("output exists, use a fresh name or inspect the existing run")
    except Exception as exc:
        # Never print arbitrary exception text, arguments or paths from the live boundary.
        parser.error(str(exc) if isinstance(exc, DemoError) else
                     f"operation refused ({type(exc).__name__}), check inputs, authorization and run state")
    print(json.dumps(result, ensure_ascii=True, allow_nan=False, indent=2))


if __name__ == "__main__":
    main()
