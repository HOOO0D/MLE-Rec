"""P15 checker behavior only. Full CLI acquisition uses a fresh root outside pytest."""
from copy import deepcopy
import json
import subprocess

import pytest

from acceptance import p15_audit as audit


def test_matrix_registry_and_scope(tmp_path):
    matrix = audit.read(audit.MATRIX)
    assert len(matrix["tasks"])==17
    for task in matrix["tasks"]:
        assert all(task[k] for k in ("initial","intent","allowed","expected","reject","evidence",
                                     "owner","depends","exit","freeze"))
    result = audit.run_checks(tmp_path,matrix,"reservation")
    assert list(result)==["reservation"]
    assert result["reservation"]["status"]=="BLOCKED"
    assert result["reservation"]["finding"]=="NOT_CONNECTED"
    with pytest.raises(ValueError, match="unknown task"):
        audit.run_checks(tmp_path,matrix,"not-a-task")
    matrix["tasks"].append(matrix["tasks"][0])
    with pytest.raises(ValueError,match="registry"):
        audit.run_checks(tmp_path,matrix)


def test_missing_is_not_a_known_gap(tmp_path):
    item = audit.run_checks(tmp_path,audit.read(audit.MATRIX),"observe")["observe"]
    assert item["finding"]=="MISSING_EVIDENCE" and item["status"]=="BLOCKED"
    with pytest.raises(FileNotFoundError):
        audit.history(tmp_path)
    assert list(tmp_path.iterdir())==[]


@pytest.mark.parametrize("mutation",["delete","replace"])
def test_replay_refuses_damaged_copy(tmp_path,mutation):
    for name in audit.FILES:
        file = tmp_path/name
        file.parent.mkdir(parents=True,exist_ok=True)
        file.write_text(json.dumps({"original":name}))
    stamp = audit.pin(tmp_path)
    audit.verify_pin(tmp_path,stamp)
    critical = tmp_path/"chain/interrupt.json"
    if mutation=="delete":
        critical.unlink()
    else:
        critical.write_bytes((tmp_path/"controls/verified.json").read_bytes())
    status,_ = audit.assess(lambda:audit.verify_pin(tmp_path,stamp))
    assert status==("MISSING_EVIDENCE" if mutation=="delete" else "INVALID_EVIDENCE")


def test_exact_rejection_only():
    def rejected():
        raise ValueError("forbidden BPR change")
    assert audit.refusal(rejected,"forbidden BPR change")=="forbidden BPR change"
    with pytest.raises(ValueError,match="unexpected rejection"):
        audit.refusal(rejected,"invalid proposal")
    with pytest.raises(ValueError,match="expected rejection"):
        audit.refusal(lambda:None,"forbidden BPR change")

    def failed():
        raise subprocess.CalledProcessError(1,"driver")
    assert audit.assess(lambda:audit.refusal(failed,"forbidden BPR change"))[0]=="EXECUTION_FAILED"


def test_arbitrary_failure_is_not_a_seal_check():
    rows = [dict(command="--vault",entry="p7_final.py",exit=1,expected="unknown error")]
    with pytest.raises(ValueError,match="wrong refusal"):
        audit.check_commands(rows)


def test_resume_checks_prefix_and_submission(tmp_path):
    def row(n):
        return dict(actions=[dict(name=k) for k in ("memory","search","read","submit")],
                    submission=True,trials=[1],llm_calls=list(range(n)))
    rows = [{},row(5),row(5),row(6)]
    state = dict(interventions=[dict(action="resume",iteration=2)],status="COMPLETED",calls=16)
    before = dict(active=2,calls=8,completed=audit.digest(rows[:2]),
                  steps=audit.digest(rows[2]["actions"][:3]),bills=audit.digest(rows[2]["llm_calls"][:3]))
    audit.check_resume(before,rows,state)
    changed = deepcopy(rows)
    changed[2]["llm_calls"][1] = 7
    with pytest.raises(ValueError,match="prefix"):
        audit.check_resume(before,changed,state)
    rows[2]["actions"].append(dict(name="submit"))
    with pytest.raises(ValueError,match="duplicate"):
        audit.check_resume(before,rows,state)


def test_advance_requires_actual_change_and_gates():
    change = dict(file="bpr_mf.py",variable="INIT_STD",value=.03)
    replies = [{},dict(actions=[dict(parameters=dict(change=change))])]
    trials = [dict(seed=i) for i in (42,43,44)]
    row = dict(change=change,structured_proposal=dict(change=change),
               numeric_settings={"bpr_mf.py":{"INIT_STD":.03}},parent_iteration=0,
               promotion_status="PROMOTED",score_spec="same",trials=trials,confirmation=trials,
               verification={f"G{i}":dict(status="PASS") for i in range(5)})
    rows = [dict(score_spec="same"),{},row,dict(parent_iteration=2)]
    audit.check_promotion(rows,replies)
    bad = deepcopy(rows)
    bad[2]["score_spec"]="invented"
    with pytest.raises(ValueError,match="attribution"):
        audit.check_promotion(bad,replies)
    row["verification"]["G4"]["status"]="FAIL"
    with pytest.raises(ValueError,match="attribution"):
        audit.check_promotion(rows,replies)


def test_no_overwrite_of_existing_root(tmp_path):
    with pytest.raises(FileExistsError):
        audit.collect(tmp_path)
    assert not list(tmp_path.iterdir())
