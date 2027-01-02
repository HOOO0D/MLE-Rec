"""Reconstruct winners and verify campaign, measurement and validation receipts."""
from dataclasses import asdict

from .. import method_evidence, study_runner
from ..p7_integrity import baseline, integrity
from ..schemas import fingerprint, require
from ..skills import digest
from ..study_runner import read
from .assignment import resolve
from .design import VERSION


def _verify_cell(root, spec, task, cell):
    from copy import deepcopy
    from ..policy import PromotionPolicy
    from ..verification import confirmation, preliminary
    from ..storage import Store
    t,study,cfg,replies = resolve(spec,task,cell)
    folder = study_runner.directory(root,cell)/cell["id"]
    if "runtime" in spec:
        from .. import live_protocol
        live_protocol.check_root(root,folder)
        preliminary, confirmation = live_protocol.complete_search, live_protocol.full_confirmation
    store = Store(folder)
    try:
        actual,state = store.load()
        rows = store.history()
    finally:
        store.db.close()
    require(actual==t and state["study"]==study and state.get("replies")==replies
            and state["inputs"]==spec["inputs"] and state["environment"]==spec["code"]["environment"]
            and state["protocol_hash"]==digest([state["inputs"],asdict(t),state["environment"]])
            and state["status"] in ("COMPLETED","FAILED") and state["active"] is None
            and state["campaign"]==read(folder/"campaign_spec.json")
            and digest(state["campaign"])==state["campaign_hash"]
            and state["campaign"]["comparison_hash"]==digest(study)
            and rows and len(rows)==state["iterations"]+1,"incomplete or changed campaign")
    champion = None
    stamps = []
    for i,row in enumerate(rows):
        require(row["iteration"]==i and row["experiment_id"]==f"{t.campaign_id}-{i:04d}"
                and row["protocol_hash"]==state["protocol_hash"] and row["phase"]=="COMPLETED"
                and row["parent_iteration"]==(champion["iteration"] if champion else None)
                and row["parent_commit"]==(champion["git_commit"] if champion else None),"broken lineage")
        if spec.get("diagnostics"):
            from ..observations import verify
            verify(folder, state, row)
        if spec.get("training_method"):
            from ..p7_integrity import sampling_integrity
            sampling_integrity(folder,t,row,champion)
        if spec.get("method_evidence") and i:
            if "runtime" in spec:
                from .. import paper_evidence
                paper_evidence.verify(folder,row,spec)
            else:
                method_evidence.verify(folder,row,spec)
        if "runtime" in spec:
            live_protocol.audit_rejection(t, row, champion, rows[:i])
        if row["promotion_status"] in ("BASELINE","PROMOTED"):
            require(bool(i)==bool(champion),"missing baseline")
            require(all(row["verification"][g]["status"]=="PASS" for g in ("G0","G1","G2","G3","G4")),
                    "incomplete promotion gates")
            copy = deepcopy(row)
            preliminary(t,copy,champion)
            decision,_ = PromotionPolicy(t).decide(copy,champion)
            require(decision==row["promotion_status"] and copy["primary_metric"]==row["primary_metric"],
                    "invalid promotion")
            confirmation(t,copy,champion,decision)
            stamps.append(integrity(folder,t,row,champion))
            if not i:
                require(read(root/"baseline.json")==baseline(folder,row),"starting point changed")
            champion=row
    index = champion["iteration"] if champion else None
    require(state["champion"]==index and (champion or state["status"]=="FAILED"),"invalid winner")
    summary = read(folder/"campaign_summary.json")
    if spec.get("training_method"):
        require(summary["training_methods"]==[{k:r.get(k) for k in ("experiment_id","parent_method_sha256",
                "method","method_sha256")} for r in rows], "sampling report integrity")
    require(summary["status"]==state["status"] and summary["fingerprint"]==state["campaign_hash"]
            and summary["champion"]["primary_metric"]==(champion or {}).get("primary_metric")
            and summary["champion"]["experiment_id"]==(champion or {}).get("experiment_id"),
            "campaign report drift")
    base = folder.parent
    reports = [folder/"campaign_summary.json",folder/"budget_ledger.json"]
    reports.extend(p for p in (base/"study_result.json",base/"study_reservation.json") if p.exists())
    evidence = {p.relative_to(base).as_posix():fingerprint(p) for p in reports}
    for db in sorted((base/"studies").glob("*/*/*/harness.sqlite3")):
        evidence[db.relative_to(base).as_posix()] = digest(study_runner.history(db.parent))
    winner = dict(index=index,history=digest(rows),champion=digest(champion),
                             state=digest(state),lineage=digest(stamps),reports=digest(evidence))
    if "runtime" in spec:
        winner.update(live_protocol.closure(folder,t,study,cfg,spec,cell,state,rows))
    if "decision" in spec:
        from .. import research_trace
        require(not state["skill_snapshot"] and not state["used_studies"] and not (base/"studies").exists()
                and not (base/"study_result.json").exists() and not (base/"study_reservation.json").exists(),
                "unexpected P20 skill treatment")
        winner["research_trace"] = digest(research_trace.report(base, cell, rows))
    if "skill_cycle" in spec:
        from .. import paired_cycle
        from ..cycle_policy import verify_followup
        outcome = paired_cycle.verify(base,folder,t,study["comparison"],spec,state)
        verify_followup(rows,state)
        winner["skill_cycle"] = digest(outcome)
    return winner


def closure(root, spec, task):
    """Replay each cell from durable evidence before issuing or accepting a seal."""
    winners = {cell["id"]: _verify_cell(root, spec, task, cell) for cell in spec["cells"]}
    return dict(version=VERSION, batch=digest(spec), winners=winners)


def sealed(root,expected):
    spec,task = study_runner.load(root)
    require(spec["version"]==VERSION and (root/"sealed.json").is_file(),"unsealed P7 batch")
    receipt = read(root/"sealed.json")
    require(digest(receipt)==expected and receipt==closure(root,spec,task),"seal mismatch")
    return spec,task,receipt
