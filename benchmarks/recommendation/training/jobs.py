"""Bind only the selected parent, intervention and training-stage inputs."""
from mle_rec import sampling


def bind(request, task, workspace, job, record):
    if workspace.sampling:
        request["sampling"] = sampling.binding(record, job["seed"])
        if job["stage"] == "verify" and (record.get("change") or {}).get("variable") == "score":
            request["parent_spec"] = record["parent_score_spec"]
        if job["stage"] in ("train","verify"):
            request["prefix_sha256"] = task.protocol["train_sha256"]
    if workspace.generated:
        request["binding"] = dict(manifest=record["manifest"], commit=record["git_commit"],
                                  score_sha256=record["score_sha256"],
                                  protocol=record["protocol_hash"], seed=job["seed"])
        if job["stage"] == "verify" and record.get("parent_score_sha256") not in (
                None, record["score_sha256"]):
            request["parent_spec"] = record["parent_score_spec"]
    if task.collect_diagnostics and task.adapter == "torch" and job["stage"] in ("train", "evaluate"):
        request["diagnostic_groups"] = str(workspace.root / "dataset_groups.json")
    if job["stage"] == "train":
        request["dataset_path"] = task.dataset_path
