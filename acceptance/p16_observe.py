"""CPU synthetic acceptance. Exact tensor bytes, scores and gates, no tolerance."""
from argparse import ArgumentParser
from contextlib import redirect_stdout
from dataclasses import replace
from io import StringIO
from math import isclose
from pathlib import Path
import sys
from unittest.mock import patch

import study_runner as cli
from acceptance.p14_study import fixture
from mle_rec import actions, retrieval, v15
from mle_rec.agent import OfflineReplies
from mle_rec.campaign import CampaignSpec
from mle_rec.diagnostics import P7_VERSION
from mle_rec.harness import Harness
from mle_rec.memory import size
from mle_rec.p7_integrity import baseline
from mle_rec.schemas import dump, require, write
from mle_rec.skills import digest
from mle_rec.storage import Store
from mle_rec.study_runner import history, checkpoint, read


def ordinary(base, task):
    task = replace(task, collect_diagnostics=True, max_iterations=1, campaign_id="ordinary")
    config = CampaignSpec("Study paired Search changes.", 1800, stage="OFFLINE", skill_mode="STATIC",
        retrieval=retrieval.policy(dict(version=retrieval.VERSION, mode="legacy")),
        actions=dict(version=actions.VERSION, diagnostics=P7_VERSION))
    replies = v15.replies_for(task, dict(space="fixed", active=True, snapshot=False, evolve=False,
                                         diagnostics=P7_VERSION), None)
    h = Harness.initialize(base, task, config=config, replies=replies)
    require(h.run("baseline")["status"]=="READY", "ordinary baseline")
    require(h.run("run")["status"]=="COMPLETED", "ordinary campaign")
    row = history(h.root)[1]
    require(row.get("submission") and row["actions"][1]["status"]=="OK" and row["trials"],
            "ordinary observation failed")
    return dict(experiment=row["experiment_id"], evidence=row["actions"][1]["delivered"],
                submission=row["submission"], trials=len(row["trials"]))


def study(base, enabled):
    public = base/"public"
    root = base/("on" if enabled else "off")
    cell = "Active_17"
    folder = root/"arms"/cell/cell

    def invoke(*args):
        buf = StringIO()
        with patch.object(sys, "argv", ["study_runner.py", "--root", str(root), *map(str,args)]), redirect_stdout(buf):
            cli.main()
        print(root.name,args[0],buf.getvalue().strip()[:100],flush=True)
        return buf.getvalue().strip()

    invoke("freeze", public/"task.json", "--protocol", "p7-v15", "--scripted", "--groups", "Active",
           "--seeds", 17, "--rounds", 2, "--commitment", public/"commitment.json",
           *(["--diagnostics",P7_VERSION] if enabled else []))
    original, save = OfflineReplies.complete, Store.save
    views = []

    def capture(self, operation, context):
        if operation == actions.OP:
            views.append(dict(iteration=self.state["active"], step=context["step"], sha256=digest(context),
                              size=size(context), evidence=context["action_evidence"],
                              memory=[x["id"] for x in context["retrieved_memory"].get("experiments",[])]))
            require(("observation_protocol" in context)==enabled, "unexpected prompt")
        return original(self, operation, context)

    class Interrupted(KeyboardInterrupt):
        pass

    def interrupt(db, state, row, event, **details):
        save(db, state, row, event, **details)
        if event=="action_observed" and row["iteration"]==1 and row["actions"][-1]["name"]=="diagnose":
            raise Interrupted

    with patch.object(OfflineReplies, "complete", capture):
        if enabled:
            try:
                with patch.object(Store, "save", interrupt):
                    invoke("run", cell)
            except Interrupted:
                state, rows = checkpoint(folder), history(folder)
                before = dict(calls=state["calls"], baseline=digest(rows[0]), steps=digest(rows[1]["actions"]),
                              bills=digest(rows[1]["llm_calls"]), seconds=state["seconds"])
                write(root/"interrupt.json", dump(before))
            else:
                raise RuntimeError("interrupt not reached")
            invoke("run", cell, "--resume")
        else:
            invoke("run", cell)
    write(root/"views.json",dump(views))
    rows = history(folder)
    state = checkpoint(folder)
    require(len(rows)==3 and state["status"]=="COMPLETED" and all(r["trials"] for r in rows), "incomplete run")
    receipts = [s for r in rows for s in r.get("actions",[]) if s["name"]!="submit"]
    profile = rows[0].get("preparation",{}).get("train_profile")
    require(bool(profile)==enabled, "profile switch")
    worker = sum(a["seconds"] for r in rows for a in r["attempts"])
    tools = sum(s["seconds"] for s in receipts)
    setup = profile["seconds"] if profile else 0
    require(isclose(state["seconds"],worker+tools+setup,rel_tol=1e-12), "budget drift")
    db = Store(folder)
    try:
        events = dict(db.db.execute("SELECT action,count(*) FROM events GROUP BY action"))
    finally:
        db.db.close()
    require(events["source_reserved"]==events["source_settled"]==len(receipts)+int(enabled)
            and events["action_observed"]==len(receipts), "duplicate observation")
    if enabled:
        require(before["baseline"]==digest(rows[0]) and before["steps"]==digest(rows[1]["actions"][:2])
                and before["bills"]==digest(rows[1]["llm_calls"][:2])
                and state["calls"]==sum(len(r.get("llm_calls",[])) for r in rows), "duplicate charges")
    else:
        require(not state.get("profile_files") and not list(folder.glob("*/*/diagnostics.json"))
                and not any(r.get("diagnostics") for r in rows), "implicit diagnostics")
    for row in rows[1:]:
        steps = row["actions"]
        calls = [v for v in views if v["iteration"]==row["iteration"]]
        expected = ["memory"] + ((["compare"] if row["iteration"]==2 else [])+["diagnose"] if enabled else [])
        require([s["name"] for s in steps]==expected+["submit"] and steps[-1]["status"]=="SUBMITTED"
                and [s["input"] for s in steps]==[v["sha256"] for v in calls], "provider input mismatch")
        archived = read(folder/row["experiment_id"]/"research_context_actions.json")
        require(digest(archived)==calls[-1]["sha256"], "archive mismatch")
        if row["iteration"]==2:
            require(rows[1]["experiment_id"] in calls[-1]["memory"], "missing prior episode")
        if enabled:
            for step in steps[1:-1]:
                key, = step["delivered"]
                require(step["status"]=="OK" and calls[-1]["evidence"][key]["value"]==step[step["name"]]["result"]
                        and size(step[step["name"]]["result"])<=8192, "missing or clipped observation")
            require(key in row["structured_proposal"]["hypothesis"]["evidence_ids"], "uncited observation")
    seal = invoke("seal")
    require(len(seal)==64, "missing seal")
    invoke("report", "--output",base/(root.name+"-report"))
    records = []
    for row in rows:
        ids = [(a["stage"],a["seed"]) for a in row["attempts"]]
        require(len(ids)==len(set(ids)), "duplicate job")
        records.append(dict(baseline(folder,row), change=row.get("change"), decision=row["promotion_status"],
                            gates={k:v["status"] for k,v in row["verification"].items()}))
    write(root/"records.json", dump(records))
    return dict(seal=seal, calls=state["calls"], views=len(views), records=digest(records),
                actions=[[s["name"] for s in row["actions"]] for row in rows[1:]],
                protocol=state["protocol_hash"], seconds=state["seconds"], worker=worker,
                tools=tools, setup=setup, observations=events["action_observed"])


def run(base):
    base.mkdir(parents=True,exist_ok=False)
    task = fixture(base)
    write(base/"criteria.json",dump(dict(tensor_bytes="exact", metrics_tolerance=0, gates="exact",
                                        seeds=task.random_seeds)))
    on = study(base,True)
    off = study(base,False)
    require(on["records"]==off["records"] and on["protocol"]!=off["protocol"], "off/on drift")
    report = dict(on=on,off=off,ordinary=ordinary(base/"campaign",task))
    write(base/"summary.json",dump(report))
    print(dump(report))


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    run(parser.parse_args().root.resolve())
