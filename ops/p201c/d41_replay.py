"""Offline D4.1 projection of the paused D4 batch. Never invoke a model or a Campaign."""
from contextlib import closing
from copy import deepcopy
import json
from pathlib import Path
import sqlite3
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import d41_build

BATCH = "25a3657f3857f3642d58b1746807b6086504c053a41b18dabfa3dbb77eb497c4"
DB = "573d4ac6ea4441d87526bc0b9a8da36b2f04224cf7b05529dee54d4d06b20b1e"


def run():
    if not __debug__:
        raise RuntimeError("assertions required")
    pin = d41_build.build()
    from mle_rec import actions, deepseek, egress, live_cycle
    from mle_rec.schemas import fingerprint
    from mle_rec.skills import digest

    base = d41_build.ROOT / "runs/g4-d699ea36c1/C"
    folder = base / "arms/LIVE-C_17/LIVE-C_17"
    path = folder / "harness.sqlite3"
    assert path.resolve() == path and fingerprint(path) == DB
    assert not any(Path(str(path) + suffix).exists() for suffix in ("-wal", "-journal"))
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
        state = json.loads(db.execute("SELECT state FROM campaign").fetchone()[0])
        rows = [json.loads(x) for x, in db.execute("SELECT record FROM experiments ORDER BY iteration")]
    assert state["study"]["batch"] == BATCH and state["status"] == "PAUSED" and len(rows) == 4
    r3 = rows[3]
    assert r3["phase"] == "PROPOSAL" and not r3["trials"] and not r3.get("submission")
    last = r3["llm_calls"][-1]
    assert last["id"] == 11 and last["failure_code"] == "SAMPLER_VALUE"

    def project(op, ctx, call):
        view = egress.outbound(op, ctx, "LIVE-C", "main", True)
        profile = deepseek.profile()
        body = dict(model=profile["model"], thinking=dict(type=profile["thinking"]),
                    temperature=profile["sampling"]["temperature"], max_tokens=deepseek.MAX_OUTPUT,
                    response_format=dict(type="json_object"), user_id=call["cache_partition"],
                    messages=[dict(role="system", content=deepseek.instruction(op, view)),
                              dict(role="user", content=deepseek._encode(view))])
        size = len(deepseek._encode(body).encode("utf-8"))
        assert size <= deepseek.BODY_LIMIT
        return view, size

    def validate(view, ctx, wire):
        egress.check_public_reply(wire)
        resolved = deepseek._resolve_action(view, wire)
        deepseek._validate(actions.OP, view, resolved, ctx)
        rebuilt = deepseek.indexed_reply(resolved, view["action_index"], view["change_index"])
        assert digest(rebuilt) == digest(wire)
        return resolved

    report = dict(candidate=pin, historical_batch=BATCH, offline=True, posts=0, rounds=[])
    for i, row in enumerate(rows[1:], 1):
        step = row["actions"][-1]
        call = row["llm_calls"][len(row["actions"]) - 1]
        if i == 3:
            ctx = row["action_view"]
        else:
            ctx = json.loads((folder / row["experiment_id"] / "research_context_actions.json").read_bytes())
        assert digest(ctx) == step["input"] and call["operation"] == actions.OP
        view, size = project(actions.OP, ctx, call)
        menu = view["change_index"]
        assert list(menu.values()) == live_cycle.available(rows[:i])
        rec = dict(iteration=i, action_bytes=size, legal_ids=list(menu))
        report["rounds"].append(rec)
        if i == 3:
            break
        action = row["operation_results"][call["key"]]
        assert digest(action) == call["result_sha256"]
        wire = deepseek.indexed_reply(action, view["action_index"], menu)
        assert validate(view, ctx, wire) == action
        ref = row["reflection_context"]
        file = folder / row["experiment_id"] / ref["file"]
        assert file.resolve() == file and fingerprint(file) == ref["sha256"]
        feedback, size = project(deepseek.REFLECT, json.loads(file.read_bytes()), row["llm_calls"][-1])
        current = feedback["feedback"]["current"]
        assert current["decision"] == row["promotion_status"] == "REJECTED"
        assert current["wins"] == 0 and current["complete"] and not current["search_threshold_met"]
        assert all(set(seeds) == {"42","43","44"} for seeds in current["paired_diagnostics"].values())
        rec.update(selected=wire["parameters"]["change_id"], reflection_bytes=size,
                   paired_coverage={k:len(v) for k,v in current["paired_diagnostics"].items()})

    # R3 has no accepted response. Use the public shape from R1 for syntax checks only.
    assert list(menu) == ["4"] and len(view["retrieved_memory"]["experiments"]) == 2
    params = deepcopy(rows[1]["structured_proposal"])
    del params["hypothesis"]["evidence_ids"], params["change"]
    sample = dict(name="submit", purpose="Offline contract check only", refs=[1],
                  parameters=dict(params, change_id=4))
    assert validate(view, ctx, sample)["parameters"]["change"] == menu["4"]
    validate(view, ctx, dict(name="abstain", purpose="No supported contrast", refs=[1], parameters={}))
    checks = {"numbered": "OK", "abstain": "OK"}
    for name, key, code in (("boolean", True, "CHANGE_ID_TYPE"), ("string", "4", "CHANGE_ID_TYPE"),
                            ("float", 4., "CHANGE_ID_TYPE"), ("unknown", 5, "CHANGE_ID_DOMAIN"),
                            ("parent", 2, "SAMPLER_UNCHANGED"), ("repeat", 3, "SAMPLER_UNAVAILABLE")):
        try:
            validate(view, ctx, dict(sample, parameters=dict(params, change_id=key)))
        except ValueError as exc:
            checks[name] = deepseek._failure_code("CONTRACT", exc)
            assert checks[name] == code
        else:
            raise AssertionError(name)
    assert fingerprint(path) == DB
    return dict(report, synthetic_r3=checks, unchanged_db=DB)


if __name__ == "__main__":
    print(json.dumps(run(), indent=2, sort_keys=True, allow_nan=False))
