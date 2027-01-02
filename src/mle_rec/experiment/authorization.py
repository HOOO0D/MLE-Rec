"""Authorize only the exact frozen main assignment or its independent validation arm."""
from dataclasses import replace

from .. import study_runner
from ..schemas import require
from ..skills import digest
from .assignment import resolve
from .design import VERSION


def authorize(folder,t,study,config,replies):
    base = next((p for p in folder.parents if (p/"batch.json").is_file()),None)
    require(base and not (base/"sealed.json").exists(),"inactive P7 study")
    spec,task = study_runner.load(base)
    require(spec["version"]==VERSION and study["batch"]==digest(spec) and config.stage=="BENCHMARK",
            "unauthorized benchmark")
    cell = next((c for c in spec["cells"] if folder.is_relative_to(study_runner.directory(base,c))),None)
    require(cell,"unknown arm")
    expected = resolve(spec,task,cell)
    if folder==study_runner.directory(base,cell)/cell["id"]:
        require(expected==(t,study,config,replies),"changed P7 campaign")
    else:
        original,initial,_,_ = expected
        if "runtime" in spec:
            from .. import live_cycle
            require(spec["runtime"]["unit"]=="LIVE-C" and study["comparison"].get("role") in ("A","B")
                    and study["comparison"].get("runtime")==spec["runtime"] and config.skill_mode=="STATIC"
                    and t.provider=="deepseek" and replies is None, "invalid LIVE-C assignment")
            live_cycle.authorize(folder,t,study,config,replies,spec,cell,original,initial)
            return live_cycle.VERSION
        if "skill_cycle" in spec:
            from .. import paired_cycle
            paired_cycle.authorize(folder,t,study,config,replies,spec,cell,original,initial)
            return paired_cycle.VERSION
        require(folder.is_relative_to(study_runner.directory(base,cell)/"studies")
                and initial["comparison"]==study["comparison"] and config.skill_mode=="STATIC"
                and spec["live"] and initial["comparison"]["evolve"]
                and t==replace(original,campaign_id=t.campaign_id,random_seeds=spec["study_training_seeds"],
                    min_seed_wins=2,max_iterations=spec["study_rounds"],llm_call_budget=3*spec["study_rounds"]),
                "invalid independent validation")
