"""Export validation-only evidence from a sealed P8 run. No worker or provider calls."""
import argparse
from collections import Counter
from contextlib import closing
import json
from pathlib import Path
import sqlite3

from .p8_campaign import MANIFEST, check_baseline, study
from mle_rec.schemas import dump, fingerprint, require
from mle_rec.skills import digest


def export(root):
    spec, task = study.load(root)
    seal = study.read(root/"sealed.json")
    require(not spec["live"] and not spec["hidden"] and seal["batch"] == digest(spec)
            and spec["p7_manifest_sha256"] == fingerprint(MANIFEST)
            and spec["driver_sha256"] == fingerprint(Path(__file__).with_name("p8_campaign.py")),
            "different acceptance batch")
    cell, = spec["cells"]
    name = cell["id"]
    folder = study.directory(root, cell)/name
    with closing(sqlite3.connect((folder/"harness.sqlite3").resolve().as_uri()+"?mode=ro", uri=True)) as db:
        rows = [json.loads(x) for x, in db.execute("SELECT record FROM experiments ORDER BY iteration")]
        state = json.loads(db.execute("SELECT state FROM campaign WHERE id=1").fetchone()[0])
    stamp = seal["winners"][name]
    require(stamp["history"] == digest(rows) and stamp["index"] == state["champion"]
            and digest(rows[stamp["index"]]) == stamp["champion"], "seal mismatch")
    check_baseline(rows[0], task)
    ledger = study.read(folder/"budget_ledger.json")
    require(state["status"] == "COMPLETED" and state["calls"] == 0 and not ledger["entries"]
            and len(rows) == state["iterations"]+1 <= 6
            and abs(sum(r["gpu_seconds"] for r in rows)-ledger["device_seconds"]) < 1e-6,
            "incomplete or inconsistent accounting")
    champion = None
    rounds = []
    for i, r in enumerate(rows):
        require(r["iteration"] == i and r["phase"] == "COMPLETED" and r["parent_experiment_id"] == champion,
                "broken lineage")
        keys = ("experiment_id", "git_commit", "parent_experiment_id", "parent_commit", "hypothesis",
                "change", "execution_status", "promotion_status", "reason", "failure_type", "delta",
                "structured_reflection", "memory_retrieval", "new_memory_items", "local_operations",
                "provider_calls", "training_time", "confirmation", "repairs")
        item = {k: r.get(k) for k in keys}
        if r["promotion_status"] in ("BASELINE", "PROMOTED"):
            require(r["verification"]["G4"]["status"] == "PASS", "unverified winner")
            champion = r["experiment_id"]
        costs = Counter()
        for attempt in r["attempts"]:
            costs[attempt["stage"]] += attempt["seconds"]
        item.update(champion_after=champion, worker_seconds=r["gpu_seconds"], seconds_by_stage=dict(costs),
                    gates={k: v["status"] for k, v in r["verification"].items()},
                    trials=[{k: t[k] for k in ("metrics", "seed", "checkpoint_hash")} for t in r["trials"]])
        for t in r["trials"]:
            require(fingerprint(Path(t["checkpoint"])) == t["checkpoint_hash"], "checkpoint drift")
        for receipt in r.get("research_contexts", []):
            path = folder/r["experiment_id"]/receipt["file"]
            require(fingerprint(path) == receipt["sha256"], "context drift")
            view = study.read(path)
            require(all(s not in dump(view).lower() for s in ("labels.tsv", "test_path", "test_labels",
                    "commitment.json", "p7-vault")), "private context")
            item.setdefault("contexts", []).append(dict(sha256=receipt["sha256"],
                failures=[x["id"] for x in view["retrieved_memory"].get("failures", [])],
                skills=r["injection"]["skills"], legal_changes=view["legal_changes"]))
        rounds.append(item)
    require(champion == rows[stamp["index"]]["experiment_id"], "winner mismatch")
    return dict(cell=cell, source=digest(spec["source"]), driver=spec["driver_sha256"],
                manifest=spec["p7_manifest_sha256"], protocol_hash=state["protocol_hash"],
                provider=spec["provider"], evaluation="validation only", seal=seal,
                termination=state["reason"], status=state["status"], ledger=ledger,
                offline_limits=spec["offline_limits"], rounds=rounds)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    result = export(args.root)
    with args.output.open("x", encoding="utf-8") as out:
        out.write(dump(result)+"\n")
