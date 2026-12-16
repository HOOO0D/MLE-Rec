"""Entrypoint inside the disposable Linux root. No candidate import before self-check."""
import ctypes
import errno
import json
import os
from pathlib import Path
import resource
import socket
import sys


def guard():
    libc = ctypes.CDLL(None)
    if os.geteuid() != 65534 or libc.prctl(39, 0, 0, 0, 0) != 1:
        raise RuntimeError("wrong uid or no_new_privs")
    cap = (ctypes.c_uint32 * 2)(0x20080522, 0)
    data = (ctypes.c_uint32 * 6)()
    if libc.capget(cap, data) != 0 or any(data):
        raise RuntimeError("process has capabilities")
    resource.setrlimit(resource.RLIMIT_FSIZE, (256*2**20,)*2)
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    sec = ctypes.CDLL("libseccomp.so.2")
    sec.seccomp_init.restype = ctypes.c_void_p
    filt = ctypes.c_void_p(sec.seccomp_init(0x7fff0000))
    if not filt:
        raise RuntimeError("missing syscall filter")
    for name in ("socket", "socketpair", "connect", "mount", "umount2", "unshare", "setns",
                 "pivot_root", "chroot", "ptrace", "bpf", "keyctl", "add_key", "request_key",
                 "process_vm_writev", "process_vm_readv", "open_by_handle_at", "io_uring_setup",
                 "execve", "execveat", "fork", "vfork", "memfd_create", "clone", "clone3"):
        nr = sec.seccomp_syscall_resolve_name(name.encode())
        if nr < 0 or sec.seccomp_rule_add(filt, 0x50000 | errno.EPERM, nr, 0):
            raise RuntimeError("incomplete syscall filter")
    if sec.seccomp_load(filt):
        raise RuntimeError("seccomp failed")
    for path in ("/", "/input", "/runtime/lib", "/usr/lib/x86_64-linux-gnu"):
        if not os.statvfs(path).f_flag & os.ST_RDONLY:
            raise RuntimeError("writable protected mount")
    if any(k.startswith(("MLE_REC_", "GIT_", "AWS_")) for k in os.environ):
        raise RuntimeError("credential environment")
    for path in ("/.env", "/mnt", "/home", "/proc", "/sys", "/dev/dxg", "/dev/nvidia0"):
        if Path(path).exists():
            raise RuntimeError("unexpected host path")
    try:
        with open("/input/guard.py", "ab"):
            raise RuntimeError("unexpected write access")
    except OSError as exc:
        if exc.errno not in (errno.EROFS, errno.EACCES):
            raise
    try:
        with open("/.env", "rb"):
            raise RuntimeError("unexpected credential access")
    except FileNotFoundError:
        pass
    try:
        socket.socket()
    except PermissionError:
        pass
    else:
        raise RuntimeError("network syscall available")
    Path("guard.json").write_text(json.dumps(dict(uid=os.getuid(), blocked=True, no_new_privs=True,
        effective_caps=0, gpu_devices=0, readonly=True, seccomp=True,
        write_denied=True, credentials_absent=True)))
    sys.path.insert(0, "/input")
    import torch
    if torch.cuda.is_available() or torch.ones(1).item() != 1:
        raise RuntimeError("invalid CPU environment")
    if Path("/input/request.json").exists():
        from worker import execute
        try:
            result = execute(json.loads(Path("/input/request.json").read_text()))
            Path("output.json").write_text(json.dumps(result, allow_nan=False))
        except Exception as exc:
            Path("error.json").write_text(json.dumps(dict(type=type(exc).__name__, message=str(exc)[:300])))
            raise


if __name__ == "__main__":
    guard()
