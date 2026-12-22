"""P7 observations over the local Harness archive. No file or query arguments from the Agent."""
import json
from pathlib import Path

from .comparison import ExperimentComparator
from . import sampling
from .diagnostics import DatasetProfiler, P7_VERSION
from .schemas import dump, fingerprint, require, write
from .skills import digest


def validate_task(task, mode):
    p, cfg = task.protocol, task.training_config
    root = Path(__file__).resolve().parents[2]
    require(mode == P7_VERSION and task.collect_diagnostics and task.adapter == "torch"
            and task.context_mode == "ENHANCED_CONTEXT" and task.mutation_mode in ("NUMERIC_ONLY", sampling.VERSION)
            and not task.mutation_policy and cfg.get("model") == "bpr-mf" and cfg.get("device") == "cpu"
            and Path(task.train_entrypoint).resolve() == root/"backbone/train.py"
            and Path(task.evaluation_entrypoint).resolve() == root/"benchmark_p7/evaluate.py"
            and cfg.get("train_file") == task.dataset_path and task.validation_path != task.confirmation_path
            and task.primary_metric == "NDCG@10" and task.secondary_metrics == ["Recall@10", "Hit@10"]
            and 1 <= len(task.random_seeds) <= 3
            and (p.get("ranking"), p.get("split"), p.get("tie_break"), p.get("k")) ==
                ("full-unseen-train-catalog", "validation", "item_id", 10)
            and p.get("validation_sha256") == fingerprint(Path(task.validation_path)),
            "invalid P7 diagnostic contract")


def profile(manager, row):
    """Reserve and settle the one-time train profile on the baseline, including on resume."""
    from .literature import run_step
    task, state = manager.task, manager.state

    def collect(_):
        data, groups = DatasetProfiler().profile(Path(task.dataset_path), task.protocol, p7=True)
        require(data["dataset_hash"] == state["inputs"][task.dataset_path], "dataset changed")
        files = {}
        for name, value in (("dataset_profile.json", data), ("dataset_groups.json", groups)):
            write(manager.root/name, dump(value))
            files[name] = fingerprint(manager.root/name)
        return files

    request = dict(version=P7_VERSION, protocol=state["protocol_hash"], experiment=row["experiment_id"])
    files = run_step(manager, row, "train_profile", request, collect, local=row.setdefault("preparation", {}))
    require(all(fingerprint(manager.root/name)==sha for name,sha in files.items()), "profile integrity")
    state["profile_files"] = files


def stamp(state, row, seed, diag):
    search = next((t["metrics"] for t in row["trials"] if t["seed"] == seed), None)
    return digest([P7_VERSION, state["protocol_hash"], state["campaign_hash"], state["profile_files"],
                   row["experiment_id"], row["git_commit"], seed, search,
                   *([row["method_sha256"],row["sampling_witnesses"][str(seed)]] if "method" in row else []),
                   {k:v for k,v in diag.items() if k != "binding"}])


def bind(state, row, seed):
    diag = row["diagnostics"][str(seed)]
    if "binding" in diag:
        require(diag["weights"] == row["checkpoint_hash"], "diagnostic weights integrity")
    diag["weights"] = row["checkpoint_hash"]
    diag["binding"] = stamp(state, row, seed, diag)


def verify(root, state, row):
    require(row["protocol_hash"] == state["protocol_hash"], "diagnostic protocol integrity")
    folder = root.resolve()/row["experiment_id"]
    if "profile_files" not in state:
        require(not row["trials"] and not row.get("diagnostics"), "missing profile integrity")
        return
    for name in ("dataset_profile.json", "dataset_groups.json"):
        require(fingerprint(root/name) == state["profile_files"][name], "diagnostic profile integrity")
    trials = {str(t["seed"]):t for t in row["trials"]}
    diagnostics = row.get("diagnostics", {})
    require(len(trials) == len(row["trials"]) and trials.keys() <= diagnostics.keys(),
            "missing diagnostic integrity")
    for key, diag in diagnostics.items():
        seed = int(key)
        trial = trials.get(key)
        require(seed in row["random_seeds"] and diag.get("binding") == stamp(state, row, seed, diag)
                and (not trial or diag["weights"] == trial["checkpoint_hash"]), "diagnostic binding integrity")
        for stage, prefix in (("train", "train"), ("evaluate", "eval")):
            if prefix == "eval" and not trial:
                continue
            field = prefix+"_artifact"
            path = (root/diag[field]).resolve()
            require(path.parent.parent == folder and path.parent.name.startswith(stage+"-")
                    and path.name == "diagnostics.json" and fingerprint(path) == diag[field+"_sha256"],
                    "diagnostic artifact integrity")
            raw = json.loads(path.read_bytes())
            require(raw and all(diag.get(k) == v for k,v in raw.items()), "diagnostic content integrity")
            if prefix == "train":
                weights = path.with_name("weights.pt")
                require(weights.resolve().parent == path.parent and fingerprint(weights) == diag["weights"],
                        "diagnostic checkpoint integrity")


def summary(row):
    """Fixed allowlist. Never serialize the record, error text, user IDs or confirmation results."""
    trials = {str(item["seed"]):item["metrics"] for item in row["trials"]}
    result = {}
    for seed in map(str, row["random_seeds"]):
        diag = row.get("diagnostics", {}).get(seed, {})
        epochs = diag.get("training_diagnostics", {}).get("epochs", [])
        if not epochs:
            result[seed] = dict(status="NOT_COLLECTED" if seed in trials else "NO_COMPLETED_TRAINING")
            continue
        grad = diag["gradient_statistics"]
        value = result[seed] = dict(epochs=len(epochs),
            last_epochs=[dict(epoch=e["epoch"], loss=e["training_loss"], updates=e["optimizer_steps"])
                         for e in epochs[-4:]], total_updates=sum(e["optimizer_steps"] for e in epochs),
            gradient_l2_mean=grad["global_gradient_l2_norm"], gradient_samples=grad["samples"])
        search = diag.get("evaluation_diagnostics")
        if not search or seed not in trials:
            value.update(status="NO_SEARCH_RESULT")
            continue
        value.update(status="AVAILABLE", search=trials[seed], groups=search["groups"],
                     activity_cut=search["activity_cut"], head_items=search["head_items"])
        if "method" in row:
            proof = row["sampling_witnesses"][seed]
            value["sampling"] = dict(method=row["method"], draws=proof["draws"],
                                     mean_train_frequency=proof["mean_train_frequency"])
    return result


def outcome(row):
    change = row.get("change") or {}
    return dict(experiment=row["experiment_id"], decision=row["promotion_status"],
                bindings={s:d["binding"] for s,d in row.get("diagnostics",{}).items()},
                change={k:change[k] for k in ("file", "variable", "value") if k in change},
                gates={k:v["status"] for k,v in row["verification"].items()},
                failure=row.get("failure_type"),
                failed_checks={k:v["failed_checks"] for k,v in row["verification"].items() if v["failed_checks"]})


def compare(row, parent):
    result = dict(outcome(row), status="NOT_COMPARABLE")
    if not parent:
        return dict(result, reasons=["baseline has no parent" if not row["iteration"] else "parent unavailable"])
    if (parent["experiment_id"] != row["parent_experiment_id"] or parent["git_commit"] != row["parent_commit"]
            or parent["campaign_id"] != row["campaign_id"]):
        return dict(result, reasons=["parent mismatch"])
    paired = ExperimentComparator().compare(row, parent)
    result["reference"] = outcome(parent)
    if paired["status"] == "NOT_COMPARABLE":
        return dict(result, reasons=paired["reasons"])
    return dict(result, status="PAIRED_SEARCH", per_seed_delta=paired["per_seed_delta"],
                unpaired=[s for s in row["random_seeds"] if str(s) not in paired["per_seed_delta"]],
                numeric_changes=paired["numeric_changes"],
                both_passed_G4=all(x["verification"]["G4"]["status"]=="PASS" for x in (row,parent)))


def observe(manager, current, view, name, evidence_id):
    state = manager.state
    campaign = manager.task.campaign_id
    active = state["active"]
    require(current["iteration"] == active and current["phase"] == "PROPOSAL"
            and current["protocol_hash"] == state["protocol_hash"]
            and current["parent_iteration"] == state["champion"], "inactive observation")
    visible = {x["evidence_id"]:x["id"] for x in view["retrieved_memory"].get("experiments", [])
               if x["applicability"] == "SAME_SCOPE"}
    champion = f"{campaign}-{state['champion']:04d}"
    visible["EV:champion"] = champion

    def read(eid):
        require(eid in visible.values() or eid == state["baseline"], "experiment not visible")
        owner, _, suffix = eid.rpartition("-")
        require(owner == campaign and suffix.isdecimal() and 0 <= int(suffix) < active,
                "foreign or unfinished experiment")
        row = manager.db.get(int(suffix))
        require(row["campaign_id"] == campaign and row["experiment_id"] == eid
                and row["phase"] == "COMPLETED" and not row.get("sealed") and not row.get("hidden")
                and row["protocol_hash"] == state["protocol_hash"], "unavailable experiment")
        verify(manager.root, state, row)
        return row

    require(evidence_id in visible, "unknown observation")
    row = read(visible[evidence_id])
    if name == "diagnose":
        return dict(outcome(row), seeds=summary(row),
                    method="Search top 10. Active > median train length. Head = top 20% by train frequency "
                           "(ceil, smaller ID first). User means by activity, target recall by popularity. "
                           "Metrics require two users. Last four epochs, gradient L2 sampled at steps 1,51,...")
    ref = row["parent_experiment_id"]
    parent = read(ref) if ref and (ref in visible.values() or ref == state["baseline"]) else None
    return compare(row, parent)
