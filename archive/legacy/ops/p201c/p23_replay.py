"""Offline request-bound replay of P22.3b. No changes to the sealed campaign."""
from copy import deepcopy
import hashlib
import json
import p23_build as build


def replay():
    pin = build.build()
    from mle_rec import live_budget as budget, live_cycle as cycle, egress, actions
    from mle_rec.skills import digest
    from mle_rec.study_runner import read
    root = build.BASE.parent / "C"
    batch = read(root/"batch.json")
    assert digest(batch) == "13d1312f6d5fe7cbacdf7d38cba651004bd31a79f3227440d36037196bf8fb16"
    assert digest(read(root/"sealed.json")) == "a90e3e57ba122f51885ea8f9020373a606ca6741f2d6b7bba45d0ad82efec7ba"
    folder = root/"arms/LIVE-C_17/LIVE-C_17"
    db = folder/"harness.sqlite3"
    assert hashlib.sha256(db.read_bytes()).hexdigest() == "c99562c476bdb3f65b66e51ce4487a9705296527a4ed5b10ac459a997bec55ad"
    state, rows = budget._read(db)
    arm = state["study"]["comparison"]
    assert arm["runtime"] == batch["runtime"] and state["status"] == "COMPLETED"
    checks = []
    for turn in (5,6):
        row = rows[turn]
        ctx = read(folder/row["experiment_id"]/"research_context_actions.json")
        call = next(c for c in row["llm_calls"] if c["id"] == row["actions"][-1]["bill"]["id"])
        assert digest(ctx) == row["actions"][-1]["input"]
        wire = cycle._wire(arm,call,ctx)
        delivered = [v["id"] for v in wire["retrieved_memory"]["experiments"]]
        omitted = [e for e in wire["history_directory"] if e not in delivered]
        assert omitted == [x["experiment_id"] for x in rows[4:turn]]
        for eid in omitted:
            old = rows[int(eid[-4:])]
            assert old["iteration"] < turn and old["experiment_id"] == eid and old["phase"] == "COMPLETED"
            assert state["study"]["batch"] == digest(batch) and old["protocol_hash"] == row["protocol_hash"]
            assert not old.get("hidden") and not old.get("sealed")
            data = cycle.recall_record(old,rows[old["parent_iteration"]])
            # Pure projection of an already-authorized historical prefix, not a live tool or receipt.
            view = deepcopy(ctx)
            view.update(previous=cycle.previous(rows[turn-1]),turn=turn,memory_condition="M2")
            view["tools"].pop("skills",None)
            view["tools"]["recall"]="round"
            actions.validate(dict(name="recall",purpose="Check a prior measurement",parameters=dict(round=old["iteration"]),
                                  evidence_ids=["EV:champion"]),view)
            key="EV:action:"+"0"*24
            assert key not in view["action_evidence"]
            view["action_evidence"][key]=dict(tool="recall",status="OK",value=data)
            wire2=egress.outbound(actions.OP,view,"LIVE-C","main",True,row["research_space"],"M2")
            value=wire2["action_evidence"][key]["value"]
            assert value["id"] == eid and value["layer"] == "measured_rejection"
            assert value["detail"]["scores"] == {str(t["seed"]):t["metrics"] for t in old["trials"]}
            assert key in wire2["action_index"].values() and actions.size(data)<=8192 and actions.size(view)<=65536
            checks.append(dict(before=turn,original_request=call["body_sha256"],legacy=delivered,
                               exact=eid,delta=value["paired_delta"],bytes=actions.size(data),digest=digest(value)))
    return dict(pin=pin,batch=digest(batch),simulation=True,checks=checks)


if __name__=="__main__":
    print(json.dumps(replay(),indent=2))
