"""Read only pinned, redacted D5 results. Explicit human coding, no text inference."""
from hashlib import sha256
import json

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import d52_build as build

PIN = "561afe923597c7c489a7933edb20bf1bc99d7a0e83b1a972d3a35e7e56353caa"


def audit():
    from mle_rec.live_cycle import prediction_audit
    raw = (build.ROOT / "docs/p201d5/live_evidence_1224.json").read_bytes()
    if sha256(raw).hexdigest() != PIN:
        raise ValueError("unknown historical evidence")
    data = json.loads(raw)
    rows = data["branches"]["main"]["rounds"]

    def points(row):
        return {seed: dict(scores={k:p[k] for k in ("NDCG@10","Hit@10","Recall@10")},
                           head_recall=p["head"], tail_recall=p["tail"])
                for seed,p in row["per_seed"].items()}

    result = []
    for i, row in enumerate(rows[1:], 1):
        parent = rows[row["parent"]]
        rule = "NDCG@10 SEEDS_GE 0.001 2" if i <= 5 else "NDCG@10 MEAN_GT 0.0671"
        record = dict(measured=points(row), parent_by_seed=points(parent), decision=row["decision"])
        audited = prediction_audit(record, dict(predicted_outcomes=[rule]))
        if audited["paired_delta"]["NDCG@10"] != row["ndcg_delta"]:
            raise ValueError("historical pair drift")
        result.append(dict(iteration=i, parent=row["parent"], rule=rule, decision=row["decision"],
                           primary=row["hypothesis"]["predicted_outcomes"][0], verdict=audited["verdict"],
                           qualifying=audited["qualifying_seeds"], positive=audited["positive_seeds"],
                           mean_score=audited["mean_score"], mean_delta=audited["mean_delta"],
                           head=audited["directions"]["head_recall"], tail=audited["directions"]["tail_recall"],
                           mechanism=audited["mechanism"]))
    return dict(batch=data["batch"], receipt_sha256=PIN, mapping="manual, pinned D5 primary predictions",
                rounds=result)


if __name__ == "__main__":
    build.build()
    print(json.dumps(audit(), indent=2))
