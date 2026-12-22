"""Read-only validation of this baseline. Reconstruct a preview without entering a research turn."""
from contextlib import closing
from datetime import datetime, timezone, timedelta
import csv
import hashlib
import json
from pathlib import Path
import sqlite3
from statistics import fmean
import sys
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent))
from c2_baseline import runtime, check

BJ = timezone(timedelta(hours=8))
REFERENCE = "1484bc98d7d00b0acab944ae9399e17f255a3097188d80949635a30792675f33"


def audit():
    app, runner, budget = runtime()
    from mle_rec import ablation, context, deepseek, egress, p7_integrity, retrieval, scoring, v15
    from mle_rec.schemas import fingerprint
    from mle_rec.workspace import Workspace
    from mle_rec.policy import BudgetManager
    from mle_rec.skills import SkillLibrary, now
    from acceptance.p8_campaign import check_baseline

    root = app.BATCH
    folder = root / "arms" / app.CELL / app.CELL
    spec, template = runner.load(root)
    task, study, _, _ = v15.resolve(spec, template, spec["cells"][0])
    path = folder / "harness.sqlite3"
    state, rows = budget._read(path)
    check(state["study"] == study and state["status"] == "READY" and state["champion"] == 0
          and state["iterations"] == state["calls"] == 0 and state["active"] is None)
    row, = rows
    check(row["phase"] == "COMPLETED" and row["iteration"] == row["provider_calls"] == 0
          and row["experiment_id"] == state["baseline"] == app.CELL + "-0000"
          and not row["changed_files"] and row["repairs"] == 0 and row["execution_status"] == "SUCCESS"
          and row["numeric_settings"] == {"bpr_mf.py": {"DIM": 32, "INIT_STD": 0.1}}
          and row["score_spec"] == scoring.DOT and row["parameters"] == 83648
          and row["manifest"] == state["original"] and row["training_config"] == task.training_config)
    check(all(row["verification"]["G"+str(i)]["status"] == "PASS" for i in range(5)))
    check_baseline(row, task)
    with (app.SOURCE / "docs/p7/baseline_results.csv").open(encoding="utf-8") as file:
        reference = {(r["stage"], int(r["seed"])): r for r in csv.DictReader(file)
                     if r["benchmark"] == "primary" and r["method"] == "ml100k"}
    metrics = [task.primary_metric, *task.secondary_metrics]
    groups = {"search": row["trials"], "confirm": row["confirmation"]}
    differences = [abs(sample["metrics"][k]-float(reference[g, sample["seed"]][k]))
                   for g, samples in groups.items() for sample in samples for k in metrics]
    check(len(differences) == 18 and max(differences) < 1e-12)
    means = {g: {k: fmean(t["metrics"][k] for t in samples) for k in metrics}
             for g, samples in groups.items()}
    anchor = app.ROOT / "runs/b1run/a/batch/baseline.json"
    historical = json.loads(app.pinned(anchor, REFERENCE))
    stamp = p7_integrity.baseline(folder, row)
    check(stamp == historical == runner.read(root / "baseline.json"))
    check(fingerprint(root / "baseline.json") == REFERENCE)
    ws = Workspace(folder, task)
    ws.verify(Path(row["source"]), row["manifest"])
    check(ws.manifest(Path(task.source_dir)) == row["manifest"])
    jobs = []
    for a in row["attempts"]:
        d = Path(a["directory"])
        check(d.resolve().parent == folder / row["experiment_id"])
        receipt = runner.read(d/"receipt.json")
        check(receipt["status"] == "OK" and receipt["exit_code"] == 0
              and all(a[k] == value for k, value in receipt.items())
              and receipt["output_sha256"] == fingerprint(d/"output.json"))
        check(runner.read(d/"output.json")["worker_guard"] == "python-audit-v1")
        req = runner.read(d/"request.json")
        stage = a["stage"]
        check(req["stage"] == stage and req["seed"] == a["seed"] and req["config"]["device"] == "cpu")
        if stage in ("train", "verify"):
            check(req["entry"] == task.train_entrypoint and "validation_path" not in req)
            if stage == "train":
                check(req["dataset_path"] == task.dataset_path)
        else:
            check(req["entry"] == task.evaluation_entrypoint and
                  req["validation_path"] == (task.validation_path if stage == "evaluate" else task.confirmation_path))
        jobs.append([stage, a["seed"]])
    check(jobs == [["verify", 42]] + [[k, s] for s in task.random_seeds for k in ("train", "evaluate")]
          + [["confirm", s] for s in task.random_seeds])
    bill = budget.summary(root)
    check(not bill["blocked"] and not bill["calls"] and not bill["reserved_calls"])
    role = bill["roles"]["main"]
    # Mirror the first read-only view, without creating an experiment, calling a provider or charging a slot.
    local = dict(state, active=1, iterations=1, retrieval_cutoff=now())
    check(retrieval.mode(local) == "legacy" and not local["skill_snapshot"])
    trace = {}
    with closing(sqlite3.connect(path.as_uri()+"?mode=ro", uri=True)) as db:
        db.execute("ATTACH DATABASE ? AS mem", ((folder.parent / "knowledge.sqlite3").as_uri()+"?mode=ro",))
        db.execute("PRAGMA query_only=ON")
        check(db.execute("SELECT count(*) FROM mem.episodes").fetchone() == (1,))
        memory = SimpleNamespace(db=db, skills=SkillLibrary(db), base=folder.parent)
        recalled = retrieval.search(memory, task, local, task.task_name, app.CELL+"-0001", trace)
    structure = ws.structure(Path(row["source"]))
    view = context.ResearchContext(task, folder).build(dict(row, comparisons={}), recalled, structure,
                                                        BudgetManager(task, local).remaining())
    view.update(research_objective=local["campaign"]["research_objective"], stagnation_review=local.get("review"))
    preview = dict(iteration=1, phase="PROPOSAL", retrievals=[trace], memory_retrieval={})
    ablation.prepare_view(SimpleNamespace(task=task, state=local), preview, view, structure)
    retrieval.delivery(preview, view)
    wire = egress.outbound(deepseek.PLAN, view, "LIVE-A", "main", True)
    cfg = deepseek.profile()
    body = dict(model=cfg["model"], thinking={"type": cfg["thinking"]}, temperature=cfg["sampling"]["temperature"],
                max_tokens=deepseek.MAX_OUTPUT, response_format={"type": cfg["response_format"]},
                user_id=budget.cache_partition(app.PIN, "main"), messages=[
                    dict(role="system", content=deepseek.instruction(deepseek.PLAN, wire)),
                    dict(role="user", content=deepseek._encode(wire))])
    raw = deepseek._encode(body).encode("utf-8")
    check(len(raw) <= deepseek.BODY_LIMIT and context.length(view) <= task.context_bytes)
    check(not wire["active_skills"] and not wire["recent_experiments"] and not wire["retrieved_memory"])
    check(set(wire["backbone_structure"]["bpr_mf.py"]) == {"editable"})
    check(wire["backbone_structure"]["bpr_mf.py"]["editable"] == row["numeric_settings"]["bpr_mf.py"])
    check(wire["champion_summary"]["experiment_id"] == state["baseline"])
    check(all(set(x["value"]) <= {"G0", "G1", "G2", "G3"} for x in wire["verification"]))
    check(not any(v in raw.lower() for v in (b"confirm", b".tsv", b"authorization", b"api_key",
                                              b"e:\\", b"source_dir", b"reasoning_content", b"test.tsv")))
    check(not any(str(v).encode() in raw for item in row["confirmation"] for v in item["metrics"].values()))
    return dict(batch=app.PIN, cell=app.CELL, status=state["status"], champion=state["baseline"],
                baseline_sha256=REFERENCE, parameters=row["parameters"], jobs=jobs, calls=bill["calls"],
                iterations=state["iterations"], cpu_seconds=state["seconds"], remaining=role["remaining"],
                started=datetime.fromtimestamp(state["started_at"], BJ).isoformat(),
                deadline=datetime.fromtimestamp(state["started_at"]+spec["wall"], BJ).isoformat(),
                preview_only=True, body_sha256=hashlib.sha256(raw).hexdigest(), body_bytes=len(raw),
                message_bytes=[len(m["content"].encode()) for m in body["messages"]],
                fields=sorted(wire), empty_fields=sorted(k for k, v in wire.items() if not v),
                preview_budget=wire["remaining_budget"], local_context_bytes=context.length(view),
                local_baseline_means=means, max_abs_delta=max(differences), matched_tensors=6,
                budget_as_of=datetime.fromtimestamp(state["started_at"]+role["wall_seconds"], BJ).isoformat())


if __name__ == "__main__":
    result = audit()
    data = json.dumps(result, indent=2, ensure_ascii=False)
    if sys.argv[1:] == ["--record"]:
        path = Path(__file__).resolve().parents[2] / "runs/paid-ae943988/c2_audit.json"
        with path.open("x", encoding="utf-8") as f:
            f.write(data)
    print(data)
