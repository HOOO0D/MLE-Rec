"""Read a single literal setting. Never source a shell file or load a dotenv environment."""
from contextlib import contextmanager
import os
from pathlib import Path
import re
import stat

KEY = "DEEPSEEK_API_KEY"
ROOT = Path(__file__).resolve().parents[2]
LEGACY = {"MLE_REC_API_KEY", "MLE_REC_ENDPOINT", "MLE_REC_MODEL",
          "OPENAI_API_KEY", "OPENAI_BASE_URL", "OPENAI_API_BASE", "OPENAI_MODEL"}
SERVICE = {"DEEPSEEK_BASE_URL", "DEEPSEEK_ENDPOINT", "DEEPSEEK_API_BASE",
           "DEEPSEEK_API_URL", "DEEPSEEK_MODEL"}
INVALID = "INVALID_CONFIGURATION"


def local_file(path):
    meta = path.lstat()
    if (not stat.S_ISREG(meta.st_mode) or meta.st_nlink != 1
            or getattr(meta, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
            or path.resolve() != path.absolute() or meta.st_size > 65536):
        raise ValueError("unsafe configuration path")
    return path


def ambient_conflict():
    return any(name in os.environ for name in LEGACY | SERVICE | {KEY})


def _parse(path, scope="all"):
    if scope == "--process":
        return ("CONFLICT" if ambient_conflict() else "MISSING"), None
    if scope == "all" and ambient_conflict():
        return "CONFLICT", None
    try:
        stream = local_file(path).open(encoding="utf-8-sig")
    except FileNotFoundError:
        return "MISSING", None
    value = None
    legacy_key = False
    with stream:
        for line in stream:
            # Only inspect names for other services. No substitution, escaping or interpolation.
            field = re.match(r"\s*(?:export\s+)?([A-Za-z_][A-Za-z_0-9]*)\b", line)
            if not field:
                continue
            name = field[1].upper()
            if scope == "all" and name in SERVICE:
                return "CONFLICT", None
            if name in {"MLE_REC_API_KEY", "OPENAI_API_KEY"}:
                legacy_key = True
            if name != KEY:
                continue
            if value is not None:
                return "CONFLICT", None
            setting = re.fullmatch(
                r"""DEEPSEEK_API_KEY[ \t]*=[ \t]*(['"]?)([A-Za-z0-9_-]{12,256})\1(?:[ \t]+#.*)?""",
                line.strip())
            if not setting or setting[2].lower() in {
                "your_api_key", "your_api_key_here", "your_deepseek_api_key", "replace_with_your_key"
            }:
                return INVALID, None
            value = setting[2]
    if value is None:
        return ("CONFLICT" if legacy_key and scope == "all" else "MISSING"), None
    return "PRESENT", value


def credential(scope="all"):
    try:
        return _parse(ROOT / ".env", scope)
    except (OSError, ValueError, RuntimeError):
        return INVALID, None


@contextmanager
def injected():
    status, secret = credential()
    if status != "PRESENT":
        raise ValueError(status)
    try:
        os.environ[KEY] = secret
        yield
    finally:
        os.environ.pop(KEY, None)


def protect_children(event, args):
    """Additional CPython backstop while the controller holds the credential."""
    if KEY not in os.environ:
        return
    if event == "subprocess.Popen":
        env = args[3]
        if env is not None and not any(os.fsdecode(k).upper() == KEY for k in env):
            return
    elif event not in {"os.system", "os.exec", "os.spawn", "os.startfile", "os.fork", "os.posix_spawn"}:
        return
    raise PermissionError("unsafe child environment")
