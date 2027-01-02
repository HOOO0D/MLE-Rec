"""Synthetic archives only. No HTTP clients, training, subprocesses or paid calls."""
from contextlib import closing
from dataclasses import asdict, replace
import json
from pathlib import Path

import pytest

from acceptance.p17_sampler import fixture
from mle_rec import actions, campaign, deepseek, egress, learned, live_budget, live_cycle as cycle, p7_integrity
from mle_rec import paired_cycle as paired, research_trace, sampling
from mle_rec.experiment import authorization
from mle_rec.memory import Memory, scope_of
from mle_rec.retrieval import Document
from mle_rec.schemas import dump, write
from mle_rec.skills import digest
from mle_rec.storage import Store
from mle_rec.workspace import Workspace


def _setup(tmp, unit="LIVE-C"):
    rt = dict(version="p201-a", unit=unit, live=False, provider=deepseek.profile(),
              budget=live_budget.design(unit))
    limit = rt["budget"]["roles"]["main"]
    t = replace(fixture(tmp), provider="deepseek", campaign_id=unit+"_17", max_iterations=limit["rounds"],
                mutation_mode=sampling.VERSION, collect_diagnostics=True, distill_interval=3, max_repairs=0,
                llm_call_budget=limit["calls"], context_bytes=65536,
                gpu_budget=dict(experiment_seconds=600, campaign_seconds=limit["cpu_seconds"]))
    spec = dict(version="p7-v15", runtime=rt, live=False, provider=rt["provider"], cycle_design=cycle.DESIGN,
                study_boundary=3, study_rounds=3, study_training_seeds=list(paired.SEEDS))
    learn = unit == "LIVE-C"
    arm = dict(protocol="p7-v15", runtime=rt, role="main", memory=True, static=learn, evolve=learn,
               search_seed=17, training_method=sampling.VERSION)
    cfg = campaign.CampaignSpec("paired sampler", limit["wall_seconds"], stage="BENCHMARK", api_retries=0,
             invalid_retries=0, skill_mode=learned.MODE if learn else "STATIC",
             actions=dict(version=actions.VERSION, steps=6, tools=4, diagnostics="p7-observe-v1", skills=learn),
             retrieval=dict(version="memory-v1", mode="legacy"))
    state = dict(study=dict(skills=[], comparison=arm, batch=digest(spec)), inputs=t.inputs(),
                 original=Workspace(tmp,t).manifest(Path(t.source_dir)), protocol_hash="fixture",
                 campaign=asdict(cfg), skill_snapshot=[], used_studies=[])
    return t, state, cfg, spec


def _call(row, op, phase, value):
    key = campaign.call_key(dict(row, phase=phase), op)
    row["provider_calls"] += 1
    row.setdefault("llm_calls", []).append(dict(**deepseek.profile(), key=key, id=row["provider_calls"],
        status="OK", operation=op, http_status=200, live=False, finish_reason="stop", reply_sha256=research_trace._reply_digest(op, value),
        reported_model="deepseek-flash", sent=True, settlement="ESTIMATED", result_sha256=digest(value)))
    row.setdefault("operation_results", {})[key] = value


def _archive(tmp, store, t, state, *, induce=True):
    mem = store.memory = Memory(tmp, store.db)
    store.initialize(asdict(t), state)
    for i in range(4):
        eid = f"{t.campaign_id}-{i:04d}"
        row = dict(iteration=i, campaign_id=t.campaign_id, experiment_id=eid, phase="COMPLETED", repairs=0,
                   git_commit=str(i)*40, parent_commit="0"*40 if i else None, parent_iteration=0 if i else None,
                   parent_experiment_id=t.campaign_id+"-0000" if i else None, random_seeds=t.random_seeds,
                   protocol_hash=state["protocol_hash"], metric_name=t.primary_metric, provider_calls=0,
                   promotion_status="REJECTED" if i else "BASELINE", execution_status="SUCCESS", manifest={},
                   method=sampling.DEFAULT,
                   trials=[dict(seed=s, metrics={t.primary_metric: .6-i/10}) for s in t.random_seeds],
                   parameters=40, plan="paired change",
                   hypothesis="sampling shift", modification_summary="tilt", reflection="check exposure")
        if i:
            change = dict(file=sampling.FILE, variable=sampling.VARIABLE, value=(0.,1.,-1.,.5)[i])
            h = dict(suspected_mechanism="less tail exposure", predicted_outcomes=["tail recall declines"],
                     evidence_ids=["EV:champion"])
            proposal = dict(status="PROPOSED", hypothesis=h, change=change)
            action = dict(name="submit", parameters=proposal, purpose="sample", evidence_ids=h["evidence_ids"])
            step = dict(id=str(i), status="SUBMITTED", bill=dict(id=1), name="submit", input="view", purpose="sample",
                        cited=h["evidence_ids"], visible=h["evidence_ids"], parameters_sha256=digest(proposal), output=digest(action))
            row.update(change=change, actions=[step], structured_proposal=proposal,
                       structured_reflection=dict(INCONCLUSIVE="causality unknown"))
            _call(row, actions.OP, "PROPOSAL", action)
            if state["study"]["comparison"]["runtime"]["unit"] == "LIVE-C":
                row["injection"] = dict(legal_changes=cycle.available(store.history()))
                menu = egress.change_index(row["injection"]["legal_changes"])
                index = egress.action_index(step["visible"])
                row["llm_calls"][-1].update(action_format=egress.ACTION_FORMAT,
                    action_index_sha256=digest(index), change_index_sha256=digest(menu),
                    reply_sha256=digest(deepseek.indexed_reply(action, index, menu)))
            if i == 3 and state["study"]["comparison"]["runtime"]["unit"] == "LIVE-C":
                row["structured_reflection"]["skill_decision"] = dict(
                    choice="REQUEST_INDUCTION" if induce else "DECLINE_INDUCTION",
                    reason="Review the two matched experiments.")
                if induce:
                    row["structured_reflection"]["request_skill"] = True
            _call(row, "reflect_enhanced", "REFLECTION", row["structured_reflection"])
        if i == 3 and induce:
            ctx = learned.evidence(mem, t, state, i)
            item = dict.fromkeys(learned.TEXT, "Inspect frequency before a new tilt")
            item.update(action="new", parents=[], tags=["sampling"], counter_evidence=[], external_ids=[],
                        observations=sorted([x["fact"] for x in ctx["experiments"].values()], key=lambda x: x["iteration"]),
                        steps=["Inspect exposure before changing " + sampling.VARIABLE, "Compare against the parent."],
                        verification="Check paired Search NDCG@10")
            row.update(learned_context_sha256=digest(ctx), learned_output=learned.validate(ctx, dict(method=item)))
            _call(row, learned.OP, "MEMORY_UPDATE", row["learned_output"])
        store.save(state, row, "archive")
    return store.history()


@pytest.fixture
def induction(tmp_path):
    t, state, cfg, spec = _setup(tmp_path)
    store = Store(tmp_path, create=True)
    with closing(store.db):
        rows = _archive(tmp_path, store, t, state)
        frozen = paired._candidate(store.memory, t, state, rows)
        plan, runs = cycle._plan(t, state["study"], cfg, spec, frozen, rows)
        yield store, t, state, cfg, spec, rows, frozen, plan, runs


def test_holdout_scope_and_grant(induction, tmp_path, monkeypatch):
    store, t, state, cfg, spec, rows, frozen, plan, runs = induction
    assert plan["synthetic"] and plan["allocation"]["A"] == [] and len(plan["allocation"]["B"]) == 1
    assert runs["A"][2] == runs["B"][2] and plan["seeds"] == [1042,1043]
    for role, (child, assignment, policy, replies) in runs.items():
        assert child.random_seeds == paired.SEEDS and set(child.random_seeds).isdisjoint(t.random_seeds)
        assert child.max_iterations == 3 and child.llm_call_budget == 18 and replies is None
        assert policy.actions == cfg.actions and policy.skill_mode == "STATIC" and policy.retrieval == cfg.retrieval
        assert assignment["comparison"]["role"] == role and not assignment["comparison"]["evolve"]
        assert scope_of(child, dict(state, study=assignment)) == frozen["scope"]
        assert scope_of(child, dict(state, study=dict(assignment, batch="other"))) != frozen["scope"]
        folder = tmp_path/role/child.campaign_id
        folder.mkdir(parents=True)
        kwargs = dict(benchmark=(folder, assignment, policy, replies))
        monkeypatch.setattr(authorization, "authorize", lambda *_: None)
        with pytest.raises(ValueError, match="anchor"):
            p7_integrity.sampling_task(child, **kwargs)
        monkeypatch.setattr(authorization, "authorize", lambda *_: cycle.VERSION)
        p7_integrity.sampling_task(child, **kwargs)
        child_store = Store(folder, create=True)
        fresh = dict(study=assignment, inputs=child.inputs(), original=state["original"], environment={},
                     protocol_hash=digest([child.inputs(), asdict(child), {}]), calls=0, seconds=0.,
                     status="CREATED", iterations=0, active=None, champion=None)
        with closing(child_store.db):
            campaign.initialize(folder, child_store, child, fresh, policy)
            child_store.initialize(asdict(child), fresh)
        write(folder/"task.resolved.json", dump(asdict(child)))
        write(folder/"environment.json", "{}")
        assert paired._inspect(folder.parent, runs[role], plan, final=False)["status"] == "CREATED"
    with pytest.raises(ValueError):
        cycle._plan(t, state["study"], cfg, spec, dict(frozen, synthetic=False), rows)
    with pytest.raises(ValueError):
        cycle._contract(t, state["study"], cfg, dict(spec, skill_cycle=paired.VERSION))
    with pytest.raises(ValueError):
        cycle._contract(replace(t, random_seeds=paired.SEEDS), state["study"], cfg, spec)
    with pytest.raises(ValueError):
        learned._induction(t, state, dict(rows[3], iteration=6))
    assert store.memory.skills.list()[0]["validation_status"] == "CANDIDATE"


@pytest.mark.parametrize("unit", ["LIVE-B", "LIVE-C"])
def test_archive_and_no_candidate(tmp_path, unit):
    t, state, cfg, spec = _setup(tmp_path, unit)
    store = Store(tmp_path, create=True)
    with closing(store.db) as db:
        rows = _archive(tmp_path, store, t, state, induce=False)
        traces, _ = research_trace.verify(db, t, state, rows)
        assert traces[0]["version"] == research_trace.VERSION and traces[0]["synthetic"]
        assert traces[0]["expected_observation"] == ["tail recall declines"]
        assert traces[0]["interpretation"]["search_ndcg"] == "INCONCLUSIVE"
        assert traces[1]["previous_sha256"] == digest(traces[0])
        if unit == "LIVE-C":
            assert paired._candidate(store.memory, t, state, rows) is None
            plan, runs = cycle._plan(t, state["study"], cfg, spec, None, rows)
            for readonly in (False, True):
                outcome = paired._cycle(tmp_path, store.memory, None, plan, runs, readonly=readonly)
                assert outcome["decision"] == "NO_CANDIDATE" and not (tmp_path/"studies").exists()
            assert db.execute("SELECT count(*) FROM mem.studies").fetchone() == (0,)
        rows[1]["llm_calls"][0]["status"] = "PENDING"
        with pytest.raises(ValueError):
            research_trace.check_calls(state, rows[1])
        db.execute("UPDATE mem.episodes SET interpretation='{}' WHERE iteration=2")
        with pytest.raises(ValueError, match="archive drift"):
            research_trace.verify(db, t, state, store.history())


@pytest.mark.parametrize("decision,status", [("INCONCLUSIVE", "CANDIDATE"), ("REJECTED", "DEPRECATED"),
                                              ("VALIDATED", "ACTIVE")])
def test_transaction_recovery(induction, tmp_path, monkeypatch, decision, status):
    store, _, state, _, _, rows, frozen, plan, runs = induction
    starts = []

    def inspect(root, run, plan, *, final):
        role = root.name
        gain = int(role == "B" and decision == "VALIDATED")
        return dict(experiments=[role+str(i) for i in range(3)], total_calls=6, total_charged_seconds=12,
                    wall=14, tokens=60, agent_fingerprint="unit", baseline=.1, baseline_sha256="same",
                    complete=decision != "INCONCLUSIVE" or role == "A", net_validation_gain=gain,
                    experiment_success_rate=gain, duplicate_experiment_rate=0, hypothesis_quality=1,
                    execution_success_rate=1, improvement_per_gpu_hour=gain)

    def arm(root, run, plan, *, start):
        assert start
        root.mkdir()
        starts.append(root.name)
        return inspect(root, run, plan, final=True)

    def interrupt(stage):
        if stage == decision.lower():
            raise InterruptedError

    monkeypatch.setattr(paired, "_inspect", inspect)
    monkeypatch.setattr(paired, "_arm", arm)
    monkeypatch.setattr(paired, "checkpoint", interrupt)
    monkeypatch.setattr(live_budget, "summary", lambda _: dict(blocked=False, roles={"main", "A", "B"}))
    args = tmp_path, store.memory, frozen, plan, runs
    with pytest.raises(InterruptedError):
        paired._cycle(*args, readonly=False)
    assert paired._record(store.db, plan)["phase"] == "DECIDED"
    result = paired._cycle(*args, readonly=False)
    assert result == paired._cycle(*args, readonly=True) and starts == ["A", "B"]
    assert result["decision"] == decision and result["usage"]["tokens"] == 120 and "usd" not in result["usage"]
    current = store.memory.skills.list()[0]
    assert current["validation_status"] == status and current["synthetic"]
    assert cycle.verify_followup(state, rows, result) == []
    step = dict(name="abstain", status="ABSTAINED", visible=[])
    follow = dict(iteration=4, actions=[step], trials=[])
    if status == "ACTIVE":
        state.update(skill_snapshot=[store.memory.skills.advice(current)], used_studies=[plan["study_id"]])
        key = Document("skills", f"skill:{current['skill_id']}:1", {}, "").evidence_id
        result_items = [dict(state["skill_snapshot"][0], evidence_id=key)]
        step["visible"] = [key]
        follow["actions"].insert(0, dict(name="skills", status="OK", delivered=[key], visible=[],
                skills=dict(result=result_items, sha256=digest(result_items), status="OK")))
    follow["research_trace"] = dict(skills=research_trace._skills(follow, runtime=True))
    assert cycle.available(rows) == []
    with pytest.raises(ValueError, match="unavailable"):
        cycle.verify_followup(state, rows+[follow], result)
    # A promoted parent has a new menu. Check treatment visibility on a subsequent abstention.
    rows = rows[:3] + [dict(rows[3], promotion_status="PROMOTED",
                           method=dict(sampling.DEFAULT, exponent=.5))]
    checkpoint, = cycle.verify_followup(state, rows+[follow], result)
    assert bool(checkpoint["visible"]) == (status == "ACTIVE") and not checkpoint["submitted"]
    with pytest.raises(ValueError):
        cycle.verify_followup(dict(state, used_studies=["foreign"]), rows+[follow], result)


def test_induction_and_treatment_wire_receipts(induction):
    store, task, state, _, _, rows, _, _, runs = induction
    main = state["study"]["comparison"]
    submitted = dict(method=dict(rows[3]["learned_output"]["method"], observations=[1, 2]))
    context = learned.evidence(store.memory, task, state, 3)
    sent = []

    def callback(body):
        view = json.loads(body["messages"][1]["content"])
        sent.append(view)
        answer = submitted if view["operation"] == learned.OP else dict(name="abstain", parameters={},
                 refs=[1], purpose="No remaining contrast for this experiment.")
        return dict(model="deepseek-flash", choices=[dict(finish_reason="stop", message=dict(content=dump(answer)))],
                    usage=dict(prompt_tokens=50, completion_tokens=75, total_tokens=125))

    def check(arm, op, ctx):
        provider = deepseek.DeepSeek(arm)
        receipt = provider.reserve(op)
        provider.complete(op, ctx)
        assert cycle._wire(arm, receipt, ctx) == sent[-1]
        with pytest.raises(ValueError, match="request receipt"):
            cycle._wire(arm, dict(receipt, body_sha256="different"), ctx)

    with deepseek.simulated(callback):
        check(main, learned.OP, context)
        t, assignment, _, _ = runs["B"]
        view = dict(task_specification=asdict(t), remaining_budget=dict(iterations=2),
                    champion_summary=dict(experiment_id=t.campaign_id+"-0000", primary_metric=.2,
                                          secondary_metrics={"Recall@10":.3,"Hit@10":.4}),
                    training_contract=dict(parent=sampling.DEFAULT, fixed={"bpr_mf.py":dict(DIM=16, INIT_STD=.1)}),
                    observation_protocol="p7-observe-v1", step=2, action_evidence={}, legal_changes=[],
                    tools=dict(abstain="{}"), active_skills=assignment["skills"])
        check(assignment["comparison"], actions.OP, view)
        assert sent[-1]["active_skills"][0]["procedure"] == assignment["skills"][0]["procedure"]
        assert not any(key in dump(sent[-1]) for key in ("observations", "supporting_experiments", "LIVE-C_17"))


def test_main_search_pairing_and_trace():
    seeds = [42, 43, 44]

    def row(values):
        return dict(random_seeds=seeds, trials=[dict(seed=s, metrics={"NDCG@10": v})
                                               for s, v in zip(seeds, values)],
                    sampling_witnesses={str(s): dict(mean_train_frequency=100*v)
                                        for s, v in zip(seeds, values)})

    parent, current = row([.5, .5, .5]), row([.49, .52, .52])
    current["confirmation"] = ["NOT_SEARCH"]
    stats = learned.paired_search(current, parent, seeds)
    assert stats["delta"] == pytest.approx(.01) and stats["wins"] == 2 and stats["seeds"] == seeds
    obs, rank, freq = research_trace._observations(current, parent, True, True)
    assert obs["search_ndcg_delta"] == stats["delta"] and obs["wins"] == 2
    assert obs["mean_train_frequency_delta"] == pytest.approx(1) and rank == freq == "SUPPORTS"
    partial = row([.49])
    obs, rank, freq = research_trace._observations(partial, parent, True, True)
    assert not obs["complete"] and obs["search_ndcg_delta"] is None and rank == freq == "INCONCLUSIVE"
    for bad in (partial, dict(current, trials=current["trials"][::-1]), row([.5, float("nan"), .5])):
        with pytest.raises(ValueError):
            learned.paired_search(bad, parent, seeds)


def test_indexed_induction_binding(induction):
    from mle_rec import egress
    store, task, state, _, _, rows, _, _, _ = induction
    ctx = learned.evidence(store.memory, task, state, 3)
    view = egress.outbound(learned.OP, ctx, "LIVE-C", "main", False)
    prompt = deepseek.instruction(learned.OP, view)
    assert "first-seed" not in prompt and "paired change" in prompt
    canonical = rows[3]["learned_output"]
    raw = dict(method=dict(canonical["method"], observations=[1, 2]))
    resolved = deepseek._resolve_induction(view, raw)
    assert learned.validate(ctx, resolved) == canonical
    assert research_trace._reply_digest(learned.OP, resolved) == digest(raw)
    assert all(f["seeds"] == [42, 43, 44] and f["wins"] == 0 for f in resolved["method"]["observations"])
    assert deepseek._resolve_induction(view, dict(method=None)) == dict(method=None)
    for refs in ([2, 1], [1, 1], [True, 2], [1, 3], [1], canonical["method"]["observations"]):
        with pytest.raises(ValueError):
            deepseek._resolve_induction(view, dict(method=dict(raw["method"], observations=refs)))
    first = next(iter(view["experiments"].values()))["fact"]
    first["direction"] = "better"
    assert not learned.compatible(view)
    with pytest.raises(ValueError):
        deepseek._resolve_induction(view, raw)
    first = next(iter(ctx["experiments"].values()))["fact"]
    first["seeds"] = [1042, 1043]
    with pytest.raises(ValueError):
        egress.outbound(learned.OP, ctx, "LIVE-C", "main", False)


def test_followup_opportunity_and_validation_report(induction):
    from mle_rec import v15_report
    rows = induction[5]
    assert [len(cycle.available(rows[:n])) for n in range(1, 5)] == [3, 2, 1, 0]
    validated = dict(decision="VALIDATED")
    assert cycle.opportunities(rows, [], validated)["status"] == "NO_OPPORTUNITY"
    assert cycle.opportunities(rows, [], dict(decision="REJECTED"))["status"] == "NOT_VALIDATED"
    assert cycle.opportunities(rows[:3], [], validated)["status"] == "NOT_OBSERVED"
    cp = dict(choices=1, visible=["s"], claimed=[], measured=True)
    observed = cycle.opportunities(rows, [cp], validated)
    assert observed["delivered"] == 1 and observed["declared"] == observed["multiple_choices"] == 0
    decisions = paired._decisions(rows, [42, 43, 44])
    assert [d["choices"] for d in decisions] == [3, 2, 1]
    assert all(d["search"]["wins"] == 0 and not d["declared"] for d in decisions)
    assert v15_report.induction_status(rows) == "CANDIDATE"
    assert v15_report.validation_comparison(dict(decision="INCONCLUSIVE"))["difference_B_minus_A"] is None
    a = dict(net_validation_gain=.01, experiment_success_rate=1/3, duplicate_experiment_rate=0,
             hypothesis_quality=1, execution_success_rate=1, improvement_per_gpu_hour=1, decisions=decisions)
    b = dict(a, net_validation_gain=.02, experiment_success_rate=2/3)
    report = v15_report.validation_comparison(dict(validated, arms=dict(A=a, B=b)))
    assert report["difference_B_minus_A"]["net_validation_gain"] == pytest.approx(.01)
    assert report["arms"]["B"]["decisions"] == decisions
