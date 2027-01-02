"""P19 offline policy and common transaction engine for isolated paired studies.

StudyRunner owns the batch lock. mem.studies owns the reservation and transitions;
the child Harness databases own their experiments, calls and worker receipts. Files
are immutable projections, never permission to start another arm.
"""
from contextlib import closing, contextmanager
from copy import deepcopy
from dataclasses import asdict, replace
import json
import math
from pathlib import Path
import sqlite3

from . import actions, campaign, observations, p7_integrity, study, study_runner as runner
from .skills import contract as skill_contract
from .skills import evidence as skill_evidence
from .skills import lifecycle as skill_lifecycle
from . import verification
from .adapters import EvaluationAdapter
from .agent import ResearchAgent
from .harness import Harness
from .memory import Memory, scope_of
from .policy import PromotionPolicy
from .schemas import dump, fingerprint, number, require, write
from .skills import SkillLibrary, digest
from .storage import Store
from .workspace import Workspace


VERSION = "bootstrap-v1"
CELL = dict(id="Active_17", group="Active", seed=17, variant=None)
SEEDS = [1042, 1043]
FINAL = ("DECIDED", "ACTIVATED", "PUBLISHED")


def checkpoint(stage):
    """Fault-injection seam, called only after the corresponding durable commit."""


@contextmanager
def _reconcile():
    try:
        yield
    except (ValueError, KeyError, TypeError, IndexError, AttributeError, OSError,
            sqlite3.Error, verification.GateError) as exc:
        raise ValueError(f"PAUSED: paired study requires reconciliation / 暂停核账: {exc}") from exc


def _file(path, value, *, create=False):
    require(path.resolve() == path.absolute(), "foreign study path")
    if create and not path.exists():
        write(path, dump(value))
    require(digest(runner.read(path)) == digest(value), f"changed {path.name}")


def _contract(t, assignment, config, replies):
    return digest([asdict(t), assignment, asdict(config), replies])


def _candidate(memory, t, state, rows):
    """Recover the pre-validation version, not the possibly activated advice."""
    db = memory.db
    events = db.execute("SELECT status,snapshot FROM mem.skill_events ORDER BY rowid").fetchall()
    skills = memory.skills.list()
    at = skill_lifecycle.cutoff(rows) if t.provider == "deepseek" else 3
    row = rows[at] if len(rows) > at else {}
    output = row.get("learned_output")
    if t.provider == "deepseek":
        event = row.get("skill_event")
        expected = []
        if output is not None:
            triggers = [skill_contract.MODE, "new" if output["method"] else "abstain"]
            require(event and event["triggers"] == triggers, "missing induction event")
            expected.append((row["experiment_id"], dump(triggers), dump(event["versions"])))
        require(not any(r.get("skill_event") for r in rows if r is not row) and
                (output is not None or not event) and
                db.execute("SELECT episode,triggers,versions FROM mem.distillations").fetchall() == expected,
                "unexpected LIVE-C distillation")
    if output is not None:
        ctx = skill_evidence.evidence(memory, t, state, at)
        require(row["learned_context_sha256"] == digest(ctx) and
                row["structured_reflection"].get("request_skill") is True and
                any(c["operation"] == skill_contract.OP and c["status"] == ("OK" if t.provider == "deepseek" else "LOCAL") and
                    row["operation_results"][c["key"]] == output for c in row["llm_calls"]),
                "unbound induction")
        skill_contract.validate(ctx, output)
    if not output or output["method"] is None:
        require(not skills and not events and not (row.get("skill_event") or {}).get("versions"),
                "unexpected candidate")
        return None
    item = output["method"]
    scope = scope_of(t, state)
    eid = row["experiment_id"]
    sid = "learned-" + digest([scope, eid, item])[:24]
    versions = [[sid, 1]]
    require(len(skills) == 1 and len(events) >= 2 and events[1][0] == "CANDIDATE" and
            row["skill_event"]["versions"] == versions and
            db.execute("SELECT episode,versions FROM mem.distillations").fetchall() == [(eid, dump(versions))],
            "missing or duplicate induction")
    frozen = SkillLibrary._decode(events[1][1])
    evidence = frozen["supporting_experiments"] + frozen["counter_evidence"]
    require(frozen["skill_id"] == sid and frozen["version"] == 1 and frozen["method"] == item and
            frozen["origin"] == "AGENT" and frozen["strategy"] == skill_contract.MODE and item["action"] == "new" and
            frozen["validation_status"] == "CANDIDATE" and frozen["confidence"] == .25 and
            frozen["episode"] == eid and frozen["iteration"] == at and frozen["campaign"] == t.campaign_id and
            frozen["group"] == state["study"]["batch"] and frozen["scope"] == scope and
            not frozen["validation_ids"] and frozen["counter_evidence"] == item["counter_evidence"] and
            len(set(evidence)) == len(evidence) and 2 <= len(evidence) < at, "invalid or duplicate candidate evidence")
    for key in evidence:
        fact = memory.episode(key)["OBSERVED_FACT"]
        require(fact["random_seeds"] == t.random_seeds and set(SEEDS).isdisjoint(fact["random_seeds"]) and
                fact["trials"] == rows[fact["iteration"]]["trials"], "generation seeds overlap or changed evidence")
    return frozen


def _plan(original, initial, spec, frozen, rows):
    batch = digest(spec)
    source = digest(rows[:4])
    if frozen is None:
        return dict(decision="NO_CANDIDATE", batch=batch, source=source, arms={},
                    reason="no eligible induction at the frozen boundary"), {}
    from .cycle_policy import validation
    uid = digest([batch, source, frozen])[:16]
    allocation = {"A": [], "B": [SkillLibrary.advice(frozen)]}
    runs = {name: validation(original, initial, spec, f"v{uid}{name}", advice)
            for name, advice in allocation.items()}
    t, assignment, cfg, _ = runs["A"]
    require(t == replace(original, campaign_id=t.campaign_id, random_seeds=SEEDS, min_seed_wins=2,
                         max_iterations=3, llm_call_budget=t.llm_call_budget, gpu_budget=t.gpu_budget,
                         max_repairs=t.max_repairs, experiment_timeout=t.experiment_timeout),
            "validation changes the original task")
    for name, (task, selected, policy, script) in runs.items():
        require(task == replace(t, campaign_id=f"v{uid}{name}") and task.provider == "offline_reply" and
                task.random_seeds == SEEDS and task.max_iterations == 3 and task.min_seed_wins == 2 and
                selected == dict(assignment, skills=allocation[name]) and selected["batch"] == batch and
                selected["comparison"]["protocol"] == "p7-v15" and policy == cfg and
                policy.stage == "BENCHMARK" and policy.skill_mode == "STATIC" and policy.actions["skills"] and
                not policy.literature and not policy.api_retries and not policy.invalid_retries and
                len(script) == 3 and sum(len(r["actions"]) + 1 for r in script) <= task.llm_call_budget,
                "invalid independent validation contract")
    budgets = dict(gpu=t.gpu_budget, iterations=t.max_iterations, calls=t.llm_call_budget,
                   timeout=t.experiment_timeout, repairs=t.max_repairs, wall=cfg.max_wall_seconds,
                   steps=cfg.actions.get("steps", 6), tools=cfg.actions.get("tools", 4), tokens=0, usd=0, requests=0)
    totals = dict(iterations=6, calls=2*t.llm_call_budget, seconds=2*t.gpu_budget["campaign_seconds"],
                  wall=2*cfg.max_wall_seconds, tokens=0, usd=0, requests=0)
    return dict(study_id=uid, skill_id=frozen["skill_id"], version=frozen["version"],
                scope=frozen["scope"], created_at=frozen["updated_at"], batch=batch, source=source,
                candidate_sha256=digest(frozen), content_hash=frozen["content_hash"],
                provider=t.provider, model=t.provider, task=t.task_name, task_fingerprint=digest(asdict(t)),
                protocol=digest(t.protocol), seeds=t.random_seeds, held_out_seeds=True,
                evidence=frozen["supporting_experiments"] + frozen["counter_evidence"],
                budgets=budgets, total_budgets=totals, allocation=allocation, arms={},
                contracts={k: _contract(*v) for k, v in runs.items()}, rule="paired-passes-v1",
                qualification="synthetic offline fixture only; not a live qualification",
                quality_measure="structured hypothesis proxy", resource_measure="CPU worker and local tool seconds",
                decision="PENDING", phase="RESERVED"), runs


@contextmanager
def _parent(base, folder, t, arm, spec, state, *, readonly):
    from .experiment.assignment import resolve
    root = base.parent.parent
    require(base == runner.directory(root, CELL) and folder == base/CELL["id"] and
            folder.absolute() == folder.resolve() and (base/"knowledge.sqlite3").is_file(), "wrong study root")
    require(readonly or not any((p/"sealed.json").exists() for p in (root, base, folder)), "sealed study")
    require(spec.get("skill_cycle") == VERSION and spec["version"] == "p7-v15" and spec["live"] is False and
            spec["cells"] == [CELL] and spec["study_boundary"] == spec["study_rounds"] == 3 and
            spec["study_training_seeds"] == SEEDS and set(SEEDS).isdisjoint(t.random_seeds) and
            t.max_iterations == 4 and t.distill_interval == 3 and t.provider == "offline_reply" and
            t.dataset_name == "synthetic" and t.training_config["device"] == "cpu" and
            t.mutation_mode == "p7-sampler-v1" and t.collect_diagnostics and
            spec["diagnostics"] == "p7-observe-v1", "wrong paired study protocol or overlapping seeds")
    batch, raw = runner.load(root)
    require(digest(batch) == digest(spec), "different frozen batch")
    original, initial, config, replies = resolve(batch, raw, CELL)
    store = Store(folder)
    with closing(store.db) as db:
        db.execute("PRAGMA query_only=ON" if readonly else "PRAGMA query_only=OFF")
        saved, live = store.load()
        rows = store.history()
        # Harness.resume records an idle intervention in memory only (no active row to save).
        idle = dict(live, interventions=[*live.get("interventions", []), dict(action="resume", iteration=None)])
        require(t == original == saved and initial == dict(skills=[], comparison=arm, batch=digest(spec)) and
                config.skill_mode == skill_contract.MODE and initial == live["study"] and replies == live["replies"] and
                (state is None or digest(state) in (digest(live), digest(idle))) and live["active"] is None and
                ((readonly and live["status"] in ("COMPLETED", "FAILED")) or
                 (live["status"] == "READY" and live["iterations"] == 3)) and
                live["inputs"] == spec["inputs"] and live["original"] == Workspace(folder,t).manifest(Path(t.source_dir)) and
                live["protocol_hash"] == digest([live["inputs"], asdict(t), live["environment"]]) and
                len(rows) == live["iterations"] + 1 and all(r["phase"] == "COMPLETED" and
                    r["experiment_id"] == f"{t.campaign_id}-{i:04d}" and r["iteration"] == i and
                    r["protocol_hash"] == live["protocol_hash"] for i, r in enumerate(rows)),
                "untrusted parent campaign or wrong boundary")
        require(not any(r.get("skills_used") for r in rows[:4]) and
                (len(rows) > 4 or not live["skill_snapshot"] and not live["used_studies"]), "early exposure")
        memory = Memory(base, db)
        frozen = _candidate(memory, t, live, rows)
        plan, runs = _plan(t, initial, spec, frozen, rows)
        yield memory, frozen, plan, runs, rows


def _record(db, plan):
    entries = db.execute("SELECT id,skill,version,report FROM mem.studies").fetchall()
    if not entries:
        return None
    require(len(entries) == 1 and entries[0][:3] == (plan.get("study_id"), plan.get("skill_id"), plan.get("version")),
            "foreign study or seeds already reserved")
    report = json.loads(entries[0][3])
    phase = report["phase"]
    require(phase in ("RESERVED", "A_RUNNING", "A_DONE", "B_RUNNING", *FINAL) and
            all(digest(report[k]) == digest(v) for k,v in plan.items() if k not in ("phase", "decision", "arms")),
            "changed study plan")
    if phase not in FINAL:
        keys = {"A"} if phase in ("A_DONE", "B_RUNNING") else set()
        require(report == dict(plan, phase=phase, arms=report["arms"]) and report["arms"].keys() == keys,
                "invalid pending study")
    return report


def _files(base, plan, *, create=False):
    folder = base/"studies"/plan["study_id"]
    require(folder.resolve() == folder.absolute(), "foreign study directory")
    if create:
        folder.mkdir(parents=True, exist_ok=True)
    require(list((base/"studies").iterdir()) == [folder], "multiple validation roots")
    _file(folder/"plan.json", plan, create=create)
    _file(base/"study_reservation.json", dict(id=plan["skill_id"], version=plan["version"],
          study_id=plan["study_id"], batch=plan["batch"], plan_sha256=digest(plan)), create=create)
    return folder


def _lifecycle(memory, frozen, report):
    statuses = ["PROPOSED", "CANDIDATE"]
    expected = dict(frozen)
    if report["decision"] == "VALIDATED":
        statuses.append("VALIDATED")
        if report["phase"] in ("ACTIVATED", "PUBLISHED"):
            statuses.append("ACTIVE")
        expected.update(confidence=.75, validation_ids=[report["study_id"]])
    elif report["decision"] == "REJECTED":
        statuses.append("DEPRECATED")
        expected.update(confidence=0., validation_ids=[report["study_id"]],
                        counter_evidence=frozen["counter_evidence"] + [report["study_id"]])
    current = memory.skills.get(frozen["skill_id"], frozen["version"])
    events = memory.db.execute("SELECT id,version,status,snapshot FROM mem.skill_events ORDER BY rowid").fetchall()
    require([e[:3] for e in events] == [(frozen["skill_id"], frozen["version"], s) for s in statuses] and
            json.loads(events[-1][3]) == current == dict(expected, validation_status=statuses[-1],
                                                        updated_at=current["updated_at"]) and
            memory.skills.list(frozen["scope"], statuses[-1]) == [current], "changed or revoked skill")
    return current


def _transition(memory, frozen, old, new):
    db = memory.db
    with db:
        db.execute("BEGIN IMMEDIATE")
        if old is None:
            require(not db.execute("SELECT 1 FROM mem.studies").fetchone(), "duplicate study")
            db.execute("INSERT INTO mem.studies VALUES(?,?,?,?)",
                       (new["study_id"], new["skill_id"], new["version"], dump(new)))
        else:
            require(db.execute("UPDATE mem.studies SET report=? WHERE id=? AND report=?",
                               (dump(new), old["study_id"], dump(old))).rowcount == 1, "stale study")
        skill = _lifecycle(memory, frozen, old or new)
        if new["phase"] == "DECIDED":
            memory.skills._outcome(skill, new)
        elif new["phase"] == "ACTIVATED" and new["decision"] == "VALIDATED":
            memory.skills.activate(new["skill_id"], new["version"])
        _lifecycle(memory, frozen, new)
    return new


def authorize(folder, t, study, config, replies, spec, cell, original, initial):
    """Called from experiment.authorization.authorize, never from a script or a model."""
    require(cell == CELL, "invalid child cell")
    _authorize(_parent, folder, t, study, config, replies, spec, cell, original, initial)


def _authorize(parent, folder, t, study, config, replies, spec, cell, original, initial):
    with _reconcile():
        require(len(folder.parents) >= 6, "invalid child cell")
        base = folder.parents[3]
        name = folder.parent.name
        with parent(base, base/cell["id"], original, initial["comparison"], spec, None,
                     readonly=False) as (memory, frozen, plan, runs, _):
            require(name in runs and initial == dict(skills=[], comparison=initial["comparison"], batch=digest(spec)),
                    "unknown assignment")
            path = _files(base, plan)
            record = _record(memory.db, plan)
            require(record and record["phase"] == name + "_RUNNING" and
                    folder == path/name/runs[name][0].campaign_id and folder.resolve() == folder and
                    not (base/"study_result.json").exists() and not (path/"report.json").exists() and
                    _contract(t, study, config, replies) == plan["contracts"][name], "invalid paired assignment")
            _lifecycle(memory, frozen, record)
            if name == "B":
                require(_inspect(path/"A", runs["A"], plan, final=True) == record["arms"]["A"], "control drift")


def _meter(folder, t, state, rows, final):
    """Reconcile SQLite charges, including baseline preparation and in-flight receipts."""
    calls = []
    remote = getattr(t, "provider", None) == "deepseek"
    tools = ("skills", "diagnose", "memory", "compare") + (("history",) if remote else ())
    for row in rows:
        entries = row.get("llm_calls", [])
        keys = [c["key"] for c in entries]
        if remote:
            from .research_trace import check_calls
            check_calls(state, row)
        else:
            require(len(set(keys)) == len(keys) == row["provider_calls"] and
                    all(c["model"] == "offline_reply" and c["status"] in ("LOCAL", "INVALID_RESPONSE") and
                        c["input_tokens"] == c["output_tokens"] == c["estimated_usd"] == 0 for c in entries) and
                    {c["key"] for c in entries if c["status"] == "LOCAL"} == row.get("operation_results", {}).keys(),
                    "unknown, duplicate or billable call")
        calls.extend(dict(c, iteration=row["iteration"]) for c in entries)
        steps = row.get("actions", [])
        require(len({s["id"] for s in steps}) == len(steps) <= state["campaign"]["actions"]["steps"] and
                not row.get("literature") and not row.get("security_event"), "unauthorized action")
        local = list(row.get("preparation", {}).values())
        for step in steps:
            require(not step["requests"] and (step["status"] in ("OK", "EMPTY", "CLIPPED", "INVALID",
                    "ABSTAINED", "SUBMITTED") or step["status"] == "PENDING" and not final and
                    step is steps[-1] and state["active"] == row["iteration"]), "unknown action")
            if step["status"] != "PENDING" and step.get("bill"):
                call = next((c for c in entries if c["id"] == step["bill"]["id"]), None)
                require(call and call["operation"] == actions.OP and call["key"].endswith("/" + step["id"]) and
                        digest(row["operation_results"][call["key"]]) == step["output"], "action receipt mismatch")
            for name in tools:
                if name in step:
                    local.append(step[name])
        require(all(r["status"] in ("OK", "FAILED") and not r["requests"] and not r.get("estimated") and
                    (r["status"] != "OK" or r["sha256"] == digest(r["result"])) and
                    0 <= r["seconds"] <= r["limit"] for r in local), "unresolved tool reservation")
        jobs = row["attempts"]
        for job in jobs + ([row["job"]] if row["job"] else []):
            path = Path(job["directory"]).resolve()
            seeds = t.random_seeds if remote else SEEDS
            require(path.parent == folder.resolve()/row["experiment_id"] and job["seed"] in seeds,
                    "foreign job")
            receipt = runner.read(path/"receipt.json")
            require(not receipt.get("estimated") and receipt["status"] in ("OK", "FAILED", "TIMEOUT")
                    and receipt["seconds"] > 0, "unresolved worker")
            if job is row["job"]:
                require(not final and receipt["status"] == "OK" and
                        receipt["request_sha256"] == fingerprint(path/"request.json") and
                        receipt["output_sha256"] == fingerprint(path/"output.json"), "pending job receipt")
            else:
                require(all(job.get(k) == v for k,v in receipt.items()), "changed worker receipt")
        total = sum(x["seconds"] for x in jobs + local)
        require(len({(j["stage"],j["seed"]) for j in jobs}) == len(jobs) and
                math.isclose(row["gpu_seconds"], total, abs_tol=1e-8) and
                0 <= total <= t.gpu_budget["experiment_seconds"], "duplicate job or invalid charge")
    require(type(state["calls"]) is int and 0 <= state["calls"] <= t.llm_call_budget and
            [c["id"] for c in calls] == list(range(1, state["calls"] + 1)) and
            not state.get("source_meter", {}).get("requests") and
            math.isclose(state["seconds"], sum(r["gpu_seconds"] for r in rows), abs_tol=1e-8) and
            0 <= state["seconds"] <= t.gpu_budget["campaign_seconds"], "arm budget mismatch")
    if final or state.get("status") == "READY":
        ledger = runner.read(folder/"budget_ledger.json")
        spec = state["campaign"]
        wall = ledger["wall_seconds"]
        require(number(wall) and 0 <= wall <= spec["max_wall_seconds"] and
                ("ended_at" not in state or wall == state["ended_at"] - state["started_at"]) and
                ledger == dict(entries=calls, totals=campaign.accounting(rows), device_seconds=state["seconds"],
                               wall_seconds=wall, limits={k:v for k,v in spec.items() if k.startswith("max_")},
                               accounting=spec["accounting"]), "arm ledger drift")
        return wall


def _delivery(folder, t, row, advice):
    steps = row.get("actions", [])
    if t.provider == "deepseek":
        from .live_cycle import visible_advice
        visible = visible_advice(row, advice)
    if not row.get("submission"):
        require(not row["trials"] and not row.get("git_commit"), "unbound submission")
        return False
    require(len(row["research_contexts"]) == 1 and [s["name"] for s in steps].count("submit") == 1 and
            steps[-1]["status"] == "SUBMITTED" and row["submission"] == actions.seal(row), "submission mismatch")
    path = folder/row["experiment_id"]/"research_context_actions.json"
    ctx = row["research_contexts"][0]
    view = runner.read(path)
    actual = view["active_skills"]
    pairs = [[s["skill_id"], s["version"]] for s in actual]
    claims = row["structured_proposal"]["hypothesis"].get("adopted_skills", [])
    exposure = dict(provided=pairs, claimed=claims, candidate=row["git_commit"],
                    decision=row["promotion_status"], metric=row["primary_metric"]) if pairs else None
    require(ctx["file"] == path.name and fingerprint(path) == ctx["sha256"] and
            steps[-1]["input"] == digest(view) and
            ((t.provider == "deepseek" and not row.get("retrievals")) or
             digest(view) == row["retrievals"][-1]["view_sha256"]) and
            steps[-1]["parameters_sha256"] == digest(row["structured_proposal"]) and
            ResearchAgent(None).check_proposal(t,view,row["structured_proposal"])["change"] == row["change"] and
            row["skills_used"] == pairs and row.get("skill_exposure") == exposure and
            all(x in [f"{sid}@{v}" for sid,v in pairs] for x in claims), "context or adoption drift")
    delivered = [{k:v for k,v in s.items() if k != "evidence_id"} for s in actual]
    require(not delivered or delivered == advice, "unallocated advice")
    if t.provider == "deepseek":
        require(visible == actual, "skill receipt differs from submitted view")
        # Autonomous tool order. A treatment without delivered advice cannot qualify.
        return delivered == advice
    skill_steps = [s for s in steps if s["name"] == "skills"]
    require(len(skill_steps) == 1, "missing skill receipt")
    if skill_steps[0]["status"] == "CLIPPED" and not actual:
        return False
    require(skill_steps[0]["skills"]["result"] == actual, "skill delivery drift")
    if t.random_seeds == SEEDS:
        diagnosis = [s for s in steps if s["name"] == "diagnose"]
        require(len(diagnosis) == 1 and diagnosis[0]["status"] == "OK" and
                diagnosis[0]["diagnose"]["result"] == view["action_evidence"]["EV:action:" + diagnosis[0]["id"]]["value"],
                "missing or inconsistent diagnostic delivery")
    return delivered == advice


def _integrity(folder, t, state, rows):
    parent = None
    complete = True
    for i, row in enumerate(rows):
        require(row["iteration"] == i and row["experiment_id"] == f"{t.campaign_id}-{i:04d}" and
                row["campaign_id"] == t.campaign_id and row["random_seeds"] == t.random_seeds and
                row["protocol_hash"] == state["protocol_hash"] and
                row["parent_iteration"] == (parent or {}).get("iteration") and
                row["parent_commit"] == (parent or {}).get("git_commit"), "arm lineage mismatch")
        if row["phase"] != "COMPLETED":
            require(state["active"] == i == len(rows)-1, "unresolved experiment")
            continue
        observations.verify(folder, state, row)
        p7_integrity.sampling_integrity(folder, t, row, parent)
        for key, stage in (("trials", "evaluate"), ("confirmation", "confirm")):
            outputs = [j for j in row["attempts"] if j["stage"] == stage and j["status"] == "OK"]
            require(len(outputs) == len(row[key]), "evaluation count mismatch")
            for trial, job in zip(row[key], outputs):
                data = runner.read(Path(job["directory"])/"output.json")
                require(job["seed"] == trial["seed"] and EvaluationAdapter(t).metrics(data) == trial["metrics"],
                        "evaluation receipt mismatch")
        if i:
            advice = state["study"]["skills"]
            if t.provider == "deepseek" and i > skill_lifecycle.cutoff(rows):
                advice = state["skill_snapshot"]
            if t.provider == "deepseek":
                from .live_cycle import check_views
                check_views(folder, state, row)
            complete &= _delivery(folder, t, row, advice)
        if t.provider == "deepseek":
            from . import live_protocol
            live_protocol.audit_rejection(t, row, parent, rows[:i])
        if row["promotion_status"] in ("BASELINE", "PROMOTED"):
            require(all(row["verification"][g]["status"] == "PASS" for g in ("G0","G1","G2","G3","G4")),
                    "unconfirmed child winner")
            copy = deepcopy(row)
            preliminary, confirmation = verification.preliminary, verification.confirmation
            if t.provider == "deepseek":
                preliminary, confirmation = live_protocol.complete_search, live_protocol.full_confirmation
            preliminary(t, copy, parent)
            decision, _ = PromotionPolicy(t).decide(copy, parent)
            confirmation(t, copy, parent, decision)
            require(decision == row["promotion_status"] and copy["primary_metric"] == row["primary_metric"],
                    "invalid child promotion")
            p7_integrity.integrity(folder, t, row, parent)
            parent = row
    require(state["active"] is not None or state["champion"] == (parent or {}).get("iteration"), "arm winner drift")
    return complete


def _decisions(rows, seeds):
    """Descriptive process evidence only. Never feed these fields into study.passes."""
    from .live_cycle import available
    decisions = []
    for i, row in enumerate(rows[1:], 1):
        choices = available(rows[:i])
        parent = rows[row["parent_iteration"]]
        exposure = row.get("skill_exposure") or {}
        measured = (row["execution_status"] == "SUCCESS" and
                    row["promotion_status"] in ("PROMOTED", "REJECTED") and
                    [t["seed"] for t in row["trials"]] == seeds)
        if row.get("submission"):
            require(row["change"] in choices, "unavailable validation contrast")
        stats = skill_evidence.paired_search(row, parent, seeds) if measured else None
        decisions.append(dict(iteration=i, parent_iteration=row["parent_iteration"],
                              choices=len(choices),
                              **(dict(change=row.get("change")) if row.get("research_space") else
                                 dict(exponent=(row.get("change") or {}).get("value"))),
                              queried=any(s.get("name") == "skills" for s in row.get("actions", [])),
                              delivered_at_submit=bool(exposure.get("provided")),
                              declared=bool(exposure.get("claimed")), submitted=bool(row.get("submission")),
                              search=stats, decision=row["promotion_status"]))
    return decisions


def _inspect(root, run, plan, *, final):
    """Reconcile an independent Harness DB with the frozen assignment."""
    t, assignment, cfg, replies = run
    folder = root/t.campaign_id
    require(folder.resolve() == folder.absolute() and (root/"knowledge.sqlite3").is_file() and
            list(root.glob("*/harness.sqlite3")) == [folder/"harness.sqlite3"], "missing or multiple campaigns")
    store = Store(folder)
    with closing(store.db) as db:
        db.execute("PRAGMA query_only=ON")
        actual, state = store.load()
        rows = store.history()
        memory = Memory(root, db)
        ids = {r["experiment_id"] for r in rows if r["phase"] == "COMPLETED"}
        require(not memory.skills.list() and not db.execute("SELECT 1 FROM mem.studies").fetchone() and
                {r[0] for r in db.execute("SELECT id FROM mem.episodes")} == ids, "unisolated child memory")
        for eid in ids:
            fact = memory.episode(eid)["OBSERVED_FACT"]
            require(fact["campaign_id"] == t.campaign_id and fact["scope"] == plan["scope"] and
                    fact["memory_group"] == plan["batch"] and fact["phase"] == "COMPLETED", "foreign child episode")
        if t.provider == "deepseek":
            from .live_cycle import check_archive
            check_archive(db, t, state, rows, plan)
    require(t == actual and state["study"] == assignment and state["skill_snapshot"] == assignment["skills"] and
            state.get("replies") == replies and state["inputs"] == t.inputs() and not state["used_studies"] and
            state["protocol_hash"] == digest([state["inputs"], asdict(t), state["environment"]]) and
            scope_of(t, state) == plan["scope"] and 0 <= state["iterations"] <= t.max_iterations and
            len(rows) == (state["iterations"] + 1 if state["status"] != "CREATED" else 0), "child state drift")
    _configuration(folder, t, state, assignment, cfg, replies)
    wall = _meter(folder, t, state, rows, final)
    complete = _integrity(folder, t, state, rows)
    if not final:
        return state
    require(state["status"] in ("COMPLETED", "FAILED") and state["active"] is None and rows, "unfinished arm")
    measured = (complete and state["status"] == "COMPLETED" and len(rows) == t.max_iterations + 1 and
                rows[0]["promotion_status"] == "BASELINE" and all(r.get("failure_type") in
                (None, "PERFORMANCE_FAILURE", "DUPLICATE_EXPERIMENT") for r in rows[1:]) and any(r["trials"] for r in rows[1:]))
    if t.provider == "deepseek":
        measured = measured and all(r["trials"] and r.get("structured_reflection") and
                                    r["execution_status"] == "SUCCESS" for r in rows[1:])
    metrics = study.metrics(rows, t) if measured else dict(experiments=[r["experiment_id"] for r in rows[1:]],
              skills_per_iteration=[r.get("skills_used", []) for r in rows[1:]])
    if t.provider == "deepseek":
        metrics["decisions"] = _decisions(rows, t.random_seeds)
        metrics["tokens"] = sum(c["input_tokens"] + c["output_tokens"] for r in rows for c in r.get("llm_calls", []))
    return dict(metrics, complete=measured, exposure=[r.get("skill_exposure") for r in rows[1:]],
                baseline=rows[0]["primary_metric"], campaign=t.campaign_id, wall=wall,
                baseline_sha256=digest(p7_integrity.baseline(folder,rows[0])) if measured else None,
                agent_fingerprint=digest(state["environment"]), total_charged_seconds=state["seconds"],
                total_calls=state["calls"], state_sha256=digest(state), history_sha256=digest(rows),
                ledger_sha256=fingerprint(folder/"budget_ledger.json"))


def _configuration(folder, t, state, assignment, cfg, replies):
    from .embedding import BGE
    from .memory.retrieval import policy
    expected = cfg.resolve(t, state, assignment["skills"])
    expected.pop("literature")
    expected["retrieval"] = policy(cfg.retrieval)
    expected["memory_policy"]["encoder_sha256"] = BGE.fingerprint
    actions.configure(expected, state, t)
    if t.provider == "offline_reply":
        expected["replies_sha256"] = digest(replies)
    expected.update(mutation_mode=t.mutation_mode, comparison_hash=digest(assignment),
                    prompt_version="p7-v15/" + t.mutation_mode)
    require(digest(expected) == state["campaign_hash"] == digest(state["campaign"]), "campaign config drift")
    _file(folder/"campaign_spec.json", expected)
    _file(folder/"task.resolved.json", asdict(t))
    _file(folder/"environment.json", state["environment"])


def _arm(root, run, plan, *, start):
    """Resume only a trusted prefix. All iteration and gate execution stays in Harness."""
    task, assignment, config, replies = run
    if start:
        require(not root.exists(), "arm directory already exists")
        harness = Harness.initialize(root, task, study=assignment, config=config, replies=replies)
        state = harness.run("baseline")
    else:
        state = _inspect(root, run, plan, final=False)
        harness = Harness(root/task.campaign_id)
        if state["active"] is not None:
            require(state["status"] in ("RUNNING", "BASELINE"), "paused arm")
            state = harness.run("resume")
        elif state["status"] == "CREATED":
            state = harness.run("baseline")
    if root.name == "B" and state["status"] == "READY" and not state["iterations"]:
        state = harness.run("run")
        if state["iterations"] == 1 and state["active"] is None:
            checkpoint("b_running")
    if state["status"] == "READY":
        remaining = task.max_iterations - state["iterations"]
        require(remaining > 0, "already exhausted")
        state = harness.run("run", remaining)
    require(state["status"] in ("COMPLETED", "FAILED"), "unresolved arm")
    return _inspect(root, run, plan, final=True)


def _decision(plan, arms):
    a, b = arms["A"], arms["B"]
    ids = a["experiments"] + b["experiments"]
    require(len(set(ids)) == len(ids) and set(ids).isdisjoint(plan["evidence"]), "overlapping experiments")
    usage = dict(iterations=len(ids), calls=a["total_calls"]+b["total_calls"],
                 seconds=a["total_charged_seconds"]+b["total_charged_seconds"],
                 wall=a["wall"]+b["wall"], tokens=0, usd=0, requests=0)
    if plan.get("provider") == "deepseek":
        del usage["usd"]
        usage.update(tokens=a["tokens"] + b["tokens"], requests=usage["calls"])
    remaining = {k: plan["total_budgets"][k] - v for k,v in usage.items()}
    require(all(number(x) and x >= 0 for x in remaining.values()), "paired budget exceeded")
    report = dict(plan, phase="DECIDED", arms=arms, usage=usage, remaining=remaining)
    if not (a["complete"] and b["complete"] and len(ids) == plan["total_budgets"]["iterations"] and
            all(a[k] == b[k] for k in ("agent_fingerprint", "baseline", "baseline_sha256"))):
        return dict(report, decision="INCONCLUSIVE", reason="insufficient comparable paired evidence")
    if study.passes(a,b):
        return dict(report, decision="VALIDATED", reason="higher success and gain without guardrail regression")
    return dict(report, decision="REJECTED", reason="no joint improvement or a guardrail regressed")


def _cycle(base, memory, frozen, plan, runs, *, readonly):
    result = base/"study_result.json"
    report = _record(memory.db, plan)
    if not runs:
        require(report is None and not (base/"studies").exists() and
                not (base/"study_reservation.json").exists(), "orphan study")
        _file(result, dict(outcome=plan, wall=0), create=not readonly)
        if not readonly and plan.get("cycle"):
            checkpoint("no_candidate")
        return plan
    if report is None:
        require(not readonly and not result.exists() and not (base/"study_reservation.json").exists() and
                not (base/"studies").exists(), "missing reservation or orphan receipt")
        report = _transition(memory, frozen, None, plan)
    phase = report["phase"]
    require(not readonly or phase == "PUBLISHED", "unpublished study")
    _lifecycle(memory, frozen, report)
    new_marker = not (base/"study_reservation.json").exists()
    folder = _files(base, plan, create=phase == "RESERVED")
    require(phase in ("ACTIVATED", "PUBLISHED") or
            not result.exists() and not (folder/"report.json").exists(), "premature result")
    expected = set() if phase == "RESERVED" else {"A"} if phase in ("A_RUNNING", "A_DONE") else {"A","B"}
    require({p.name for p in folder.iterdir() if p.is_dir()} == expected,
            "unknown or missing arm; do not restart")
    if phase == "RESERVED" and new_marker:
        checkpoint("reserved")
    arms = {}
    for name, prior in (("A", "RESERVED"), ("B", "A_DONE")):
        start = report["phase"] == prior
        if start:
            report = _transition(memory, frozen, report, dict(report, phase=name + "_RUNNING"))
        if report["phase"] == name + "_RUNNING":
            arms[name] = _arm(folder/name, runs[name], plan, start=start)
            if name == "A":
                report = _transition(memory, frozen, report, dict(report, phase="A_DONE", arms=dict(arms)))
                checkpoint("a_done")
        else:
            arms[name] = _inspect(folder/name, runs[name], plan, final=True)
            require(digest(arms[name]) == digest(report["arms"][name]), "changed arm result")
    if plan.get("provider") == "deepseek":
        from .live_budget import summary
        batch = summary(base.parent.parent)
        require(not batch["blocked"] and set(batch["roles"]) == {"main", "A", "B"},
                "incomplete or unsettled validation budget")
    decision = _decision(plan, arms)
    if report["phase"] == "B_RUNNING":
        report = _transition(memory, frozen, report, decision)
        checkpoint("decided")
        if plan.get("cycle"):
            checkpoint(decision["decision"].lower())
    require(digest(report) == digest(dict(decision, phase=report["phase"])), "forged study outcome")
    if report["phase"] == "DECIDED":
        report = _transition(memory, frozen, report, dict(report, phase="ACTIVATED"))
        checkpoint("activated")
    published = dict(decision, phase="PUBLISHED")
    publishing = report["phase"] == "ACTIVATED"
    _file(folder/"report.json", published, create=publishing)
    _file(result, dict(outcome=published, wall=published["usage"]["wall"]), create=publishing)
    if publishing:
        _transition(memory, frozen, report, published)
        if plan.get("cycle"):
            checkpoint("published")
    return published


def boundary(base, folder, t, arm, spec, state):
    """Finish the reservation or raise; a marker alone never permits round four."""
    with _reconcile(), _parent(base, folder, t, arm, spec, state, readonly=False) as parent:
        memory, frozen, plan, runs, _ = parent
        return _cycle(base, memory, frozen, plan, runs, readonly=False)


def verify(base, folder, t, arm, spec, state):
    """Recompute from the committed campaigns, without resuming, activating or exporting."""
    with _reconcile(), _parent(base, folder, t, arm, spec, state, readonly=True) as parent:
        memory, frozen, plan, runs, rows = parent
        report = _cycle(base, memory, frozen, plan, runs, readonly=True)
        if len(rows) > 4:
            active = report["decision"] == "VALIDATED"
            advice = [memory.skills.advice(memory.skills.get(frozen["skill_id"], 1))] if active else []
            require(state["skill_snapshot"] == advice and
                    state["used_studies"] == ([report["study_id"]] if active else []), "incorrect later snapshot")
            if rows[4].get("submission"):
                require(_delivery(folder, t, rows[4], advice), "missing later delivery")
        return report
