"""Check authorization and input identity before creating a campaign store."""
from __future__ import annotations

import hashlib
from dataclasses import asdict
from pathlib import Path

from .. import campaign, sampling, scoring
from ..diagnostics import DatasetProfiler, P7_VERSION
from ..memory import Memory, size
from ..mutation import MutationPolicy
from ..schemas import Record, TaskSpec, dump, fingerprint, require, write
from ..storage import Store
from ..workspace import Workspace
from .runtime import _runtime, adapter_for, environment


def initialize(base: Path, t: TaskSpec, *, study: Record | None = None,
               config: campaign.CampaignSpec | None = None, replies: list | None = None) -> Path:
    root = (base / t.campaign_id).resolve()
    p7_study = (study or {}).get("comparison", {}).get("protocol") == "p7-v15"
    if _runtime(t, (study or {}).get("comparison")):
        require(config and config.stage == "BENCHMARK" and replies is None,
                "DeepSeek requires a frozen benchmark without scripted replies")
    if t.mutation_mode == sampling.VERSION:
        from ..p7_integrity import sampling_task
        require(config and (p7_study or config.stage=="OFFLINE"), "sampling requires a P7 campaign")
        sampling_task(t, benchmark=(root, study, config, replies) if p7_study else None)
    elif p7_study:
        from ..experiment.authorization import authorize
        authorize(root, t, study, config, replies)
    if t.provider == "offline_reply":
        required = {"plan_enhanced", "reflect_enhanced"}
        optional = set()
        if config and config.literature and config.literature.get("mode") in ("live","snapshot","replay"):
            optional = {"source_query_enhanced", "source_read_enhanced"}
        if config and config.actions is not None:
            required = {"actions", "reflect_enhanced"}
            optional = {"learn_skill_enhanced"} if config.skill_mode=="LEARNED_V1" else set()
        require(config and (config.stage == "OFFLINE" or p7_study) and (config.skill_mode == "STATIC"
                or config.actions is not None and config.skill_mode=="LEARNED_V1")
                and t.context_mode == "ENHANCED_CONTEXT" and t.adapter == "torch"
                and t.training_config.get("device") == "cpu" and (not study or p7_study)
                and isinstance(replies, list) and 0 < len(replies) <= t.max_iterations
                and all(isinstance(x, dict) and required <= set(x) <= required | optional
                        and size(x) <= 16384 for x in replies), "invalid offline replies")
    if t.mutation_mode == scoring.VERSION:
        require(t.provider == "offline_reply" or p7_study, "BPR generation requires offline replies")
    require(t.provider!="local_policy" or (study and study.get("comparison") and config
            and config.stage=="BENCHMARK"),"local policy requires a study")
    mode = (config.actions or {}).get("diagnostics") if config else None
    if mode is not None or (t.collect_diagnostics and t.protocol.get("ranking")=="full-unseen-train-catalog"):
        from ..observations import validate_task
        validate_task(t, mode)
    workspace = Workspace(root, t)
    adapter_for(t, workspace).check()
    inputs = t.inputs()
    env = environment()
    contract = dump([inputs, asdict(t), env])
    state = dict(status="CREATED", champion=None, baseline=None, active=None, iterations=0, study=study,
                 calls=0, seconds=0.0, reason=None, inputs=inputs, environment=env,
                 train_bytes=Path(t.dataset_path).stat().st_size if t.adapter == "torch" else None,
                 original=workspace.manifest(Path(t.source_dir)),
                 protocol_hash=hashlib.sha256(contract.encode()).hexdigest())
    policy = MutationPolicy.parse(t)
    if t.provider == "offline_reply":
        state["replies"] = replies
    if policy.level == "L2":
        from .. import sandbox
        state["isolation_proof"] = sandbox.check()
    root.mkdir(parents=True, exist_ok=False)
    if policy.level != "L0":
        write(root / "mutation_policy.json", dump(asdict(policy)))
    if t.collect_diagnostics and t.adapter == "torch" and mode != P7_VERSION:
        profile, groups = DatasetProfiler().profile(Path(t.dataset_path), t.protocol)
        require(profile["dataset_hash"] == inputs[t.dataset_path], "dataset changed")
        state["profile_files"] = {}
        for name, value in (("dataset_profile.json", profile), ("dataset_groups.json", groups)):
            write(root / name, dump(value))
            state["profile_files"][name] = fingerprint(root / name)
    db = Store(root, create=True)
    try:
        if (root.parent / "knowledge.sqlite3").exists():
            if config is None:
                Memory(root.parent, db.db)
        if config is not None:
            campaign.initialize(root,db,t,state,config)
        if (root.parent / "knowledge.sqlite3").exists():
            require(not db.db.execute("SELECT 1 FROM mem.episodes WHERE campaign=?",
                                      (t.campaign_id,)).fetchone(), "campaign ID already archived")
        db.initialize(asdict(t), state)
        write(root / "task.resolved.json", dump(asdict(t)))
        write(root / "environment.json", dump(env))
    finally:
        db.db.close()
    return root
