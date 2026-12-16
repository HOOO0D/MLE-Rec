"""Explicit local provider configuration and allowlisted usage telemetry."""
from __future__ import annotations

import hashlib
import os
import re
from pathlib import Path
from urllib.parse import urlsplit

from .schemas import Record, number, require

REQUIRED = ("MLE_REC_ENDPOINT", "MLE_REC_MODEL", "MLE_REC_API_KEY")
PRICES = ("MLE_REC_INPUT_USD_PER_MILLION", "MLE_REC_OUTPUT_USD_PER_MILLION")
PROMPT_VERSION = "p6.1-v1"


def load_settings_file(path: Path) -> None:
    # Do not execute shell syntax or silently send an inherited key to a file's endpoint.
    values = {}
    for line_no, line in enumerate(path.read_text(encoding="utf-8-sig").splitlines(), 1):
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        name, sep, value = line.partition("=")
        name, value = name.strip(), value.strip()
        require(sep and name in REQUIRED + PRICES and name not in values,
                f"invalid or duplicate .env setting at line {line_no}")
        if value.startswith(("'", '"')):
            require(len(value) >= 2 and value[-1] == value[0],
                    f"unclosed quote at line {line_no}")
            value = value[1:-1]
        require("\x00" not in value, f"invalid .env value at line {line_no}")
        values[name] = value
    for name in REQUIRED + PRICES:
        os.environ[name] = values.get(name, "")


def settings() -> Record:
    """Return only non-secret metadata. Never serialize the URL or key."""
    endpoint, model, key = (os.getenv(k, "") for k in REQUIRED)
    missing = [name for name in REQUIRED if not os.getenv(name, "").strip()]
    require(not missing, "missing provider settings: " + ", ".join(missing))
    try:
        url = urlsplit(endpoint)
        valid = (url.scheme == "https" and url.hostname and url.username is None
                 and not url.query and not url.fragment and (url.port is None or url.port > 0))
    except ValueError:
        valid = False
    require(valid and endpoint.isascii() and all(32 < ord(c) < 127 for c in endpoint)
            and "\\" not in endpoint, "expected HTTPS endpoint without credentials, query or fragment")
    require(re.fullmatch(r"[A-Za-z0-9_./:@+-]{1,200}", model), "invalid provider model")
    require(key.isascii() and all(32 < ord(c) < 127 for c in key)
            and key not in model and key not in endpoint, "invalid provider credentials")
    prices = [os.getenv(name, "") for name in PRICES]
    rates = None
    if any(prices):
        require(all(re.fullmatch(r"[0-9]{1,8}(?:\.[0-9]{1,12})?", v) for v in prices),
                "provide both nonnegative USD prices per million tokens or leave both empty")
        rates = dict(zip(("input", "output"), map(float, prices)))
    return dict(model=model, endpoint_sha256=hashlib.sha256(endpoint.encode()).hexdigest(),
                prompt_version=PROMPT_VERSION, usd_per_million=rates)


def usage(response: Record, rates: Record | None) -> Record:
    data = response.get("usage")

    def count(name: str) -> int | None:
        value = data.get(name) if isinstance(data, dict) else None
        return value if type(value) is int and 0 <= value < 2**53 else None

    inp, out = count("prompt_tokens"), count("completion_tokens")
    cost = None
    if rates and inp is not None and out is not None:
        cost = (inp * rates["input"] + out * rates["output"]) / 1_000_000
    return dict(input_tokens=inp, output_tokens=out, estimated_usd=cost)


def validate_reply(operation: str, result: Record) -> None:
    require(isinstance(result, dict), "expected JSON object")
    if operation == "check":
        require(set(result) == {"ok"} and result["ok"] is True, "invalid check reply")
        return
    fields = {"reflection"} if operation == "reflect" else {
        "hypothesis", "plan", "modification_summary"}
    require(set(result) == (fields if operation == "reflect" else fields | {"change"})
            and all(isinstance(result[k], str) and result[k].strip() for k in fields),
            "invalid research response")
    if operation == "plan":
        change = result["change"]
        require(isinstance(change, dict) and set(change) == {"file", "variable", "value"}
                and all(isinstance(change[k], str) and change[k].strip() for k in ("file", "variable"))
                and number(change["value"]), "invalid numeric patch")
