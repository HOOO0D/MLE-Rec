"""Publish an allowlisted summary of completed runs, with no prompts, URLs, or secrets."""
import argparse
import hashlib
import json
from pathlib import Path
import xml.etree.ElementTree as ET


def collect(root):
    rows = {}
    for file in sorted(root.glob("p63-*/*/*/acceptance.json")):
        result = json.loads(file.read_text(encoding="utf-8"))
        name = result["name"]
        if name in rows:
            raise ValueError("ambiguous campaign "+name)
        record = json.loads((file.parent/f"{name}-0001"/"record.json").read_text(encoding="utf-8"))
        result.update(protocol_hash=record["protocol_hash"], failure_type=record.get("failure_type"),
                      seeds=[t["seed"] for t in record["trials"]],
                      checkpoints=[t["checkpoint_hash"] for t in record["trials"]],
                      training_seconds=record["training_time"],
                      diff_sha256=hashlib.sha256(record["code_diff"].encode()).hexdigest())
        result["baseline_checkpoints"] = [t["checkpoint_hash"] for t in
            json.loads((file.parent/f"{name}-0000"/"record.json").read_text(encoding="utf-8"))["trials"]]
        entries = record.get("llm_calls", [])
        receipts = [{k: c.get(k) for k in ("operation", "status", "prompt_version", "input_tokens", "output_tokens",
                     "estimated_usd", "latency_ms", "thinking")} for c in entries]
        result["provider_receipts"] = receipts
        result["paid_request_attempts"] = sum(c["status"] != "LOCAL_FIXTURE" for c in receipts)
        proofs = result.pop("isolation")
        result["isolated_stages"] = [[x["stage"], x["seed"]] for x in proofs]
        if proofs:
            result["isolation_sample"] = proofs[0]
        result["attempts"] = [dict(hash=attempt.get("patch_hash"), hypothesis=attempt.get("hypothesis_id"),
                              commit=attempt.get("git_commit"), failure=attempt.get("failure_type"))
                              for attempt in record.get("repair_history", []) + [record]]
        if record.get("patch") and result["gates"]["G0"] == "PASS":
            result["validated_function"] = record["patch"]["edits"][0]["replacement_source"]
        rows[name] = result
    return rows


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--root", type=Path, default=Path("runs"))
    p.add_argument("--output", type=Path, required=True)
    args = p.parse_args()
    rows = collect(args.root)
    suite = ET.parse(args.root/"p63-tests-final.xml").getroot().find("testsuite")
    report = dict(tests={k:suite.get(k) for k in ("tests","errors","failures","skipped","time")},
                  api_attempts=sum(x["paid_request_attempts"] for x in rows.values()), campaigns=rows)
    report["evolution_tests"] = {t.get("name"): ("PASS" if not len(t) else t[0].tag)
                                 for t in suite.findall("testcase")
                                 if t.get("classname", "").endswith("test_evolution")}
    numeric = args.root/"p63-numeric"/"fixture-p63-l0"/"evidence.json"
    if numeric.is_file():
        record = json.loads(numeric.read_text(encoding="utf-8"))
        report["numeric"] = {k:record[k] for k in
                             ("mode","backbone","baseline_scores","candidate_scores","gates","decision")}
        report["numeric"]["change"] = record["proposal"]["change"]
    root = args.root/"p63-cases"/"case-FFN-rewrite"/"case-FFN-rewrite"
    if root.exists():
        cfg = json.loads((root/"task.resolved.json").read_text(encoding="utf-8"))
        env = json.loads((root/"environment.json").read_text(encoding="utf-8"))
        report["setup"] = {k:cfg[k] for k in ("protocol","random_seeds","min_delta","min_seed_wins")}
        report["setup"].update(python=env["python"], packages=env["packages"],
                               training={k:v for k,v in cfg["training_config"].items() if k != "train_file"})
    text = json.dumps(report, allow_nan=False, indent=2)
    if any(value in text for value in ("Bearer ", "MLE_REC_", "https://", "/home/", "/mnt/")):
        raise ValueError("unexpected private data")
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("x", encoding="utf-8") as f:
        f.write(text+"\n")
    print(report["tests"],report["api_attempts"],list(rows))
