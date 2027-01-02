"""Process-local backstops for the approved Windows controller, never an OS sandbox."""
from contextlib import contextmanager
import ctypes
import os
from pathlib import Path
import threading

from ..schemas import require


def check(ok):
    require(ok, "live controller boundary")


def child(args):
    env = args[3] if args[3] is not None else os.environ
    check(not any(os.fsdecode(k).upper().endswith(("_KEY", "_TOKEN", "_SECRET", "_PASSWORD"))
                  for k in env))
    command = args[1]
    executable = args[0] or (command.split('"')[1] if command.startswith('"') else command.split()[0])
    name = Path(executable).name.lower()
    check(name in {"git", "git.exe", "python.exe"} or
          (name == "cmd.exe" and command.lower().endswith('/c "ver"')))
    if name == "python.exe":
        check(args[3] is not None and env.get("CUDA_VISIBLE_DEVICES") == "-1"
              and "-I" in command and "-S" in command)


class LiveGuard:
    """No network during baseline, seal, reports or credential loading."""
    def __init__(self, root):
        self.key_file = root / ".env"
        self.reading = self.armed = False
        self.posts = self.limit = 0

    def __call__(self, event, args):
        if event == "open" and isinstance(args[0], (str, bytes)):
            path = Path(os.fsdecode(args[0]))
            if path.name.lower().startswith(".env"):
                check(self.reading and path == self.key_file and args[1] == "r")
        elif event == "subprocess.Popen":
            child(args)
        elif event in ("os.system", "os.exec", "os.spawn", "os.startfile", "os.fork", "os.posix_spawn"):
            raise PermissionError("unapproved process")
        elif event.startswith("socket.") and event != "socket.gethostname":
            check(self.armed)
            if event == "socket.getaddrinfo":
                check(args[:2] == ("api.deepseek.com", 443))
        elif event == "http.client.connect":
            check(self.armed and args[1:3] == ("api.deepseek.com", 443))
        elif event == "http.client.send":
            client, data = args
            check(self.armed and client.host == "api.deepseek.com" and client.port == 443)
            if data.startswith(b"POST "):
                check(data.startswith(b"POST /chat/completions HTTP/1.1\r\n") and self.posts < self.limit)
                self.posts += 1

    @contextmanager
    def authorized(self, credentials, remaining):
        check(not self.armed and not self.reading and remaining > 0)
        self.limit = remaining
        self.reading = True
        try:
            with credentials["injected"]():
                self.reading = False
                self.armed = True
                try:
                    yield
                finally:
                    self.armed = False
        finally:
            self.reading = False


def watchdog(seconds):
    # Windows x64 JOBOBJECT_EXTENDED_LIMIT_INFORMATION. Kill all descendants on close.
    from ctypes import wintypes as w
    check(ctypes.sizeof(ctypes.c_void_p) == 8)
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateJobObjectW.restype = w.HANDLE
    kernel.GetCurrentProcess.restype = w.HANDLE
    kernel.SetInformationJobObject.argtypes = [w.HANDLE, ctypes.c_int, w.LPVOID, w.DWORD]
    kernel.AssignProcessToJobObject.argtypes = [w.HANDLE, w.HANDLE]
    kernel.TerminateJobObject.argtypes = [w.HANDLE, w.UINT]
    job = kernel.CreateJobObjectW(None, None)
    check(job)
    limits = ctypes.create_string_buffer(144)
    w.DWORD.from_buffer(limits, 16).value = 0x2000
    check(kernel.SetInformationJobObject(job, 9, limits, len(limits)))
    check(kernel.AssignProcessToJobObject(job, kernel.GetCurrentProcess()))
    timer = threading.Timer(seconds, kernel.TerminateJobObject, (job, 124))
    timer.daemon = True
    timer.start()
