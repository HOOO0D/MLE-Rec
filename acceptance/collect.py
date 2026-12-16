"""Independently reconcile P4 runs and export portable evidence into a fresh directory."""
from __future__ import annotations

import argparse
from contextlib import closing
import hashlib
import json
import math
from pathlib import Path
import sqlite3
import subprocess
from xml.etree import ElementTree

PROJECT = Path(__file__).resolve().parents[1]


def check(value, label):
    if not value:
        raise ValueError(label)


def read(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def sha(path: Path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def git(directory, *args):
    return subprocess.check_output(["git", *args], cwd=directory)


def reconcile(folder: Path, campaign: str) -> dict:
    base = folder / campaign
    with closing(sqlite3.connect((base / "harness.sqlite3").as_uri() + "?mode=ro", uri=True)) as db:
        spec, state = map(json.loads, db.execute("SELECT spec,state FROM campaign").fetchone())
        records = [json.loads(row[0]) for row in db.execute(
            "SELECT record FROM experiments ORDER BY iteration")]
        resumed = db.execute("SELECT COUNT(*) FROM events WHERE action='resumed'").fetchone()[0]
    check(state["active"] is None and state["champion"] is not None, "campaign incomplete")
    check(spec == read(base / "task.resolved.json"), "config drift")
    check(state["environment"] == read(base / "environment.json"), "environment drift")
    check(all(sha(Path(p)) == h for p, h in state["inputs"].items()), "input drift")
    check(read(base / "champion.json") == records[state["champion"]], "champion mismatch")
    seen, checkpoints = set(), []
    with closing(sqlite3.connect((folder / "knowledge.sqlite3").as_uri() + "?mode=ro", uri=True)) as mem:
        for r in records:
            eid = r["experiment_id"]
            check(r == read(base / eid / "record.json"), "exported record differs")
            check(r["verification"] == read(base / eid / "verification.json"), "gate export differs")
            facts = json.loads(mem.execute("SELECT facts FROM episodes WHERE id=?", (eid,)).fetchone()[0])
            for key in ("verification", "trials", "primary_metric", "promotion_status", "git_commit",
                        "secondary_metrics", "training_config", "random_seeds", "attempts"):
                check(r[key] == facts[key], f"memory mismatch {eid} {key}")
            for name, expected in r["manifest"].items():
                blob = git(base, "--git-dir=versions.git", "show", r["git_commit"] + ":" + name)
                check(hashlib.sha256(blob).hexdigest() == expected == sha(Path(r["source"]) / name),
                      f"git snapshot differs for {eid}/{name}")
            for trial in r["trials"]:
                check(sha(Path(trial["checkpoint"])) == trial["checkpoint_hash"], "checkpoint drift")
                checkpoints.append(trial["checkpoint_hash"])
            for job in r["attempts"]:
                directory = Path(job["directory"])
                check(directory not in seen, "worker charged twice")
                seen.add(directory)
                receipt = read(directory / "receipt.json")
                check(all(job[k] == value for k, value in receipt.items()), "receipt differs")
            check(math.isclose(r["gpu_seconds"], sum(j["seconds"] for j in r["attempts"])),
                  "trial ledger mismatch")
    check(math.isclose(state["seconds"], sum(r["gpu_seconds"] for r in records)), "campaign ledger")
    return dict(records=len(records), receipts=len(seen), resumes=resumed, checkpoints=checkpoints,
                task_sha256=sha(base / "task.resolved.json"), environment=state["environment"])


def collect(root: Path, dest: Path) -> None:
    xml = ElementTree.parse(root / "tests.xml")
    cases = {}
    for case in xml.iter("testcase"):
        cases.setdefault(case.attrib["classname"], []).append(case.attrib["name"])
    suite = next(xml.iter("testsuite"))
    results = {k: suite.attrib[k] for k in ("tests", "failures", "errors", "skipped", "time")}
    check(all(int(results[k]) == 0 for k in ("errors", "failures", "skipped")), "JUnit incomplete")
    check(int(results["tests"]) == sum(map(len, cases.values())) and
          all("tests.test_" + name in cases for name in (
              "acceptance", "harness", "memory", "torch_contract", "verification")), "missing test groups")
    results.update(cases=cases, sha256=sha(root / "tests.xml"))
    paths = list((root / "cases").glob("test_p4_ranking_campaign*/p4/scenarios.json"))
    check(len(paths) == 1, "expected one end-to-end result")
    e2e = paths[0].parent
    scenarios = read(paths[0])
    check(scenarios["status"] == dict.fromkeys("ABCDEFGH", "PASS") and
          scenarios["credential_canary_found"] is False, "scenario failure")
    checks = {"main": reconcile(e2e, "rec")}
    check(checks["main"]["resumes"] >= 1, "missing recovery event")
    study = scenarios["study"]
    check(study["decision"] == "REJECTED" and study["held_out_seeds"], "study decision")
    for arm, data in study["arms"].items():
        checks[arm] = reconcile(e2e / "studies" / study["study_id"] / arm, data["campaign"])
    bpr = read(root / "bpr/bpr-evidence.json")
    check(bpr["status"] == "PASS", "BPR incomplete")
    for index, name in enumerate(("first", "replay")):
        result = checks[name] = reconcile(root / "bpr" / name, "bpr")
        check(result["checkpoints"] == bpr["runs"][index]["checkpoint_hashes"], "BPR evidence drift")
    check(checks["first"] == checks["replay"], "BPR replay mismatch")
    environment = checks["main"]["environment"]
    for data in checks.values():
        check(data.pop("environment") == environment, "different environments")
    for name, expected in environment["harness"].items():
        check(sha(PROJECT / "src/mle_rec" / name) == expected, "harness changed")
    environment.update(project_head=git(PROJECT, "rev-parse", "HEAD").decode().strip(),
                       git=git(PROJECT, "--version").decode().strip(),
                       acceptance={p.relative_to(PROJECT).as_posix(): sha(p)
                                   for directory in ("acceptance", "tests")
                                   for p in (PROJECT / directory).rglob("*.py")})
    dest.mkdir(exist_ok=False, parents=True)
    for name, data in (("tests", results), ("environment", environment), ("scenarios", scenarios),
                       ("bpr", bpr), ("reconciliation", checks)):
        (dest / (name + ".json")).write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n",
                                             encoding="utf-8")
    print(json.dumps(checks, indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("root", type=Path)
    parser.add_argument("dest", type=Path)
    args = parser.parse_args()
    collect(args.root.resolve(), args.dest.resolve())
