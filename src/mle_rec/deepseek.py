"""P20.1-A only. One explicit reservation, one bounded POST, no fallback or retry."""
from contextlib import contextmanager
from contextvars import ContextVar
import hashlib
import http.client
import json
import os
import re
import ssl
import time

from . import ablation, context as research, egress
from .skills import contract as skill_contract
from .agent import OpenAICompatible, ProviderUnavailable
from .decision import contracts as actions
from .decision.stages import PLAN, REFLECT, validate_finding
from .decision.prompts import _encode, instruction, _assessment_instruction
from .decision.replies import (
    public_view, split_answer, indexed_reply, resolve, _resolve_action,
    _resolve_change, _resolve_induction, _resolve_plan, _validate,
)
from .schemas import dump, require

HOST = "api.deepseek.com"
PATH = "/chat/completions"
VERSION = "p201-deepseek-v2"
BODY_LIMIT = 81920
MAX_OUTPUT = 4096
MAX_RESPONSE = 1_000_000
_transport = ContextVar("p201_deepseek_transport", default=None)
_LIVE = object()


def profile():
    """Safe to freeze/compare even on a machine with no credentials."""
    return dict(version=VERSION, provider="deepseek", endpoint="https://" + HOST + PATH,
                model="deepseek-flash", documented_model="DeepSeek-V4.1-Flash-1214",
                documentation_date="2026-12-21", thinking="disabled", response_format="json_object",
                sampling=dict(temperature=0.3, max_tokens=MAX_OUTPUT, remote_seed=None),
                body_limit_bytes=BODY_LIMIT)


@contextmanager
def _using(transport):
    require(_transport.get() is None, "nested transport forbidden")
    token = _transport.set(transport)
    try:
        yield
    finally:
        _transport.reset(token)


def simulated(callback):
    require(callable(callback), "simulation callback required")
    return _using(callback)


def authorized():
    """Entered by the approved live protocol only, not by an ordinary Harness."""
    return _using(_LIVE)


def _object(pairs):
    obj = dict(pairs)
    require(len(obj) == len(pairs), "duplicate JSON key")
    return obj


def _decode(raw):
    obj = json.loads(raw, object_pairs_hook=_object)
    require(type(obj) is dict, "expected one JSON object")
    _encode(obj).encode("utf-8")  # reject non-finite numbers and lone surrogates
    return obj


def _identifier(value, key, pattern=r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}"):
    if (type(value) is str and re.fullmatch(pattern, value) and not (key and key in value)
            and not re.search(r"sk-|auth|bearer|secret|password|token|api[_-]?key|reasoning", value, re.I)):
        return value
    return None


def _usage(receipt, usage):
    if not isinstance(usage, dict):
        return False
    def count(name):
        n = usage.get(name)
        return n if type(n) is int and 0 <= n < 2**63 else None
    inp, out = count("prompt_tokens"), count("completion_tokens")
    receipt.update(input_tokens=inp, output_tokens=out)
    hit, miss = count("prompt_cache_hit_tokens"), count("prompt_cache_miss_tokens")
    if "prompt_cache_hit_tokens" in usage or "prompt_cache_miss_tokens" in usage:
        if hit is None or miss is None or hit + miss != inp:
            return False
        receipt.update(cache_hit_tokens=hit, cache_miss_tokens=miss)
    return (inp is not None and inp > 0 and out is not None and
            ("total_tokens" not in usage or count("total_tokens") == inp + out))


def _receive(response, receipt, key, deadline, sock):
    receipt.update(http_status=response.status,
                   request_id=_identifier(response.getheader("x-request-id"), key))
    receipt["status"] = "INVALID_RESPONSE" if response.status == 200 else "HTTP_ERROR"
    raw = bytearray()
    while True:
        # Empty keepalive data must not reset the whole request deadline.
        left = deadline - time.perf_counter()
        if left <= 0:
            raise TimeoutError
        if sock is not None:
            sock.settimeout(left)
        block = response.read1(MAX_RESPONSE + 1 - len(raw))
        if not block:
            break
        raw.extend(block)
        require(len(raw) <= MAX_RESPONSE, "oversize response")
    return _decode(raw.decode("utf-8"))


def _post(data, receipt, timeout, key):
    # Direct TLS without proxy discovery, redirects, inherited debug logging or retry.
    require(_transport.get() is _LIVE and receipt["live"] is True, "not a live request")
    deadline = time.perf_counter() + timeout
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.load_default_certs()
    conn = http.client.HTTPSConnection(HOST, timeout=timeout, context=context)
    conn.set_debuglevel(0)
    try:
        receipt.update(sent=True, status="NETWORK_ERROR")
        conn.request("POST", PATH, data, {"Authorization": "Bearer " + key,
                                         "Content-Type": "application/json"})
        with conn.getresponse() as response:
            return _receive(response, receipt, key, deadline, conn.sock)
    finally:
        conn.close()


# Public diagnostic codes only. Never serialize error text, keys, paths or the reply.
_CONTRACT_CODES = {
    "unavailable round": "UNAVAILABLE_ROUND",
    "action ref type": "ACTION_REF_TYPE",
    "action ref duplicate": "ACTION_REF_DUPLICATE",
    "action ref unknown": "ACTION_REF_UNKNOWN",
    "action nested refs": "ACTION_NESTED_REFS",
    "action index drift": "ACTION_INDEX_DRIFT",
    "unknown learned skill": "SKILL_ADOPTION",
    "unavailable BPR change": "BPR_UNAVAILABLE",
    "duplicate design target": "DUPLICATE_DESIGN_TARGET",
    "invalid BPR choice": "BPR_CHOICE",
    "unavailable sampling change": "SAMPLER_UNAVAILABLE",
    "inconsistent sampling target": "SAMPLER_TARGET",
    "invalid P7 sampling method": "SAMPLER_VALUE",
    "sampler value type": "SAMPLER_VALUE_TYPE",
    "sampler value outside domain": "SAMPLER_VALUE_DOMAIN",
    "ambiguous sampler selection": "SAMPLER_AMBIGUOUS",
    "change id required": "CHANGE_ID_REQUIRED",
    "invalid intervention declaration": "RESEARCH_DESIGN_DECLARATION",
    "intervention target mismatch": "RESEARCH_DESIGN_TARGET",
    "intervention value mismatch": "RESEARCH_DESIGN_VALUE",
    "change id type": "CHANGE_ID_TYPE",
    "change id outside domain": "CHANGE_ID_DOMAIN",
    "change index drift": "CHANGE_INDEX_DRIFT",
    "invalid gap categories": "GAP_CATEGORIES",
    "invalid missing round": "GAP_ROUND",
    "invalid retrieval choice": "ACQUISITION_FIELDS",
    "missing finding": "FINDING_MISSING",
    "invalid finding": "FINDING_INVALID",
    "missing action field": "ACTION_MISSING",
    "extra action field": "ACTION_EXTRA",
    "action fields": "ACTION_FIELDS",
    "action menu": "ACTION_UNAVAILABLE",
    "action parameters": "ACTION_PARAMETERS",
    "action too large": "ACTION_SIZE",
    "action purpose": "ACTION_PURPOSE",
    "unknown action evidence": "ACTION_CITATIONS",
    "inconsistent submission": "ACTION_SUBMISSION",
    "invalid abstention": "ACTION_ABSTENTION",
    "missing public abstention reason": "ABSTENTION_REASON",
    "missing abstention history citations": "ABSTENTION_HISTORY",
    "invalid recall": "ACTION_QUERY",
    "missing cited target": "ACTION_TARGET",
    "unavailable experiment": "ACTION_EXPERIMENT",
    "unknown parent": "ACTION_PARENT",
    "unavailable history": "ACTION_HISTORY",
    "missing action evidence": "ACTION_EMPTY_OBSERVATION",
    "forbidden sampler edit": "SAMPLER_FIELDS",
    "unchanged sampler": "SAMPLER_UNCHANGED",
    "invalid proposal status": "PROPOSAL_FIELDS",
    "invalid structured fields": "STRUCTURED_FIELDS",
    "proposal too large": "PROPOSAL_SIZE",
    "evidence IDs required": "EVIDENCE_REQUIRED",
    "unknown or unavailable evidence ID": "EVIDENCE_UNKNOWN",
    "uncited evidence in abstention": "ABSTENTION_EVIDENCE",
    "unknown prior experiment": "PRIOR_EXPERIMENT",
    "invalid evidence index": "REFLECTION_INDEX",
    **research._VERDICT_CODES,
    **research.JUDGMENT_CODES,
    "unknown proposal evidence index": "PROPOSAL_INDEX",
    "invalid proposal evidence type": "PROPOSAL_CITATION_TYPE",
    "unknown proposal evidence ID": "PROPOSAL_ID",
    "duplicate proposal evidence": "PROPOSAL_DUPLICATE_ID",
    "missing proposal champion": "PROPOSAL_CHAMPION",
    "evidence ID outside citation field": "PROPOSAL_PROSE_ID",
    "metric mismatch": "METRIC_CONTRACT",
    "inconsistent BPR target": "TARGET_COMPONENT",
    "invalid edit": "EDIT_FIELDS",
    "invalid score version or fields": "SCORE_FIELDS",
    "score tree limit exceeded": "SCORE_TREE_LIMIT",
    "invalid score node": "SCORE_NODE",
    "expected scalar score reduction": "SCORE_REDUCTION",
    "invalid scale": "SCORE_SCALE",
    "invalid binary arity": "SCORE_ARITY",
    "zero difference": "SCORE_ZERO_DIFFERENCE",
    "unknown operator or dimension": "SCORE_OPERATOR",
    "both inputs required": "SCORE_INPUTS",
    "invalid BPR settings": "BPR_SETTINGS",
    "score resource limit exceeded": "SCORE_RESOURCES",
    "unchanged score": "UNCHANGED_SCORE",
    "forbidden BPR change": "BPR_CHANGE",
    "unchanged setting": "UNCHANGED_SETTING",
    "ambiguous design": "DESIGN_AMBIGUOUS",
    "design fields": "DESIGN_FIELDS",
    "unknown design": "DESIGN_TARGET",
    "unchanged design": "DESIGN_UNCHANGED",
    "repeated design": "DESIGN_REPEAT",
    "loss fields": "LOSS_FIELDS",
    "loss domain": "LOSS_DOMAIN",
    "regularization fields": "REG_FIELDS",
    "regularization domain": "REG_DOMAIN",
}


def _failure_code(stage, error):
    if stage == "CONTRACT" and type(error) in (KeyError, TypeError):
        return "CONTRACT_KEY_LOOKUP" if type(error) is KeyError else "CONTRACT_TYPE"
    if type(error) is ValueError and len(error.args) == 1 and type(error.args[0]) is str:
        message = error.args[0]
        if stage == "CONTRACT":
            return _CONTRACT_CODES.get(message, stage)
        if stage == "CONTENT_JSON" and message == "duplicate JSON key":
            return "CONTENT_DUPLICATE_KEY"
        if stage == "CONTENT_JSON" and message == "expected one JSON object":
            return "CONTENT_NOT_OBJECT"
    return stage


class DeepSeek(OpenAICompatible):
    def __init__(self, arm):
        super().__init__()
        runtime = arm["runtime"]
        require(arm["protocol"] == "p7-v15" and runtime["version"] == "p201-a"
                and type(runtime["live"]) is bool and runtime["provider"] == profile()
                and runtime["unit"] in ("LIVE-A", "LIVE-B", "LIVE-C")
                and (arm["role"] == "main" or runtime["unit"] == "LIVE-C" and arm["role"] in ("A", "B")),
                "unexpected provider profile")
        self.focus = runtime.get("decision_probe_round")
        self.condition = runtime.get("memory_condition")
        self.history_disabled = runtime.get("history_disabled", False)
        self.space = runtime.get("research_space")
        require(self.space is None or runtime["unit"] == "LIVE-C" and self.space == ablation.BPR_SPACE,
                "foreign research space")
        self.live, self.unit, self.role = runtime["live"], runtime["unit"], arm["role"]

    def _prompt_version(self, operation):
        base = VERSION + "/" + operation + ("/p238" if self.focus is not None else "")
        if self.space:
            return base + ("/d54" if operation == REFLECT else "/d53")
        if self.unit == "LIVE-C" and operation in (actions.OP, REFLECT):
            return base + "/d4.2"
        return base

    def reserve(self, operation):
        require(operation == REFLECT or operation == (PLAN if self.unit == "LIVE-A" else actions.OP)
                or operation == skill_contract.OP and not self.condition and self.unit == "LIVE-C" and self.role == "main",
                "unauthorized operation")
        self.receipt = dict(**profile(), live=self.live, operation=operation, status="PENDING", sent=False,
                            latency_ms=None, http_status=None, request_id=None, response_id=None,
                            reported_model=None, system_fingerprint=None, finish_reason=None,
                            input_tokens=None, output_tokens=None, cache_hit_tokens=None,
                            cache_miss_tokens=None, estimated_usd=None, prompt_version=self._prompt_version(operation))
        return self.receipt

    def complete(self, operation, context):
        receipt = self.receipt
        if receipt.get("status") != "PENDING" or receipt.get("operation") != operation:
            raise ProviderUnavailable("missing reservation")
        start = time.perf_counter()
        receipt.update(status="BLOCKED", prompt_version=self._prompt_version(operation))
        try:
            return self._complete(operation, context, receipt)
        except TimeoutError:
            receipt["status"] = "TIMEOUT"
        except Exception as error:
            if receipt["status"] == "INVALID_RESPONSE":
                stage = receipt.pop("_checking", "RESPONSE_ENVELOPE")
                receipt["failure_code"] = _failure_code(stage, error)
        finally:
            receipt.pop("_checking", None)
            receipt["latency_ms"] = round((time.perf_counter() - start) * 1000, 2)
        raise ProviderUnavailable("DeepSeek " + receipt["status"])

    def _complete(self, operation, context, receipt):
        transport = _transport.get()
        require(transport is _LIVE if self.live else callable(transport), "transport not authorized")
        if operation == actions.OP and self.condition:
            require(context.get("history_disabled", False) is self.history_disabled, "memory treatment drift")
        view = public_view(operation, context, self.unit, self.role, self.live, self.space, self.condition)
        config = profile()
        body = dict(model=config["model"], thinking=dict(type=config["thinking"]),
                    temperature=config["sampling"]["temperature"], max_tokens=MAX_OUTPUT,
                    response_format=dict(type="json_object"), messages=[
                        dict(role="system", content=instruction(operation, view, self.focus)),
                        dict(role="user", content=_encode(view))])
        # In Harness this is fixed by the durable batch+role reservation, never by the model.
        if self.live or "cache_partition" in receipt:
            partition = receipt.get("cache_partition")
            require(isinstance(partition, str) and re.fullmatch(r"p201_[0-9a-f]{40}", partition),
                    "missing KV isolation")
            body["user_id"] = partition
        data = _encode(body).encode("utf-8")
        receipt.update(body_bytes=len(data), body_sha256=hashlib.sha256(data).hexdigest())
        require(len(data) <= BODY_LIMIT, "request over budget")
        key = None
        if self.live:
            require(receipt.get("settlement") == "RESERVED" and receipt.get("reserved_input") == BODY_LIMIT + 1024
                    and receipt.get("reserved_output") == MAX_OUTPUT and receipt.get("currency") == "CNY",
                    "missing live budget reservation")
            timeout = min(45, self.campaign_timeout)
            require(timeout > 0, "no time remaining")
            key = os.environ["DEEPSEEK_API_KEY"]
            require(re.fullmatch(r"[A-Za-z0-9_-]{12,256}", key) and key.encode() not in data,
                    "invalid credential")
            payload = _post(data, receipt, timeout, key)
        else:
            receipt.update(sent=True, status="NETWORK_ERROR")
            payload = transport(body)
            receipt.update(http_status=200, status="INVALID_RESPONSE")
            require(type(payload) is dict and len(_encode(payload).encode()) <= MAX_RESPONSE, "bad simulation")
        valid_usage = _usage(receipt, payload.get("usage"))
        receipt.update(reported_model=_identifier(payload.get("model"), key, r"[Dd]eep[Ss]eek[-.A-Za-z0-9_]{1,104}"),
                       response_id=_identifier(payload.get("id"), key),
                       system_fingerprint=_identifier(payload.get("system_fingerprint"), key))
        if receipt["request_id"] is None:
            receipt["request_id"] = _identifier(payload.get("request_id"), key)
        if "usage" in payload and not valid_usage:
            receipt["status"] = "INVALID_USAGE"
            raise ValueError("unsettled usage")
        require(receipt["http_status"] == 200, "HTTP error")
        if "error" in payload:
            receipt["status"] = "PROVIDER_ERROR"
            raise ValueError("provider error")
        receipt["_checking"] = "CHOICES"
        choices = payload["choices"]
        require(type(choices) is list and len(choices) == 1, "expected one completion")
        receipt["_checking"] = "FINISH_REASON"
        finish = choices[0].get("finish_reason")
        if finish in ("stop", "length", "content_filter", "tool_calls", "insufficient_system_resource", "aborted"):
            receipt["finish_reason"] = finish
        receipt["_checking"] = "MESSAGE"
        message = choices[0]["message"]
        content = message["content"]
        if finish != "stop":
            receipt["_checking"] = "FINISH_REASON"
        elif not isinstance(content, str) or not content.strip():
            receipt["_checking"] = "EMPTY_CONTENT"
        require(finish == "stop" and message.get("role", "assistant") == "assistant"
                and not message.get("tool_calls") and not message.get("function_call")
                and not message.get("server_tool_calls") and not message.get("refusal")
                and type(content) is str and 0 < len(content.strip()) <= 65536,
                "incomplete response")
        if not valid_usage or receipt["output_tokens"] == 0:
            receipt["status"] = "INVALID_USAGE"
            raise ValueError("unsettled usage")
        receipt["_checking"] = "CONTENT_JSON"
        reply = _decode(content)
        receipt["_checking"] = "CREDENTIAL_ECHO"
        require(not key or key not in dump(reply), "credential in response")
        receipt["_checking"] = "PUBLIC_TEXT"
        egress.check_public_reply(reply)
        receipt["_checking"] = "CONTRACT"
        return resolve(operation, view, reply, context, receipt, unit=self.unit,
                       role=self.role, focus=self.focus, space=self.space)
