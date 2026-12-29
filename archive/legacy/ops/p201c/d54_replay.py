"""Read-only D5.4 audit. Use archived contexts and synthetic replies, never a real transport."""
from hashlib import sha256
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import d54_build as build

CASES = [
    ("j53-4867882341", 4, "PREDICTION_VERDICT", "p201d53",
     "b823d202d540c3e22c0d09ffb97ffdac37e257e5bcdd502fb9f2c0ae47d5cc5c"),
    ("j531-b70fe75c98", 3, "NEGATIVE_EVIDENCE", "p201d531",
     "a9d2080ed24947b468e2b63c5ff1a1b83e8fa41b6ab0cb6cb002b2bd7ea35b62"),
]


def replay(name, iteration, code, folder, pin):
    from mle_rec import deepseek, egress, live_budget, ablation, context
    from mle_rec.skills import digest
    from mle_rec.schemas import require

    root = build.ROOT
    archived = (root/"docs"/folder/"live_evidence_1225.json").read_bytes()
    require(sha256(archived).hexdigest() == pin, "changed evidence")
    evidence = json.loads(archived)
    base = root/"runs"/name/"C"
    require(digest(json.loads((base/"batch.json").read_bytes())) == evidence["batch"], "batch drift")
    run = base/"arms/LIVE-C_17/LIVE-C_17"
    state, rows = live_budget._read(run/"harness.sqlite3")
    row = rows[iteration]
    require(state["status"] == "PAUSED" and row["phase"] == "REFLECTION" and
            row["llm_calls"][-1]["failure_code"] == code and not row.get("structured_reflection"),
            "changed historical failure")
    binding = row["reflection_context"]
    path = run/row["experiment_id"]/binding["file"]
    require(path.resolve().parent == run/row["experiment_id"] and
            sha256(path.read_bytes()).hexdigest() == binding["sha256"], "changed context")
    ctx = json.loads(path.read_bytes())
    # Project the archived live P7 view. No Provider, reservation or POST.
    view = egress.outbound(deepseek.REFLECT, ctx, "LIVE-C", "main", True, ablation.BPR_SPACE)
    shape = json.loads(deepseek.instruction(deepseek.REFLECT, view).split("JSON template: ")[1])
    require("verdict" not in view["feedback"]["prediction_audit"], "answer leakage")
    reply = dict(OBSERVED_FACT=[int(next(iter(view["evidence_index"])))],
                 HYPOTHESIS="An alternative explanation remains possible.",
                 INTERPRETATION="Synthetic fixture for checking the contract.",
                 INCONCLUSIVE="No causal conclusion.", prediction_verdict="INSUFFICIENT_EVIDENCE")
    if view.get("may_learn"):
        reply.update(negative_scope="LOCAL_ONLY", negative_reason="Synthetic scope for testing.",
                     induction_choice="REQUEST_INDUCTION", induction_reason="Synthetic choice for testing.")
    require(reply.keys() == shape.keys(), "unexpected field set")
    result = deepseek._validate(deepseek.REFLECT, view, reply, ctx)
    require(context.component_audit(result)["status"] == "COMPLETE", "valid control failed")
    if iteration == 4:
        del reply["prediction_verdict"]
    else:
        reply["negative_scope"] = "INVALID_SYNTHETIC_SCOPE"
    result = deepseek._validate(deepseek.REFLECT, view, reply, ctx)
    audit = context.component_audit(result)
    require(audit["status"] == "PARTIAL" and "request_skill" not in result and
            "INVALID_SYNTHETIC_SCOPE" not in json.dumps(result) and
            result["INCONCLUSIVE"] == reply["INCONCLUSIVE"], "unsafe partial result")
    return dict(batch=evidence["batch"], original_code=code, iteration=iteration, context=binding["sha256"],
                synthetic_error=result["assessment_errors"], control="COMPLETE", synthetic_audit=audit)


def audit(tmp, folder):
    import sqlite3
    from mle_rec import live_budget, live_cycle, research_trace, study_runner as runner
    from mle_rec.skills import digest
    from hashlib import sha256
    p=tmp/folder
    report=p/"report/development.json"
    d=json.loads(report.read_bytes())
    c,=d['campaigns']
    assert d['live'] is False and c['synthetic']
    assert digest(runner.read(p/'b/batch.json'))==d['batch']
    assert digest(runner.read(p/'b/sealed.json'))==d['seal']
    b=c['budget']
    assert not any(b[k] for k in ('unknown','reserved_calls','blocked','overrun'))
    assert b['calls']==len(b['receipts'])<=73
    assert all(not x['live'] and x['status']=='OK' and x['settlement']=='ESTIMATED' for x in b['receipts'])
    arm=p/"b/arms/LIVE-C_17"
    cell=arm/"LIVE-C_17"
    state,rows=live_budget._read(cell/'harness.sqlite3')
    assert state['status']=='COMPLETED' and len(rows)==7
    with sqlite3.connect((arm/'knowledge.sqlite3').as_uri()+'?mode=ro',uri=True) as db:
        episodes={i:json.loads(y) for i,y in db.execute('select iteration,interpretation from episodes where campaign=?',('LIVE-C_17',))}
    assert set(episodes)==set(range(7))
    records=[]
    for r in rows[1:]:
        i=r['iteration']
        research_trace.check_calls(state,r)
        live_cycle.check_views(cell,state,r)
        a=r['research_trace'].get('reflection_audit')
        assert episodes[i].get('structured_reflection')==r.get('structured_reflection')
        calls=[x for x in r['llm_calls'] if x['operation']=='reflect_enhanced']
        assert len(calls)==int(a is not None)
        if a:
            assert calls[0]['reflection_audit']==a
            assert 'DISCARD_THIS_INVALID_SCOPE' not in json.dumps(episodes[i])
        records.append(dict(i=i,decision=r['promotion_status'],reflection_calls=len(calls),
            status=a['status'] if a else 'NO_REFLECTION',
            errors=r.get('structured_reflection',{}).get('assessment_errors',{}),
            archived=True,induction_authorized=r.get('structured_reflection',{}).get('request_skill') is True))
    if folder.startswith('test_d54'):
        assert [x['i'] for x in records if x['status']=='PARTIAL']==[1,3]
        assert not records[2]['induction_authorized'] and records[4]['induction_authorized']
        assert [x['iteration'] for x in b['receipts'] if x['operation']=='learn_skill_enhanced']==[5]
        assert c['validation_comparison']['comparable']
    return dict(path=folder,batch=d['batch'],seal=d['seal'],
        report_sha256=sha256(report.read_bytes()).hexdigest(),simulated=b['calls'],
        windows=[x['status'] for x in c['induction_windows']],validation=c['validation_phase'],
        decision=c['study_decision'],records=records)

def evidence(pin, tests=None):
    result = dict(candidate=pin, replay=[replay(*args) for args in CASES])
    if tests is not None:
        import re
        if not re.fullmatch(r"t54[0-9a-f]{6}", tests):
            raise ValueError("expected offline pytest directory name")
        tmp = build.ROOT / "runs" / tests
        if tmp.resolve() != tmp or not tmp.is_dir() or not __debug__:
            raise ValueError("expected local test output with assertions enabled")
        cases = ["test_d54_partial_resume0", "test_d5_cycle_False_0",
                 "test_d5_cycle_True_0", "test_d52_late_cycle0"]
        result.update(offline_root=tests, campaigns=[audit(tmp, name) for name in cases])
    return result


if __name__ == "__main__":
    pin = build.build()
    print(json.dumps(evidence(pin, *sys.argv[1:]), indent=2))

