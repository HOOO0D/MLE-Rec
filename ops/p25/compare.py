"""Read-only parity audit for two synthetic test_p22_design_cycle fixtures."""
from contextlib import closing
from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path
import sqlite3
import sys
import sysconfig
from zipfile import ZipFile


ROOT = Path(__file__).resolve().parents[2]


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def digest(value):
    return sha256(json.dumps(value, sort_keys=True, allow_nan=False).encode()).hexdigest()


def weights(folder, trial):
    path = Path(trial["checkpoint"])
    require(path.resolve() == path and path.is_relative_to(folder), "foreign checkpoint")
    require(sha256(path.read_bytes()).hexdigest() == trial["checkpoint_hash"], "weight drift")
    # Compare tensor storage without executing or unpickling any checkpoint.
    with ZipFile(path) as z:
        values = {k: sha256(z.read(k)).hexdigest() for k in z.namelist()
                  if k.startswith("weights/data/") and k.rsplit("/", 1)[-1].isdigit()}
    require(values, "no tensor data")
    return values


def compare_row(folder, row, rows, arm):
    from mle_rec import live_cycle, context, agent
    from mle_rec.skills import digest as result_digest

    steps = row.get("actions", [])
    calls = row.get("llm_calls", [])
    require(all(c["live"] is False and c["status"] == "OK" and c["settlement"] == "ESTIMATED"
                for c in calls), "expected settled simulations")
    if row["iteration"]:
        live_cycle.check_stages(arm, row, rows)
    reflections = calls[len(steps):]
    require(len(reflections) == int(bool(row.get("structured_reflection"))), "unexpected operation")
    for call in reflections:
        require(call["operation"] == "reflect_enhanced", "unexpected operation")
        local = folder / row["experiment_id"] / f"reflection_context_{len(steps)}.json"
        require(local.resolve() == local and local.is_relative_to(folder), "foreign context")
        raw = local.read_bytes()
        require(sha256(raw).hexdigest() == row["reflection_context"]["sha256"], "context drift")
        view = live_cycle._wire(arm, call, json.loads(raw))
        wire = context.assessment_wire(row["structured_reflection"], view["evidence_index"])
        require(agent.ResearchAgent.check_reflection(view, wire) == row["structured_reflection"],
                "reflection drift")
        require(result_digest(wire) == call["reply_sha256"], "reflection receipt drift")

    # Batch-specific evidence IDs are compared by verified source step or prior experiment.
    ids = {"EV:action:" + s["id"]: f"step-{i}" for i, s in enumerate(steps, 1)}
    for fact in row.get("fact_checks", []):
        ids[fact["evidence_id"]] = "episode-" + fact["experiment"]

    def normalize(value):
        if isinstance(value, dict):
            return {k: normalize(v) for k, v in value.items()}
        if isinstance(value, list):
            return [normalize(v) for v in value]
        if isinstance(value, str) and value.startswith("EV:action:"):
            return ids[value]
        return value

    results = [deepcopy(row["operation_results"][c["key"]]) for c in calls]
    for call, result in zip(calls, results, strict=True):
        require(result_digest(result) == call["result_sha256"], "operation cache drift")
    if steps:
        # Resolve numeric findings in the assessment step's own (already replayed) index.
        from mle_rec import actions, egress
        index = egress.action_index(actions.visible(steps[1]["context"]))
        require(all(f["correct"] for f in row["fact_checks"]), "incorrect synthetic assessment")
        findings = results[1]["parameters"]["findings"]
        for finding in findings:
            finding["ref"] = index[str(finding["ref"])]
    config = dict(row["training_config"])
    name = Path(config.pop("train_file"))
    require(name.name == "train.tsv" and name.resolve() == name and
            name.parent == folder.parents[3] / "public", "unexpected synthetic input")
    config["train_sha256"] = sha256(name.read_bytes()).hexdigest()
    stable = {k: row.get(k) for k in (
        "iteration", "phase", "experiment_id", "parent_iteration", "parent_experiment_id",
        "change", "method", "parameters", "random_seeds", "structured_proposal", "fact_checks",
        "structured_reflection", "failure_type", "failed_stage", "promotion_status", "reason",
        "execution_status", "primary_metric", "secondary_metrics", "seed_wins", "delta", "repairs",
        "skills_used", "skill_event")}
    return normalize(dict(stable, config=config, results=results,
        prediction=row.get("research_trace", {}).get("prediction_audit"),
        actions=[{k: s.get(k) for k in ("stage", "name", "status", "cited", "purpose", "available")}
                 for s in steps],
        calls=[{k: c[k] for k in ("operation", "model", "prompt_version", "reserved_input",
                                  "reserved_output", "status", "settlement")} for c in calls],
        gates={g: [v["status"], v["failed_checks"]] for g, v in row["verification"].items()},
        search=[[t["seed"], t["metrics"], weights(folder, t)] for t in row["trials"]],
        confirm=[[t["seed"], t["metrics"]] for t in row["confirmation"]]))


def project(base):
    folder = base / "test_p22_design_cycle0/b/arms/LIVE-C_17/LIVE-C_17"
    db = folder / "harness.sqlite3"
    require(db.absolute() == db.resolve() and db.is_relative_to(ROOT / "runs"), "local fixtures only")
    with closing(sqlite3.connect(db.as_uri() + "?mode=ro", uri=True)) as conn:
        state = json.loads(conn.execute("SELECT state FROM campaign").fetchone()[0])
        arm = state["study"]["comparison"]
        require(arm["runtime"]["live"] is False and state["status"] == "COMPLETED", "simulation only")
        rows = [json.loads(r) for r, in conn.execute("SELECT record FROM experiments ORDER BY iteration")]
    require(len(rows) == 7 and [r["iteration"] for r in rows] == list(range(7)), "incomplete trajectory")
    return [compare_row(folder, row, rows, arm) for row in rows]


def compare(old, new):
    summary = []
    for a, b in zip(old, new, strict=True):
        changes = {}
        if a["actions"]:
            for label, r in (("old", a), ("new", b)):
                require(r["actions"][1]["name"] == "assess", "missing assessment")
                result = r["results"][1]
                refs = r["actions"][1]["cited"]
                require(refs == result["evidence_ids"], "assessment receipt drift")
                findings = result["parameters"]["findings"]
                changes[label] = dict(cited=refs, findings=[f["ref"] for f in findings])
                r["actions"][1]["cited"] = sorted(refs)
                result["evidence_ids"] = sorted(refs)
                findings.sort(key=lambda f: f["round"])
            if changes["old"] == changes["new"]:
                changes = {}
        order_changed = {}
        if a["actions"] and a["actions"][-1]["name"] == b["actions"][-1]["name"] == "abstain":
            # The fixture cites all observations in batch-local key order on abstention.
            # Record both orders. Preserve submission reference order.
            old_refs, new_refs = (r["actions"][-1]["cited"] for r in (a, b))
            if old_refs != new_refs:
                order_changed = dict(old=old_refs, new=new_refs)
            for r in (a, b):
                refs = r["actions"][-1]["cited"]
                require(refs == r["results"][-1]["evidence_ids"], "abstention receipt drift")
                r["actions"][-1]["cited"] = sorted(refs)
                r["results"][-1]["evidence_ids"] = sorted(refs)
        changed = [k for k in a if a[k] != b[k]]
        require(not changed, f"round {a['iteration']} drift {changed}")
        summary.append(dict(round=a["iteration"], decision=a["promotion_status"],
                            assessment_order_change=changes, abstention_citation_order_changed=order_changed,
                            actions=[s["name"] for s in a["actions"]], calls=len(a["calls"]),
                            search=len(a["search"]), confirm=len(a["confirm"]), sha256=digest(a)))
    return dict(matched=summary, projection_sha256=digest(old))


if __name__ == "__main__":
    require(sys.flags.isolated and sys.flags.no_site and sys.dont_write_bytecode, "use -I -B -S")
    sys.path[:0] = [str(ROOT / "src"), str(ROOT), sysconfig.get_path("purelib")]
    roots = [Path(x).absolute() for x in sys.argv[1:]]
    require(len(roots) == 2 and roots[0] != roots[1], "provide two distinct pytest roots")
    print(json.dumps(compare(*map(project, roots)), indent=2))
