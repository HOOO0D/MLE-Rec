"""Frozen synthetic relevance judgments, real offline embeddings and Harness delivery."""
import argparse
from dataclasses import replace
import json
from pathlib import Path
import shutil
import sqlite3
from statistics import mean
import time

from mle_rec.campaign import CampaignSpec
from mle_rec.embedding import BGE, DEFAULT, FILES, REVISION
from mle_rec.harness import Harness
from mle_rec.memory import Memory, scope_of, terms
from mle_rec.schemas import TaskSpec, dump, fingerprint, require, write
from mle_rec.skills import digest, now
from mle_rec.study_runner import ROOT, history, sources

FIXTURE = ROOT/"configs/benchmarks/p10.json"
FROZEN = "e2d695ed5bccb9c218b3b5ef8682597787f5a89ccada94bb268a84a6bd70813e"


def insert(memory, task, scope, owner, i, hypothesis, modification="", reflection="", **facts):
    key = f"{owner}-{i:04d}"
    projection = dict(experiment_id=key, iteration=i, hypothesis=hypothesis,
                      modification_summary=modification, reflection=reflection,
                      promotion_status="REJECTED" if i == 8 else "PROMOTED",
                      failure_type="PERFORMANCE_FAILURE" if i == 8 else None)
    memory.db.execute("INSERT INTO mem.episodes VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (key, owner, i, scope, task.backbone_name, task.dataset_name, task.task_type, "", "",
         dump(dict(phase="COMPLETED", **facts)), "{}", "{}", dump(projection), now()))
    return key


def evaluate(root, directory):
    require(fingerprint(FIXTURE) == FROZEN, "relevance fixture changed")
    fixture = json.loads(FIXTURE.read_text(encoding="utf-8"))
    task = replace(TaskSpec.load(ROOT/"configs/tasks/mock.yaml"), context_mode="ENHANCED_CONTEXT",
                   task_name=fixture["queries"][0][0], campaign_id="p10", max_iterations=1)
    options = {k: fixture[k] for k in ("version", "k", "recent", "rrf", "min_cosine")}
    options["model_dir"] = directory
    root.mkdir(parents=True, exist_ok=False)
    write(root/"freeze.json", dump(dict(fixture=FROZEN, source=sources(), driver=fingerprint(Path(__file__)),
                                      revision=REVISION, files=FILES, encoder=BGE.fingerprint)))
    state = dict(original={name: fingerprint(Path(task.source_dir)/name)
                           for name in [*task.allowed_modifications, *task.protected_files]},
                 inputs=task.inputs(), iterations=40, active=41)
    scope = scope_of(task, state)
    db = sqlite3.connect(":memory:")
    memory = Memory(root, db)
    ids = {}
    with db:
        for code, hypothesis, modification, outcome in fixture["documents"]:
            ids[code] = insert(memory, task, scope, "corpus", int(code), hypothesis, modification, outcome)
        for i, (tag, text) in enumerate(fixture["forbidden"], 1):
            insert(memory, task, "different" if tag == "scope" else scope,
                   "other" if tag == "other" else "corpus", 12+i if tag == "future" else 30+i, text)
    # The scope decoy must also be within the time window.
    state.update(started_at=time.time(), retrieval_cutoff=now())
    with db:
        db.execute("UPDATE mem.episodes SET created_at=? WHERE id=?", ("2099-01-01T00:00:00+00:00", "corpus-0014"))
    corpus_task = replace(task, campaign_id="corpus")
    # Same frozen corpus for every arm. Keep first-load latency in the totals.
    table = {}
    comparisons = []
    for mode in ("off", "legacy", "dense", "hybrid"):
        state["campaign"] = dict(retrieval=dict(options, mode=mode))
        rows = []
        for query, code in fixture["queries"]:
            trace = {}
            started = time.perf_counter()
            result = memory.retrieve(corpus_task, state, query, trace=trace, rebuild=not rows)
            elapsed = (time.perf_counter()-started)*1000
            found = [x["id"] for x in result["experiments"]]
            expected = ids.get(code)
            rank = found.index(expected)+1 if expected in found else None
            illegal = (set(found) | set(trace["candidates"])) - set(ids.values())
            row = dict(query=query, relevant=expected, ids=found, rank=rank,
                       illegal=sorted(illegal), ms=round(elapsed, 3), index=trace["index"])
            if expected:
                sample = fixture["documents"][int(code)-1]
                row["term_overlap"] = len(terms(query) & terms(" ".join(sample[1:3])))
            rows.append(row)
        answered = [r for r in rows if r["relevant"]]
        unknown = [r for r in rows if not r["relevant"]]
        table[mode] = dict(recall=mean(int(bool(r["rank"])) for r in answered),
                           mrr=mean(1/r["rank"] if r["rank"] else 0 for r in answered),
                           false_hits=sum(bool(r["ids"]) for r in unknown),
                           illegal=sum(len(r["illegal"]) for r in rows),
                           first_ms=rows[0]["ms"], mean_ms=mean(r["ms"] for r in rows))
        write(root/(mode+".json"), dump(rows))
        if not comparisons:
            comparisons = [dict(query=x["query"], relevant=x["relevant"],
                                term_overlap=x.get("term_overlap")) for x in rows]
        for item, row in zip(comparisons, rows, strict=True):
            item[mode] = row["ids"]
        require(not table[mode]["illegal"], "unauthorized retrieval")
        if mode == "dense":
            require(any(r["rank"] and not r["term_overlap"] for r in answered), "no low-overlap hit")
    db.close()
    config = CampaignSpec("Offline retrieval delivery", 300, skill_mode="STATIC",
                          retrieval=dict(options, mode="hybrid", grants=dict.fromkeys(ids.values(), scope)))
    h = Harness.initialize(root, task, config=config)
    h.run("baseline")
    state = h.run("run")
    row = history(h.root)[1]
    plan, reflection = row["retrievals"]
    view = json.loads((h.root/row["experiment_id"]/"research_context_0.json").read_text(encoding="utf-8"))
    require(state["status"] == "COMPLETED" and row["trials"] and row.get("structured_reflection")
            and digest(view) == plan["view_sha256"] and ids["01"] in plan["provided"]
            and plan["provided"] == [r["id"] for r in view["retrieved_memory"]["experiments"]]
            and set(plan["provided"]) <= set(ids.values()), "injection not verified")
    summary = dict(fixture=FROZEN, encoder=BGE.fingerprint, k=options["k"], answerable=len(answered),
                   unanswered=len(unknown), comparison=table, queries=comparisons,
                   injection=plan, reflection=reflection, freeze_sha256=fingerprint(root/"freeze.json"),
                   experiment=row["experiment_id"], decision=row["promotion_status"],
                   worker_and_retrieval_seconds=state["seconds"], provider_calls=state["calls"])
    write(root/"summary.json", dump(summary))
    print(dump(table), plan["provided"], row["promotion_status"])


def rebuild_copy(root, source, directory):
    """Audit a quiescent standalone development archive. Never resume or modify its campaign."""
    source = source.resolve()
    original = source.parent/"knowledge.sqlite3"
    control = source/"harness.sqlite3"
    require(not any((p.parent/(p.name+suffix)).exists() for p in (original, control)
                    for suffix in ("-wal", "-journal")), "require idle rollback-mode databases")
    before = fingerprint(original)
    db = sqlite3.connect(control.as_uri()+"?mode=ro", uri=True)
    try:
        spec, raw = db.execute("SELECT spec,state FROM campaign WHERE id=1").fetchone()
    finally:
        db.close()
    task = TaskSpec(**json.loads(spec))
    old = json.loads(raw)
    require(task.campaign_id == source.name and not old["study"] and not old.get("sealed")
            and not old.get("campaign", {}).get("retrieval")
            and old["protocol_hash"] == digest([old["inputs"], json.loads(spec), old["environment"]])
            and old["status"] == "COMPLETED" and task.inputs() == old["inputs"]
            and not (source.parent/"sealed.json").exists(), "expected completed standalone development task")
    root.mkdir(parents=True, exist_ok=False)
    shutil.copyfile(original, root/original.name)
    require(fingerprint(root/original.name) == before, "archive changed during copy")
    # New, local index policy with no grants. The old protocol and signatures are untouched.
    state = {key: old[key] for key in ("original", "inputs", "iterations")}
    state["campaign"] = dict(campaign_id=task.campaign_id,
                             retrieval=dict(version="memory-v1", mode="dense", model_dir=directory, recent=0))
    db = sqlite3.connect(":memory:")
    try:
        memory = Memory(root, db)
        first, second = {}, {}
        memory.retrieve(task, state, task.task_name, trace=first, rebuild=True)
        memory.retrieve(task, state, task.task_name, trace=second)
    finally:
        db.close()
    require(first["encoded"] and first["index"] == second["index"] and not second["encoded"]
            and fingerprint(original) == before, "migration check failed")
    report = dict(source_sha256=before, encoded=first["encoded"], reused=len(second["candidates"]),
                  index=second["index"], original_unchanged=True)
    write(root/"migration.json", dump(report))
    print(dump(report))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("--model-dir", default=DEFAULT)
    parser.add_argument("--rebuild-copy", type=Path, metavar="CAMPAIGN")
    args = parser.parse_args()
    if args.rebuild_copy:
        rebuild_copy(args.root, args.rebuild_copy, args.model_dir)
    else:
        evaluate(args.root, args.model_dir)
