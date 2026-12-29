"""P7 task, metric, resource and source anchors. No model calls or dataset discovery."""
from pathlib import Path

from mle_rec import scoring
from mle_rec.schemas import TaskSpec, fingerprint, require
from ..datasets.movielens import public


def validate_task(path,commitment,scripted,*,runtime_live=None, root, read):
    ROOT = root
    CONFIG = root / "configs/benchmarks/p7.json"
    task = TaskSpec.load(path)
    if runtime_live is not None:
        expected = ("MovieLens-100K", "openai_compatible") if runtime_live else ("synthetic", "offline_reply")
        require((task.dataset_name,task.provider)==expected and not task.collect_diagnostics
                and task.training_config.get("device")=="cpu", "wrong P20.1 task or transport")
    p, cfg = task.protocol,read(CONFIG)
    require(path.resolve().parent==Path(task.dataset_path).parent and
            [Path(x) for x in (task.dataset_path,task.validation_path,task.confirmation_path)]==
            [path.resolve().parent/name for name in ("train.tsv","search.tsv","confirm.tsv")]
            and Path(task.source_dir)==ROOT/"backbone" and Path(task.train_entrypoint)==ROOT/"backbone/train.py"
            and Path(task.evaluation_entrypoint)==ROOT/"benchmark_p7/evaluate.py","unexpected P7 paths")
    require(task.context_mode=="ENHANCED_CONTEXT" and task.adapter=="torch"
            and task.task_type=="next_rating_basket" and task.mutation_mode=="NUMERIC_ONLY"
            and not task.mutation_policy and task.protected_files==["amazon.py"]
            and task.allowed_modifications=={scoring.MODEL:["DIM","INIT_STD"]}
            and task.verification_loss=="bce_logits" and task.metric_direction=="maximize"
            and [task.primary_metric,*task.secondary_metrics]==["NDCG@10","Recall@10","Hit@10"]
            and task.random_seeds==cfg["seeds"] and task.min_seed_wins==cfg["min_seed_wins"]
            and task.min_delta==cfg["min_delta"] and p["split"]=="validation"
            and p["tie_break"]=="item_id" and all(p[k]==cfg[k] for k in ("split_rule","ranking","k"))
            and p["config_sha256"]==fingerprint(CONFIG)
            and p["prepare_sha256"]==fingerprint(ROOT/"benchmark_p7/prepare.py"),"P7 rules mismatch")
    if task.dataset_name=="synthetic":
        require(scripted and task.training_config==dict(cfg["training"],epochs=1,batch_size=8,
                n_users=p["users"],n_items=p["items"],train_file=task.dataset_path),"synthetic CPU only")
    else:
        from acceptance.p8_campaign import check_contract, MANIFEST
        from benchmark_p7.calibrate import check_task
        check_contract(task)
        check_task(path)
        frozen = read(MANIFEST)
        original = frozen["primary"]
        require(frozen["status"]=="PASS" and original["config"]==cfg and original["protocol"]==p
                and original["final"]["commitment"]==commitment
                and fingerprint(MANIFEST.with_name("baseline_results.csv"))==frozen["results_sha256"]
                and all(fingerprint(ROOT/name)==sha for name,sha in original["source_sha256"].items()),
                "P7 anchor mismatch")
    public(task)
    return task
