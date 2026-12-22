"""P19 offline CPU Study: collect in a new short root, or audit with an independently saved PIN."""
from argparse import ArgumentParser
from contextlib import closing
import json
from math import isclose
from pathlib import Path
import socket
import sqlite3
from unittest.mock import patch

from acceptance.p17_sampler import fixture
from acceptance.p18_evidence import invoke  # calls study_runner.main with a temporary CLI argv
from mle_rec import actions, campaign, paired_cycle, study, v15, v15_report
from mle_rec.memory import Memory, scope_of
from mle_rec.p7_integrity import baseline
from mle_rec.schemas import TaskSpec, dump, fingerprint, require, write
from mle_rec.skills import digest
from mle_rec.statistical_analysis import collect
from mle_rec.study_runner import checkpoint, directory, history, read


CELL = paired_cycle.CELL
STAGES = ("reserved", "a_done", "b_running", "decided", "activated")


def _query(path, sql):
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
        return db.execute(sql).fetchall()


def _study(base):
    db = base/"knowledge.sqlite3"
    reports = _query(db, "SELECT report FROM studies")
    events = _query(db, "SELECT status,snapshot FROM skill_events ORDER BY rowid")
    require(len(reports) <= 1, "multiple paired studies")
    return json.loads(reports[0][0]) if reports else None, events


def _folders(base, uid, arms):
    folders = {"main": base/CELL["id"]}
    for name in arms:
        folders[name] = base/"studies"/uid/name/f"v{uid}{name}"
    return folders


def _witness(stage, report, events, histories):
    # Hash the actual committed rows, not just the counts or a phase marker. Each
    # prefix must still be present byte-for-byte (canonical JSON) after recovery.
    return dict(stage=stage, phase=report["phase"], decision=report["decision"],
                study_id=report["study_id"], report_sha256=digest(report),
                statuses=[s for s, _ in events], events_sha256=digest(events),
                prefixes={k: dict(iterations=len(rows)-1, history_sha256=digest(rows),
                                  calls=sum(r["provider_calls"] for r in rows),
                                  seconds=sum(r["gpu_seconds"] for r in rows))
                          for k, rows in histories.items()})


def _capture(root, stage):
    base = directory(root, CELL)
    report, events = _study(base)
    marker = read(base/"study_reservation.json")
    uid = marker["study_id"]
    path = base/"studies"/uid
    require(report["phase"] == stage.upper() and report["study_id"] == uid and
            marker["plan_sha256"] == digest(read(path/"plan.json")) and
            not (base/"study_result.json").exists() and not (path/"report.json").exists(),
            "not at the committed pre-publication boundary")
    folders = _folders(base, uid, [k for k in ("A", "B") if (path/k).is_dir()])
    histories = {k: history(folder) for k, folder in folders.items()}
    parent = checkpoint(folders["main"])
    require(parent["status"] == "READY" and parent["iterations"] == 3 and
            not parent["skill_snapshot"] and not parent["used_studies"], "early follow-up")
    if stage == "b_running":
        child = checkpoint(folders["B"])
        require(child["status"] == "READY" and child["iterations"] == 1, "missing partial B receipt")
    dest = root/"interruptions"/(stage+".json")
    require(not dest.exists(), "repeated interruption")
    write(dest, dump(_witness(stage, report, events, histories)))
    print(root.name, "interrupted", stage, flush=True)


def _interrupted(root):
    class Interrupted(KeyboardInterrupt):
        pass

    def stop(stage):
        raise Interrupted(stage)

    (root/"interruptions").mkdir()
    with patch.object(paired_cycle, "checkpoint", stop):
        for i, expected in enumerate((*STAGES, None)):
            try:
                invoke(root, "run", CELL["id"], *(["--resume"] if i else []))
            except Interrupted as exc:
                require(expected is not None and exc.args == (expected,), "out-of-order paired checkpoint")
                _capture(root, expected)
            else:
                if not i:
                    outcome = read(directory(root, CELL)/"study_result.json")["outcome"]
                    require(outcome["decision"] == "NO_CANDIDATE", "missing reservation checkpoint")
                else:
                    require(expected is None, "missing recovery checkpoint")
                return


def _recovery(root, result, events, rows):
    path = root/"interruptions"
    stages = STAGES if result["arms"] else ()
    require(set(path.iterdir()) == {path/(s+".json") for s in stages}, "wrong interruption set")
    proofs = []
    if stages:
        plan = read(directory(root, CELL)/"studies"/result["study_id"]/"plan.json")
        for i, stage in enumerate(stages):
            prefixes = {"main": rows["main"][:4]}
            if i >= 1:
                prefixes["A"] = rows["A"]
            if i >= 2:
                prefixes["B"] = rows["B"][:2] if i == 2 else rows["B"]
            if i < 3:
                arms = {"A": result["arms"]["A"]} if i else {}
                report = dict(plan, phase=stage.upper(), arms=arms)
                prior = events[:2]
            else:
                report = dict(result, phase=stage.upper())
                prior = [e for e in events if e[0] != "ACTIVE"] if stage == "decided" else events
            proof = _witness(stage, report, prior, prefixes)
            require(digest(read(path/(stage+".json"))) == digest(proof), "changed prefix at "+stage)
            proofs.append(proof)
    return proofs


def _budget(folder, task, state, rows):
    ledger = read(folder/"budget_ledger.json")
    events = _query(folder/"harness.sqlite3", "SELECT experiment,action,phase,details FROM events ORDER BY id")
    ids = [r["experiment_id"] for r in rows]
    calls = [dict(c, iteration=r["iteration"]) for r in rows for c in r.get("llm_calls", [])]
    require([e for e,a,_,_ in events if a == "created"] == ids ==
            [e for e,a,p,_ in events if a == "transition" and p == "COMPLETED"] and
            [json.loads(d)["directory"] for _,a,_,d in events if a == "reserve"] ==
            [j["directory"] for r in rows for j in r["attempts"]] and
            [json.loads(d)["number"] for _,a,_,d in events if a == "provider_call"] ==
            [c["id"] for c in calls] == list(range(1, state["calls"]+1)) and
            [json.loads(d)["step"] for _,a,_,d in events if a == "action_reserved"] ==
            [s["id"] for r in rows for s in r.get("actions", [])], "repeated or missing experiment/charge")
    for row in rows:
        jobs = row["attempts"]
        steps = row.get("actions", [])
        entries = row.get("llm_calls", [])
        tools = list(row.get("preparation", {}).values())
        tools += [s[name] for s in steps for name in ("memory", "skills", "diagnose", "compare") if name in s]
        seconds = sum(item["seconds"] for item in jobs + tools)
        require(not row["job"] and len({(j["stage"], j["seed"]) for j in jobs}) == len(jobs) and
                len({s["id"] for s in steps}) == len(steps) and not row.get("literature") and
                len({c["key"] for c in entries}) == len(entries) == row["provider_calls"] and
                all(c["model"] == "offline_reply" and c["status"] in ("LOCAL", "INVALID_RESPONSE") and
                    c["input_tokens"] == c["output_tokens"] == c["estimated_usd"] == 0 for c in entries) and
                all(not x["requests"] and not x.get("estimated") and 0 <= x["seconds"] <= x["limit"] for x in tools) and
                0 <= seconds <= task.gpu_budget["experiment_seconds"] and
                isclose(seconds, row["gpu_seconds"], abs_tol=1e-8), "duplicate or unresolved charge")
    require(ledger["entries"] == calls and ledger["totals"] == campaign.accounting(rows) and
            ledger["device_seconds"] == state["seconds"] and not state["source_meter"]["bytes"] and
            isclose(sum(r["gpu_seconds"] for r in rows), state["seconds"], abs_tol=1e-8) and
            ledger["wall_seconds"] == state["ended_at"] - state["started_at"], "budget ledger drift")
    limits = dict(iterations=task.max_iterations, calls=task.llm_call_budget, seconds=task.gpu_budget["campaign_seconds"],
                  wall=state["campaign"]["max_wall_seconds"], tokens=0, usd=0, requests=0)
    usage = dict(iterations=len(rows)-1, calls=len(calls), seconds=state["seconds"], wall=ledger["wall_seconds"],
                 tokens=ledger["totals"]["tokens"], usd=ledger["totals"]["estimated_usd"], requests=state["source_meter"]["requests"])
    remaining = {k: limits[k]-v for k,v in usage.items()}
    require(all(0 <= usage[k] <= limits[k] for k in limits), "campaign budget exceeded")
    return dict(limits=limits, usage=usage, remaining=remaining, events_sha256=digest(events), ledger_sha256=digest(ledger))


def _round(folder, row):
    steps = row.get("actions", [])
    provided = [s for step in steps if step.get("name") == "skills" and step["status"] == "OK"
                for s in step["skills"]["result"]]
    visible = [[s["skill_id"], s["version"]] for s in provided]
    exposure = row.get("skill_exposure") or {}
    submitted = [s for s in steps if s["status"] == "SUBMITTED"]
    require(len(submitted) == int(bool(row.get("submission"))), "duplicate submission")
    if submitted:
        path = folder/row["experiment_id"]/"research_context_actions.json"
        view = read(path)
        require(row["submission"] == actions.seal(row) and digest(view) == submitted[0]["input"] and
                fingerprint(path) == row["research_contexts"][-1]["sha256"] and
                view["active_skills"] == provided and row["skills_used"] == visible, "incorrect proposal exposure")
    return dict(iteration=row["iteration"], parent=row["parent_iteration"], method=row.get("method"),
                decision=row["promotion_status"], failure=row.get("failure_type"), metric=row["primary_metric"],
                gates={g:v["status"] for g,v in row["verification"].items()},
                measured_sha256=digest(baseline(folder, row)) if row["trials"] else None,
                jobs=[[j["stage"], j["seed"], j["status"]] for j in row["attempts"]],
                actions=[[s.get("name"), s["status"]] for s in steps], calls=row["provider_calls"],
                visible=visible, claimed=exposure.get("claimed", []))


def _campaign(folder, rows, batch):
    task = TaskSpec(**read(folder/"task.resolved.json"))
    state = checkpoint(folder)
    scope = scope_of(task, state)
    subject = dict(backbone=task.backbone_name, dataset=task.dataset_name, task=task.task_type)
    episodes = _query(folder.parent/"knowledge.sqlite3", "SELECT * FROM episodes ORDER BY iteration")
    require(state["study"]["batch"] == batch and len(episodes) == len(rows), "missing or foreign archive")
    for row, episode in zip(rows, episodes):
        require(episode[:-1] == Memory._episode_values(task, state, row, scope, subject) and
                read(folder/row["experiment_id"]/"record.json") == row, "archive/experiment mismatch")
    bill = _budget(folder, task, state, rows)
    receipt = dict(bill, campaign=task.campaign_id, archive_sha256=digest(episodes), history_sha256=digest(rows))
    # Child campaign names, commits, clocks and study IDs are run-specific. Match by
    # role and iteration; every time balance is reconciled within its own ledger.
    result = dict(scope=scope, seeds=task.random_seeds, status=state["status"], champion=state["champion"],
                  limits=bill["limits"], remaining={k:v for k,v in bill["remaining"].items() if k not in ("seconds", "wall")},
                  snapshot=[[s["skill_id"], s["version"]] for s in state["skill_snapshot"]],
                  rounds=[_round(folder, r) for r in rows])
    return receipt, result


def _check(root, seal, public):
    base = directory(root, CELL)
    spec = read(root/"batch.json")
    require(root.resolve() == root and spec["skill_cycle"] == "bootstrap-v1" and
            spec["cells"] == [CELL] and not spec["live"] and spec["task"]["dataset_name"] == "synthetic" and
            spec["task"] == dict(read(public/"task.json"), distill_interval=3) and
            spec["commitment"] == read(public/"commitment.json") and
            [Path(spec["task"][k]) for k in ("dataset_path", "validation_path", "confirmation_path")] ==
            [public/name for name in ("train.tsv", "search.tsv", "confirm.tsv")], "different public fixture or protocol")
    # closure also reconstructs induction, contracts, paired metrics/passes, activation,
    # publication and the follow-up skills tool receipt (including an abstention).
    spec, task, sealed = v15.sealed(root, seal)
    batch = digest(spec)
    outcome = read(base/"study_result.json")["outcome"]
    decision, arms = outcome["decision"], outcome["arms"]
    report, events = _study(base)
    require(sealed["winners"][CELL["id"]]["skill_cycle"] == digest(outcome) and
            (report == outcome if arms else report is None and decision == "NO_CANDIDATE"), "study outcome mismatch")
    folders = _folders(base, outcome.get("study_id"), arms)
    rows = {k:history(f) for k,f in folders.items()}
    main = rows["main"]
    ids = [r["experiment_id"] for group in rows.values() for r in group]
    require(len(ids) == len(set(ids)) and len(main) == 5 and digest(main[:4]) == outcome["source"],
            "missing follow-up, duplicate experiment or changed induction prefix")
    receipts, results = {}, {}
    for role, folder in folders.items():
        receipts[role], results[role] = _campaign(folder, rows[role], batch)
    require(len({r["scope"] for r in results.values()}) == 1, "scope drift")
    if arms:
        require(set(arms) == {"A", "B"} and outcome["phase"] == "PUBLISHED" and
                set(outcome["evidence"]) == {r["experiment_id"] for r in main[1:3]} and
                digest(main[3]["learned_output"]["method"]) == outcome["content_hash"], "unbound candidate")
        for key, field in (("limits", "total_budgets"), ("usage", "usage"), ("remaining", "remaining")):
            for k, v in outcome[field].items():
                require(isclose(receipts["A"][key][k]+receipts["B"][key][k], v, abs_tol=1e-8), "paired budget drift")
        if all(a["complete"] for a in arms.values()) and all(arms["A"][k] == arms["B"][k] for k in
                ("baseline", "baseline_sha256", "agent_fingerprint")):
            metrics = [study.metrics(rows[k], TaskSpec(**read(folders[k]/"task.resolved.json"))) for k in ("A", "B")]
            expected = "VALIDATED" if study.passes(*metrics) else "REJECTED"
        else:
            expected = "INCONCLUSIVE"
        require(decision == expected, "incorrect paired decision")
    dev = read(root.with_name(root.name+"-report")/"development.json")
    summary, = dev["campaigns"]
    extra = [r for k in sorted(arms) for r in rows[k]]
    expected = collect(base, CELL, task, {}, None)
    expected.update(trajectory=v15_report.curve(main, extra, spec["study_boundary"]),
                    skill_validation=v15_report.costs(extra),
                    abstentions=sum(r.get("proposal_status") in ("NO_OP", "INSUFFICIENT_EVIDENCE") and
                                    (not r.get("actions") or r["actions"][-1]["status"] == "ABSTAINED") for r in main))
    # The bootstrap report is a public projection, not the generic full development
    # record. Rebuild it from the sealed histories and Memory, allowing extra fields.
    projected = v15_report._bootstrap(base, CELL, main, expected, sealed["winners"][CELL["id"]])
    trace = projected["research_trace"]
    require(dev["seal"] == seal and dev["batch"] == batch and dev["live"] is False and
            all(summary[k] == v for k,v in projected.items()) and summary["paired_decision"] == decision and
            trace == [r["research_trace"] for r in main[1:]] and
            summary["next_round_visibility"] == results["main"]["snapshot"], "development trace or cost drift")
    proofs = _recovery(root, outcome, events, rows) if root.name == "r" else []
    receipt = dict(seal=seal, development_sha256=digest(dev), trace_sha256=digest(trace), receipts=receipts,
                   study_id=outcome.get("study_id"), usage=outcome.get("usage"), remaining=outcome.get("remaining"),
                   interruptions=proofs)
    result = dict(batch=batch, decision=decision, evidence=outcome.get("evidence", []),
                  skill_id=outcome.get("skill_id"), version=outcome.get("version"), content_hash=outcome.get("content_hash"),
                  lifecycle=[s for s,_ in events], campaigns=results,
                  research_trace=[{k:t[k] for k in ("experiment_id", "parent_experiment_id", "hypothesis_version",
                                  "cited_experiments", "observed", "skills", "open_questions", "next_step")} for t in trace])
    return receipt, result


def _audit(base, seals):
    public = base/"public"
    c, control = _check(base/"c", seals["c"], public)
    r, resumed = _check(base/"r", seals["r"], public)
    require(c["seal"] != r["seal"] and digest(control) == digest(resumed),
            "reused root or different uninterrupted and recovered results")
    return dict(version="p19-cycle-v1", scope="synthetic offline CPU development only; no live qualification",
                collector_sha256=fingerprint(Path(__file__)), c=c, r=r, matched=control,
                recovery="PASS" if r["interruptions"] else "NOT_EXERCISED")


def run(base):
    base.mkdir(parents=True, exist_ok=False)
    fixture(base)
    public = base/"public"
    seals = {}
    for name in ("c", "r"):
        root = base/name
        invoke(root, "freeze", public/"task.json", "--protocol", "p7-v15", "--scripted", "--groups", "Active",
               "--seeds", 17, "--rounds", 4, "--commitment", public/"commitment.json", "--skill-cycle", "bootstrap-v1",
               "--diagnostics", "p7-observe-v1", "--training-method", "p7-sampler-v1")
        if name == "r":
            _interrupted(root)
        else:
            invoke(root, "run", CELL["id"])
        seals[name] = invoke(root, "seal")
        invoke(root, "report", "--output", base/(name+"-report"))
    evidence = _audit(base, seals)
    write(base/"evidence.json", dump(evidence))
    print("PASS" if evidence["recovery"] == "PASS" else "CONDITIONAL", digest(evidence))


def verify(base, pin):
    saved = read(base/"evidence.json")
    require(digest(saved) == pin, "evidence PIN mismatch")
    rebuilt = _audit(base, {k:saved[k]["seal"] for k in ("c", "r")})
    require(digest(rebuilt) == pin, "evidence differs from sealed records")
    print("verified", rebuilt["matched"]["decision"], rebuilt["recovery"], pin)


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path, help="new short root for collection, existing root for --verify")
    parser.add_argument("--verify", metavar="PIN", help="read-only recomputation; never train or resume")
    args = parser.parse_args()
    with patch.object(socket, "create_connection", side_effect=AssertionError("network denied")):
        if args.verify is not None:
            verify(args.root.resolve(), args.verify)
        else:
            run(args.root.resolve())
