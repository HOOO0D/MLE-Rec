"""Process boundary for trusted numeric jobs. Not a sandbox for arbitrary code."""
from __future__ import annotations

import os
from pathlib import Path
import sys


VERSION = "python-audit-v1"


def environment(directory: Path, config: dict) -> dict[str, str]:
    """Construct from scratch, never inspect the ambient environment as a mapping."""
    home = directory.resolve() / ".worker"
    home.mkdir(mode=0o700, exist_ok=True)
    if home.resolve() != home:
        raise ValueError("invalid worker directory")
    path = str(home)
    env = dict(HOME=path, USERPROFILE=path, LOCALAPPDATA=path, APPDATA=path,
               TMPDIR=path, TMP=path, TEMP=path, HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1",
               PATH=os.defpath, CUDA_VISIBLE_DEVICES="-1")
    if os.name == "nt":
        root = Path(os.environ["SYSTEMROOT"])
        paths = [Path(sys.executable).parent, Path(sys.prefix)/"DLLs", Path(sys.prefix)/"Library/bin",
                 root/"System32", root]
        env.update(SYSTEMROOT=str(root), WINDIR=str(root), SYSTEMDRIVE=root.drive,
                   PATH=os.pathsep.join(map(str, paths)))
    # Only legacy, explicitly CUDA-configured jobs can see the assigned devices.
    if str(config.get("device", "")).split(":")[0] == "cuda":
        env.pop("CUDA_VISIBLE_DEVICES")
        devices = os.environ.get("CUDA_VISIBLE_DEVICES")
        if devices is not None:
            env["CUDA_VISIBLE_DEVICES"] = devices
    return env


def runtime():
    """-I -S: add the interpreter's package directories, not .pth or site hooks."""
    if sys.flags.no_site:
        import site
        prefix = Path(sys.executable).parent.parent
        if (prefix / "pyvenv.cfg").is_file():
            # With -S on Python <=3.13, sys.prefix can still refer to the base Python.
            sys.prefix = sys.exec_prefix = str(prefix)
        else:
            prefix = Path(sys.prefix)
        for directory in site.getsitepackages([str(prefix)]):
            if directory not in sys.path:
                sys.path.append(directory)


_PROCESS = {"subprocess.Popen", "os.system", "os.exec", "os.fork", "os.forkpty",
            "os.spawn", "os.posix_spawn", "os.startfile", "os.startfile/2", "pty.spawn"}
_PRIVATE = {".netrc", "_netrc", ".git-credentials", ".ssh", ".aws", ".azure", ".gnupg",
            ".kube", ".npmrc", ".pypirc", "id_rsa", "id_ed25519"}


def deny(event, args):
    if event.startswith("socket.") or event in _PROCESS:
        raise PermissionError("worker network or process creation denied")
    if event == "open" and isinstance(args[0], (str, bytes)):
        path = os.fsdecode(args[0]).replace("\\", "/").lower()
        parts = path.split("/")
        if (path.startswith("//") or any(p in _PRIVATE or p == ".env" or p.startswith(".env.")
                                        for p in parts) or
                "proc" in parts and parts[-1] in ("environ", "mem")):
            raise PermissionError("worker private or remote path denied")


def install():
    """Install in the disposable worker only, before imports of dependencies or entries."""
    sys.addaudithook(deny)
    # Synthetic events only: do not open a socket, resolve a name or launch a process.
    for name in ("socket.__new__", "socket.getaddrinfo", "subprocess.Popen"):
        try:
            sys.audit(name, None)
        except PermissionError:
            continue
        raise RuntimeError("worker audit hook unavailable")
