"""P6.5. Explicit batches, one root per independent campaign, no automatic paid matrix."""
from __future__ import annotations

from contextlib import closing
from dataclasses import asdict, replace
import json
import os
from pathlib import Path
import random
import shutil
import subprocess
import time

from filelock import FileLock

from .ablation import GROUPS, CONFIG, NUMERIC, PROMPT, snapshot, static_skills, transfer
from .campaign import CampaignSpec
from .harness import Harness, environment
from .llm import settings
from .memory import Memory, scope_of
from .mutation import VARIANTS
from .schemas import TaskSpec, dump, fingerprint, require, write
from .skills import digest
from .storage import Store
from .study import validate
from .package_files import package_files

ROOT=Path(__file__).resolve().parents[2]


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def sources():
    files=[ROOT/"study_runner.py",*CONFIG.glob("*.json"),*(ROOT/"backbone").glob("*.py"),
           *package_files().values()]
    return {p.relative_to(ROOT).as_posix():fingerprint(p) for p in sorted(files)}


def archive(root, hashes):
    # Capture even uncommitted changes in a separate local Git repository.
    code=root/"frozen-code"
    code.mkdir()
    for name,sha in hashes.items():
        dest=code/name
        dest.parent.mkdir(exist_ok=True,parents=True)
        shutil.copyfile(ROOT/name,dest)
        require(fingerprint(dest)==sha,"source changed during freeze")
    from .workspace import git_environment
    env = git_environment()
    def git(*args):
        return subprocess.check_output(["git","-c","core.autocrlf=false","-c","user.name=Study",
            "-c","user.email=study@localhost",*args],cwd=code,env=env,timeout=30).decode().strip()
    git("init","--quiet")
    git("add","-f","--","src","benchmarks","backbone","configs","study_runner.py")
    commit=git("commit-tree",git("write-tree"),"-m","P6.5 protocol snapshot")
    # Windows can briefly lock a freshly created ref. Only retry this idempotent
    # write inside the new snapshot, never a worker or a provider request.
    for attempt in range(8):
        try:
            git("update-ref","HEAD",commit)
            require(git("rev-parse","--verify","HEAD")==commit,"snapshot ref mismatch")
            break
        except subprocess.CalledProcessError:
            if os.name!="nt" or attempt==7:
                raise
            time.sleep(0.15*2**attempt)
    return dict(harness_commit=commit,backbone_commit=commit,backbone_tree=git("rev-parse","HEAD:backbone"))


def freeze(root: Path, task: TaskSpec, groups, seeds, *, vault=None, live=False,
           wall=3600, agent_snapshot=None, transport=None, study_rounds=3, retrieval=None,
           literature_by_group=None, learned_groups=(), actions_by_group=None):
    require(task.provider!="deepseek", "DeepSeek is reserved for p201-a")
    if actions_by_group is not None:
        require(isinstance(actions_by_group,dict) and set(actions_by_group)<=set(groups)
                and retrieval is not None and not transport, "invalid action groups")
    if learned_groups:
        require(set(learned_groups) <= set(groups) & {"G5", "G6"} and not transport
                and task.distill_interval >= 3 and (retrieval or {}).get("mode") != "off",
                "invalid learned group")
    if literature_by_group is not None:
        from .sources import policy
        require(isinstance(literature_by_group, dict) and set(literature_by_group) <= set(groups),
                "unauthorized literature group")
        literature_by_group = {g: policy(p, study=True) for g, p in literature_by_group.items()}
    if retrieval is not None:
        from .retrieval import policy
        retrieval = policy(retrieval)
        require(not transport, "retrieval studies require group-local memory")
    require(groups and len(set(groups))==len(groups) and set(groups)<=GROUPS.keys(),"select explicit arms")
    require(task.distill_interval>=2 and task.training_config.get("device","cpu") in ("cpu","cuda"),
            "unsupported benchmark training configuration")
    require(seeds and len(set(seeds))==len(seeds) and all(type(i) is int and 0<=i<2**32 for i in seeds),
            "distinct search seeds required")
    require(task.mutation_mode in ("NUMERIC_ONLY", "CONTROLLED_CODE_EVOLUTION")
            and task.mutation_policy.get("level","L0") in ("L0","L1"),"separate code evolution track")
    require(task.context_mode=="ENHANCED_CONTEXT" and study_rounds>=3 and type(wall) is int and wall>0,
            "unsupported study protocol")
    provider=settings() if live else dict(model="local_policy")
    if live:
        require(task.adapter=="torch" and task.provider=="openai_compatible","real service needs real task")
    else:
        require(task.training_config.get("device","cpu")=="cpu","offline studies are CPU only")
    hidden=None
    if task.adapter=="torch":
        require(Path(task.source_dir).resolve()==(ROOT/"backbone").resolve()
                and Path(task.train_entrypoint).resolve()==ROOT/"backbone/train.py"
                and Path(task.evaluation_entrypoint).resolve()==ROOT/"backbone/evaluate.py",
                "untrusted benchmark entries")
        require(vault and task.confirmation_path and task.protocol.get("split_rule")=="amazon-user-time-distinct-4way-v1",
                "independent research split required")
        require(not root.resolve().is_relative_to(vault.resolve()) and
                not vault.resolve().is_relative_to(root.resolve()),"vault inside search")
        meta=read(vault/"manifest.json")
        require(meta["dataset"]==task.protocol["csv_sha256"] and
            [meta["train"],meta["search"]["sha256"],meta["confirmation"]["sha256"]]==
            [fingerprint(Path(x)) for x in (task.dataset_path,task.validation_path,task.confirmation_path)]
            and meta["final"]["sha256"]==fingerprint(vault/"labels.tsv"),"benchmark mismatch")
        hidden=dict(manifest=fingerprint(vault/"manifest.json"),protocol=meta["version"])
    variants=[None]
    transfers={}
    if agent_snapshot:
        require(list(groups)==["G1"] and transport,"transfer requires G1 base and explicit variants")
        variants=list(transport)
        require(len(set(variants))==len(variants),"duplicate transfer arm")
        transfers={v:transfer(agent_snapshot,task,v,digest(provider)) for v in variants}
    cells=[]
    for seed in seeds:
        block=[dict(id=f"{g}_{seed}"+(f"_{v}" if v else ""),group=g,seed=seed,variant=v)
               for g in groups for v in variants]
        random.Random(seed).shuffle(block)
        cells.extend(block)
    require(not (set(task.random_seeds)&{1042,1043}) or not set(groups)&{"G5","G6"},
            "study seeds overlap search")
    root.mkdir(parents=True,exist_ok=False)
    hashes=sources()
    spec=dict(version=PROMPT,task=asdict(task),groups=GROUPS,inputs=task.inputs(),live=live,wall=wall,
        source_snapshot=agent_snapshot["sha256"] if agent_snapshot else None,
        source=hashes,git=archive(root,hashes),environment=environment(),provider=provider,
        sampling=dict(temperature=.5,remote_seed=None,max_tokens=2048),cells=cells,search_seeds=seeds,
        hidden=hidden,static=static_skills(),initial_memory=[],transfer=transfers,
        search_space=VARIANTS if task.mutation_policy.get("level")=="L1" else NUMERIC,
        study_rounds=study_rounds,study_training_seeds=[1042,1043],study_wall_per_arm=3600,
        termination=dict(max_failures=3,uninformative=3,invalid=2,review_after=3),
        study_boundary=task.distill_interval,study_limit=1,duplicate_guard="same parent and edit, every arm")
    if retrieval is not None:
        spec["retrieval"] = retrieval
    if literature_by_group is not None:
        spec["literature_by_group"] = literature_by_group
    if learned_groups:
        spec["learned_groups"] = sorted(set(learned_groups))
    if actions_by_group is not None:
        spec["actions_by_group"] = actions_by_group
    write(root/"batch.json",dump(spec))
    write(root/"freeze.json",dump(dict(sha256=digest(spec))))
    return spec


def load(root):
    spec=read(root/"batch.json")
    require(read(root/"freeze.json")["sha256"]==digest(spec),"batch changed")
    if spec["version"]=="p7-v15":
        from .v15 import verify
        return verify(root,spec)
    require("runtime" not in spec and spec["task"]["provider"]!="deepseek", "runtime requires P7")
    task=TaskSpec(**spec["task"])
    require(spec["inputs"]==task.inputs() and spec["source"]==sources()
            and spec["environment"]==environment(),"source, split or environment changed")
    return spec,task


def directory(root,cell):
    return root/"arms"/cell["id"]


def history(folder):
    with closing(Store(folder).db) as db:
        return [json.loads(x) for x, in db.execute("SELECT record FROM experiments ORDER BY iteration")]


def checkpoint(folder):
    store=Store(folder)
    try:
        return store.load()[1]
    finally:
        store.db.close()


def validate_boundary(base,folder,t,arm,spec,state):
    if "runtime" in (spec or {}):
        from . import live_cycle
        require(spec["runtime"]==arm.get("runtime") and spec["runtime"]["unit"]=="LIVE-C"
                and arm.get("role")=="main" and state["iterations"]==live_cycle.learned.cutoff(history(folder)) and "skill_cycle" not in spec,
                "invalid LIVE-C boundary")
        return live_cycle.boundary(base,folder,t,arm,spec,state)
    if "skill_cycle" in (spec or {}):
        from . import paired_cycle
        require(spec["skill_cycle"] == arm.get("skill_cycle") == paired_cycle.VERSION, "invalid skill cycle")
        return paired_cycle.boundary(base,folder,t,arm,spec,state)
    # A single independently budgeted study. Incomplete studies never activate a skill.
    marker=base/"study_reservation.json"
    if marker.exists():
        return
    store=Store(folder)
    started=time.time()
    try:
        memory=Memory(base,store.db)
        candidates=memory.skills.list(scope_of(t,state),"CANDIDATE")
        if not candidates:
            return
        skill=sorted(candidates,key=lambda x:(x["category"],x["version"]))[0]
        write(marker,dump(dict(id=skill["skill_id"],version=skill["version"],start=started)))
        other=replace(t,max_iterations=spec["study_rounds"],random_seeds=spec["study_training_seeds"],
            llm_call_budget=3*spec["study_rounds"],min_seed_wins=2)
        require(set(other.random_seeds).isdisjoint(t.random_seeds),"study seeds overlap")
        try:
            result=validate(base,memory,skill["skill_id"],skill["version"],other,
                comparison=arm,initial=state["skill_snapshot"],batch=digest(spec))
        except (RuntimeError,ValueError,OSError) as exc:
            result=dict(decision="INCONCLUSIVE",error=type(exc).__name__)
        if result["decision"]=="VALIDATED":
            with store.db:
                memory.skills.activate(skill["skill_id"],skill["version"])
        write(base/"study_result.json",dump(dict(outcome=result,wall=time.time()-started)))
    finally:
        store.db.close()


def run_cell(root: Path, cell_id: str, *, authorize_live=False, resume=False, baseline_only=False,
             simulate=None, approve_batch=None, price_date=None):
    with FileLock(root/".batch.lock",timeout=0):
        spec,task=load(root)
        require(not (root/"sealed.json").exists(),"batch sealed")
        cell=next((c for c in spec["cells"] if c["id"]==cell_id),None)
        require(cell,"unknown campaign")
        require("runtime" in spec or (not simulate and approve_batch is None and price_date is None),
                "P20.1 controls require a P20.1 batch")
        if spec["version"]=="p7-v15":
            from .v15 import execute
            return execute(root,spec,task,cell,authorize_live,resume,baseline_only,
                           simulate=simulate,approve_batch=approve_batch,price_date=price_date)
        require(not baseline_only,"baseline-only requires p7-v15")
        arm=dict(spec["groups"][cell["group"]],search_seed=cell["seed"],sampling=spec["sampling"])
        if cell["group"] in spec.get("learned_groups", []):
            arm["distill"] = "LEARNED_V1"
        if spec["live"]:
            require(authorize_live and settings()==spec["provider"],"explicit matching live provider required")
        local=arm["policy"]=="uniform" or not spec["live"]
        skills=spec["static"] if arm["static"] else []
        if cell["variant"]:
            projection=spec["transfer"][cell["variant"]]
            arm.update(references=projection["references"],source=projection["source"])
            skills=projection["skills"]
        base=directory(root,cell)
        t=replace(task,campaign_id=cell_id,provider="local_policy" if local else "openai_compatible")
        config=CampaignSpec("Improve paired validation within the frozen finite space.",spec["wall"],
            stage="BENCHMARK",skill_mode=arm["distill"],retrieval=spec.get("retrieval"),
            actions=spec.get("actions_by_group",{}).get(cell["group"]),
            literature=spec.get("literature_by_group", {}).get(cell["group"]))
        folder=base/cell_id
        if config.actions is not None and not config.actions.get("skills"):
            skills=[]
        study=dict(skills=skills,comparison=arm,batch=digest(spec))
        if resume:
            h=Harness(folder)
            state=checkpoint(folder)
            require(state["study"]==study,"different study")
            state=h.run("resume")
            if state["status"]=="CREATED":
                state=h.run("baseline")
        else:
            base.mkdir(parents=True,exist_ok=False)
            h=Harness.initialize(base,t,study=study,config=config)
            state=h.run("baseline")
        while state["status"]=="READY":
            if arm["distill"]!="STATIC" and state["iterations"]==spec["study_boundary"]:
                validate_boundary(base,folder,t,arm,spec,state)
            state=h.run("run")
        if state["status"]=="COMPLETED":
            store=Store(folder)
            try:
                memory=Memory(base,store.db)
                active=memory.skills.list(scope_of(t,state),"ACTIVE")
                snap=snapshot(t,state,store.history(),active)
                write(base/"agent_snapshot.json",dump(snap))
            finally:
                store.db.close()
        return state


def seal(root):
    with FileLock(root/".batch.lock",timeout=0):
        spec,task=load(root)
        require(not (root/"sealed.json").exists(),"already sealed")
        if spec["version"]=="p7-v15":
            from .v15 import closure
            receipt=closure(root,spec,task)
            write(root/"sealed.json",dump(receipt))
            return digest(receipt)
        winners={}
        for cell in spec["cells"]:
            folder=directory(root,cell)/cell["id"]
            s=checkpoint(folder)
            require(s["status"] in ("COMPLETED","FAILED") and s["active"] is None and
                    s["study"]["batch"]==digest(spec),"all searches must finish first")
            rows=history(folder)
            require(rows and all(r["phase"]=="COMPLETED" for r in rows),"unfinished experiment")
            winner=rows[s["champion"]] if s["champion"] is not None else None
            if winner:
                require(winner["promotion_status"] in ("BASELINE","PROMOTED") and
                    (not winner["iteration"] or winner["verification"]["G4"]["status"]=="PASS"),
                    "unconfirmed Champion")
            winners[cell["id"]]=dict(history=digest(rows),champion=digest(winner),index=s["champion"])
        write(root/"sealed.json",dump(dict(batch=digest(spec),winners=winners)))
