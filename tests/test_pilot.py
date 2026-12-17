"""P6.7 accounting and provenance fixtures. No provider, GPU, or research claims."""
import csv
import sqlite3

import pytest

from acceptance.pilot_plan import DOC, api_budget, fixed_parent, generate, read, save
from acceptance.pilot_audit import audit, behavior, check_block, memory_trace, summarize
from mle_rec.ablation import GROUPS
from mle_rec.schemas import dump, fingerprint
from mle_rec.skills import digest


def test_blocked_dry_run(tmp_path):
    history = read(DOC/"p67/evidence/history.json")
    plan = generate(tmp_path/"report",history)
    assert plan["status"]=="BLOCKED" and not plan["live"] and plan["task"] is None
    assert plan["evidence"]["wins_random"]==2 and plan["evidence"]["wins_mostpop"]==0
    with (tmp_path/"report/budget.csv").open() as f:
        rows = list(csv.DictReader(f))
    assert len(rows)==24 and {r["group"] for r in rows}=={"G0","G1","G2"}
    assert all(r["api_usd"]==("0" if r["group"]=="G0" else "") for r in rows)
    with pytest.raises(FileExistsError):
        generate(tmp_path/"report",history)
    with pytest.raises(ValueError):
        generate(tmp_path/"bad",history,[float("nan"),1])


def test_l1_no_patch_charges():
    h = read(DOC/"p67/evidence/history.json")
    cost = api_budget(h,5,"G1",[1,2])
    assert (cost["requests"],cost["input_tokens"],cost["output_tokens"])==(10,77950,3981)
    assert cost["api_usd"]==pytest.approx(.085912)
    assert api_budget(h,10,"G2",None)["retry_scenario_requests"]==30
    assert api_budget(h,10,"G0",None)["api_usd"]==0
    assert fixed_parent(1101,5)["draws"]==fixed_parent(1101,10)["draws"][:5]
    assert len(fixed_parent(1101,5)["menu"])==7


def test_memory_distinguishes_retrieved_visible_cited_and_effect():
    prior = [dict(experiment_id=k,iteration=i) for i,k in enumerate(("base","a","b","c"))]
    row = dict(memory_retrieval=dict(references=["a","b","c"]),parent_experiment_id="c",
               structured_proposal=dict(novelty_check=dict(related_experiment_ids=["a","b","c"])))
    view = dict(retrieved_memory=dict(experiments=[dict(id="a"),dict(id="c")]),
                recent_experiments=[dict(experiment_id="base")])
    result = memory_trace(row,view,prior)
    assert result["retrieved_references"]==["a","b","c"]
    assert result["provided"]==["a","base","c"] and result["cited"]==["a"]
    assert result["influenced"]=="UNKNOWN"
    assert memory_trace(row,None,prior)["cited"] is None
    with pytest.raises(ValueError,match="leakage"):
        behavior(row,prior,view,"G1",1)


def record(i, status, score, parent="p"):
    return dict(iteration=i, experiment_id=f"e{i}", phase="COMPLETED", parent_commit=parent,
        proposal_status="PROPOSED", promotion_status=status, primary_metric=score, gpu_seconds=2,
        peak_gpu_memory=20, trials=[] if score is None else [dict(seed=42,metrics={"NDCG@10":score})],
        verification={}, confirmation=[], attempts=[], llm_calls=[], protocol_hash="abc")


def test_measurement_denominators_and_parent_changes(tmp_path):
    menu = fixed_parent(1101,5)["menu"]
    rows = [record(0,"BASELINE",.1),record(1,"REJECTED",.09),record(2,"REJECTED",None),
            record(3,"PROMOTED",.11),record(4,"REJECTED",.1,"new")]
    for i,r in enumerate(rows[1:]):
        path = tmp_path/r["experiment_id"]/"view.json"
        path.parent.mkdir()
        save(path,dict(legal_changes=menu))
        r.update(change=menu[[0,0,1,0][i]],delta=[-.01,None,.01,-.01][i],
                 research_contexts=[dict(file=path.name,sha256=fingerprint(path))])
    rows[2]["llm_calls"]=[dict(status="UNKNOWN_AFTER_INTERRUPT")]
    report = summarize(tmp_path,rows,"G1",1101)
    m = report["metrics"]
    assert m["valid_candidates"]==3 and m["exact_duplicate_rate"]==.25
    assert m["near_duplicate_rate"]==.5 and m["positive_validation_rate"]==1/3
    assert m["promotion_rate"]==.25 and m["first_improvement_device_seconds"]==8
    assert m["input_tokens"] is None and m["cost_per_valid_candidate"] is None
    assert report["proposals"][1]["repeated_failures"]==["e1"]
    assert [r["space"]["remaining_unmeasured"] for r in report["proposals"]]==[6,6,5,6]
    assert report["curve"][-1]["best_so_far_ndcg10"]==.11
    path.write_text("{}")
    with pytest.raises(ValueError,match="context mismatch"):
        summarize(tmp_path,rows,"G1",1101)


def block():
    return dict(live=True, task=dict(mutation_policy={"level":"L1"},backbone_name="SASRec",
        primary_metric="NDCG@10",metric_direction="maximize"), groups=GROUPS, search_seeds=[1],
        cells=[dict(id=g+"_1",group=g,seed=1,variant=None) for g in ("G0","G1")],
        wall=3600, transfer={}, sampling={}, inputs={})


def test_no_offline_or_unpaired_evidence():
    spec = block()
    check_block(spec)
    for bad in [dict(spec,live=False), dict(spec,search_seeds=[1,2]), dict(spec,cells=spec["cells"][:1])]:
        with pytest.raises(ValueError):
            check_block(bad)
    spec["cells"][0]["seed"]=3
    with pytest.raises(ValueError):
        check_block(spec)


def test_partial_block_stays_inconclusive(tmp_path):
    spec = block()
    save(tmp_path/"batch.json",spec)
    save(tmp_path/"freeze.json",dict(sha256=digest(spec)))
    folder = tmp_path/"arms/G0_1/G0_1"
    folder.mkdir(parents=True)
    arm = dict(GROUPS["G0"],search_seed=1,sampling={})
    state = dict(status="PAUSED",active=0,seconds=0,calls=0,inputs={},
        study=dict(batch=digest(spec),comparison=arm,skills=[]),campaign=dict(max_wall_seconds=3600))
    state["campaign"]["comparison_hash"] = digest(state["study"])
    state["campaign_hash"] = digest(state["campaign"])
    task = dict(spec["task"],campaign_id="G0_1",provider="local_policy")
    db = sqlite3.connect(folder/"harness.sqlite3")
    db.executescript("""
        CREATE TABLE campaign (id, spec, state);
        CREATE TABLE experiments (iteration, record);
        CREATE TABLE events (id, at, experiment, phase, action, details);
        INSERT INTO events VALUES (1,'t',NULL,'PAUSED','pause','{}');
    """)
    db.execute("INSERT INTO campaign VALUES (1,?,?)",(dump(task),dump(state)))
    db.commit()
    db.close()
    report = audit(tmp_path)
    assert report["inference"]=="INCONCLUSIVE" and report["arms"]["G1"]["status"]=="NOT_RUN"
    assert report["arms"]["G0"]["events"][0]["action"]=="pause"
    assert report["arms"]["G0"]["metrics"]["promotion_rate"] is None
    (tmp_path/"batch.json").write_text("{}")
    with pytest.raises(ValueError,match="changed"):
        audit(tmp_path)
