"""Public split and winner checks shared by the P7 Study and independent reader."""
from hashlib import sha256
import json
from pathlib import Path
import torch

from . import sampling, scoring
from .schemas import require, fingerprint
from .workspace import Workspace, edit

from .experiment.recommendation.datasets.movielens import extend, public


def sampling_task(task, *, benchmark=None):
    root = Path(__file__).resolve().parents[2]
    cfg = json.loads((root/"configs/benchmarks/p7.json").read_bytes())
    anchor = json.loads((root/"docs/p7/benchmark_manifest.json").read_bytes())["primary"]
    seeds = cfg["seeds"]
    if benchmark is not None:
        # Never accept a caller-supplied seed override. Only the exact running paired
        # assignment may substitute held-out seeds; all other anchors stay identical.
        from . import live_cycle, paired_cycle
        from .experiment.authorization import authorize
        folder, study, config, replies = benchmark
        grant = authorize(folder, task, study, config, replies)
        if grant == paired_cycle.VERSION:
            require(task.dataset_name == "synthetic" and task.provider == "offline_reply"
                    and set(seeds).isdisjoint(paired_cycle.SEEDS), "invalid sampler validation")
            seeds = paired_cycle.SEEDS
        elif grant == live_cycle.VERSION:
            arm = study["comparison"]
            require(task.provider == "deepseek" and replies is None and config.skill_mode == "STATIC"
                    and arm["role"] in ("A", "B") and arm["runtime"]["version"] == "p201-a"
                    and arm["runtime"]["unit"] == "LIVE-C" and "skill_cycle" not in arm
                    and arm["runtime"]["live"] is (task.dataset_name != "synthetic")
                    and set(seeds).isdisjoint(paired_cycle.SEEDS), "invalid LIVE-C sampler validation")
            seeds = paired_cycle.SEEDS
    from .experiment.recommendation.protocols.p7 import validate_sampling
    validate_sampling(task, cfg, anchor, seeds)


def weights(folder, row, trial):
    path = Path(trial["checkpoint"]).resolve()
    require(path.is_relative_to(folder.resolve()/row["experiment_id"]) and
            fingerprint(path)==trial["checkpoint_hash"],"checkpoint changed")
    payload = torch.load(path, map_location="cpu", weights_only=True)
    if "method" in row:
        require(set(payload)=={"sampling","weights"} and
                payload["sampling"]==sampling.binding(row,trial["seed"]), "sampling checkpoint integrity")
        payload = payload["weights"]
    if "score_spec" in row:
        payload = scoring.unpack(payload,dict(manifest=row["manifest"], commit=row["git_commit"],
            score_sha256=row["score_sha256"], protocol=row["protocol_hash"], seed=trial["seed"]))
    return payload


def tensors(folder, row):
    return [{k:sha256(v.contiguous().numpy().tobytes()).hexdigest()
             for k,v in weights(folder,row,t).items()} for t in row["trials"]]


def baseline(folder, row):
    return dict(search=[dict(seed=t["seed"],metrics=t["metrics"]) for t in row["trials"]],
                confirm=row["confirmation"], settings=row["numeric_settings"], tensors=tensors(folder,row))


def sampling_integrity(folder, task, row, parent):
    ws = Workspace(folder.resolve(),task)
    require(ws.sampling and row["training_config"]==task.training_config, "sampling task integrity")
    if not row.get("source"):
        require(not row["attempts"] and not row["trials"], "missing sampling source")
        return
    path = Path(row["source"]).resolve()
    require(path.is_relative_to(folder.resolve()/row["experiment_id"]), "foreign sampler")
    ws.verify(path,row["manifest"])
    ws.check_method(row,parent)
    from . import ablation
    expected = ws.manifest(Path(task.source_dir))
    if row.get("research_space") == ablation.BPR_SPACE:
        require(row["numeric_settings"] == {k:v["editable"] for k,v in ws.structure(path).items()},
                "BPR settings integrity")
        if parent:
            expected = parent["manifest"].copy()
            change = row["change"]
            if change["file"] == scoring.MODEL:
                raw = (Path(parent["source"])/scoring.MODEL).read_bytes()
                expected[scoring.MODEL] = sha256(edit(raw,change["variable"],change["value"])).hexdigest()
    expected[sampling.FILE] = sampling.sha(sampling.artifact(row["method"]))
    require(expected==row["manifest"] and not ws.git(path,"diff","--exit-code",row["git_commit"],"--",*ws.files)
            and (not parent or ws.git(path,"rev-parse",row["git_commit"]+"^")==parent["git_commit"]),
            "sampling lineage integrity")
    for job in row["attempts"]:
        if job["status"]!="OK":
            continue
        directory = Path(job["directory"]).resolve()
        require(directory.parent==folder.resolve()/row["experiment_id"], "foreign sampling job")
        receipt = json.loads((directory/"receipt.json").read_bytes())
        request = json.loads((directory/"request.json").read_bytes())
        output = json.loads((directory/"output.json").read_bytes())
        require(all(job.get(k)==v for k,v in receipt.items()) and
                receipt["request_sha256"]==fingerprint(directory/"request.json") and
                receipt["output_sha256"]==fingerprint(directory/"output.json") and
                receipt["method_sha256"]==row["method_sha256"]==output["method_sha256"]
                and request["stage"]==job["stage"] and request["seed"]==job["seed"]
                and request["sampling"]==sampling.binding(row,job["seed"]), "sampling receipt integrity")
        if job["stage"]=="train":
            require(receipt["weights_sha256"]==fingerprint(directory/"weights.pt")
                    and output["sampling_witness"]==row["sampling_witnesses"][str(job["seed"])],
                    "sampling witness integrity")
    for trial, actual in zip(row["trials"],tensors(folder,row),strict=True):
        require(actual==row["sampling_witnesses"][str(trial["seed"])]["final"], "sampling tensor integrity")


def integrity(folder, task, row, parent):
    ws = Workspace(folder.resolve(),task)
    path = Path(row["source"]).resolve()
    require(path.is_relative_to(folder.resolve()/row["experiment_id"]), "foreign winner")
    ws.verify(path,row["manifest"])
    require(not ws.git(path,"diff","--exit-code",row["git_commit"],"--",*ws.files),"git drift")
    original = Path(task.source_dir)
    expected = ws.manifest(original)
    if parent:
        expected = parent["manifest"].copy()
        change = row["change"]
        name = change["file"]
        if ws.sampling and name==sampling.FILE:
            ws.check_method(row,parent)
            expected[name]=sampling.sha(sampling.artifact(row["method"]))
        elif name==scoring.FILE:
            require(ws.generated and change["value"]==ws.score_spec(path),"unexpected generated score")
            expected[name]=sha256(scoring.encode(change["value"])+b"\n").hexdigest()
        else:
            require(name==scoring.MODEL and change["variable"] in task.allowed_modifications[name],
                    "unexpected setting")
            raw = (Path(parent["source"])/name).read_bytes()
            expected[name]=sha256(edit(raw,change["variable"],change["value"])).hexdigest()
    require(row["manifest"]==expected and row["numeric_settings"]==
            {k:v["editable"] for k,v in ws.structure(path).items()}, "unbound architecture")
    if ws.generated:
        require(row["score_spec"]==ws.score_spec(path) and row["score_sha256"]==scoring.sha(row["score_spec"]),
                "unbound score")
    else:
        require("score_spec" not in row,"unexpected generated structure")
    require(all([v["seed"] for v in row[key]]==task.random_seeds for key in ("trials","confirmation"))
            and row["verification"]["G4"]["status"]=="PASS", "missing paired gate")
    return tensors(folder,row)
