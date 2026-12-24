"""Counterfactual projection of sealed D3 development evidence. Never resume or call a provider."""
from contextlib import closing
import json
from pathlib import Path
import sqlite3
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import d4_build

PIN = "98bd8db0b1cb4c92dc758891ebac29eac9e3da11f3090e6dd7f50029b51dd3c0"
D3 = "d4b95374cb9f6362b50f5d1a15e98d0868ce2ca92b415dbb4f60a9983f953cab"


def run():
    if not __debug__:
        raise RuntimeError("assertions required")
    candidate = d4_build.build()
    from mle_rec import live_cycle, context, deepseek, egress
    from mle_rec.agent import ResearchAgent
    from mle_rec.schemas import fingerprint
    from mle_rec.skills import digest
    root = d4_build.ROOT / "runs/d3-8664366f52/C"
    folder = root / "arms/LIVE-C_17/LIVE-C_17"
    db = folder / "harness.sqlite3"
    assert db.resolve() == db and fingerprint(db) == PIN and not Path(str(db)+"-wal").exists()
    with closing(sqlite3.connect(db.as_uri()+"?mode=ro&immutable=1", uri=True)) as con:
        state = json.loads(con.execute("SELECT state FROM campaign").fetchone()[0])
        rows = [json.loads(r) for r, in con.execute("SELECT record FROM experiments ORDER BY iteration")]
    assert state["study"]["batch"] == D3 and len(rows) == 4 and state["status"] == "COMPLETED"
    result = []
    for i, row in enumerate(rows[1:], 1):
        assert row["iteration"] == i and row["phase"] == "COMPLETED"
        path = folder/row["experiment_id"]/row["reflection_context"]["file"]
        assert path.resolve() == path and fingerprint(path) == row["reflection_context"]["sha256"]
        ctx = json.loads(path.read_bytes())
        assert "feedback" not in ctx and not row["structured_reflection"].get("request_skill")
        ctx["feedback"] = live_cycle.feedback(row, rows.__getitem__,
                                               [r["experiment_id"] for r in rows[1:i]])
        options = sorted(context.available_ids(ctx), key=lambda k:("vs-" not in k, "gates" not in k, k))
        ctx["evidence_index"] = {str(n): k for n,k in enumerate(options[:10], 1)}
        view = egress.outbound(deepseek.REFLECT, ctx, "LIVE-C", "main", True)
        feedback = view["feedback"]
        paired = feedback["current"]
        assert set(view["evidence_index"].values()) == context.available_ids(view)
        for name in ("predicted_outcomes", "falsification_conditions"):
            assert feedback["original"][name] == row["structured_proposal"]["hypothesis"][name]
        assert paired["complete"] and paired["wins"] == row["seed_wins"] == 0
        assert paired["mean_delta"]["NDCG@10"] == row["delta"] and not paired["search_threshold_met"]
        for seed, point in paired["measured"].items():
            assert point["frequency"] == row["sampling_witnesses"][seed]["mean_train_frequency"]
            for part in ("head", "tail"):
                assert point[part+"_recall"] == row["diagnostics"][seed]["evaluation_diagnostics"]["groups"][part]["recall"]
        assert len(feedback["prior"]) == (2 if i == 3 else 0)
        cfg = deepseek.profile()
        body = dict(model=cfg["model"], thinking=dict(type=cfg["thinking"]),
                    temperature=cfg["sampling"]["temperature"], max_tokens=cfg["sampling"]["max_tokens"],
                    response_format=dict(type=cfg["response_format"]), user_id="p201_"+"0"*40,
                    messages=[dict(role="system", content=deepseek.instruction(deepseek.REFLECT, view)),
                              dict(role="user", content=deepseek._encode(view))])
        raw = deepseek._encode(body).encode()
        assert len(raw) <= deepseek.BODY_LIMIT and not any(s in raw.lower() for s in
              (b'"g4"', b'confirm', b'.tsv', b'api_key', b'protocol_hash', b'reasoning_content', b'e:'+bytes([92])))
        choices = []
        if i == 3:
            reply = dict(OBSERVED_FACT=[int(k) for k,v in view["evidence_index"].items() if v.endswith(":search")],
                         INTERPRETATION="Matched Search measurements", HYPOTHESIS="Possible exposure shift",
                         INCONCLUSIVE="Causality remains open")
            for choice in ("REQUEST_INDUCTION", "DECLINE_INDUCTION", "INSUFFICIENT_EVIDENCE"):
                wire = dict(reply, skill_decision=dict(choice=choice, reason="Prior Search comparisons available."))
                deepseek._validate(deepseek.REFLECT, view, wire, ctx)
                value = ResearchAgent.check_reflection(ctx, wire)
                assert bool(value.get("request_skill")) == (choice == "REQUEST_INDUCTION")
                choices.append(choice)
        result.append(dict(iteration=i, prior=len(feedback["prior"]), cites=len(options), body_bytes=len(raw),
                           feedback_hash=digest(feedback), synthetic_choices=choices))
    assert fingerprint(db) == PIN
    return dict(candidate=candidate, historical_batch=D3, offline=True, projections=result)


if __name__ == "__main__":
    print(json.dumps(run(), sort_keys=True))
