"""P20.1-A transport and outbound boundary. In-memory synthetic inputs only."""
from copy import deepcopy
import json

import pytest

from mle_rec import actions, context, deepseek, egress, learned, paper_evidence, sampling, scoring, sources
from mle_rec.agent import OpenAICompatible, ProviderUnavailable, ResearchAgent
from mle_rec.diagnostics import P7_VERSION
from mle_rec.schemas import TaskSpec, dump
from mle_rec.skills import digest
from mle_rec.verification import reports

SENTINEL = "not_for_remote"
SEARCH = {"NDCG@10": .23, "Recall@10": .5, "Hit@10": .25}
NO_OP = dict(status="NO_OP", reason="Insufficient paired measurements.")
DIAG = "EV:action:" + "b" * 24


def provider(unit="LIVE-A", role="main", live=False):
    return deepseek.DeepSeek(dict(protocol="p7-v15", role=role, runtime=dict(version="p201-a", unit=unit,
        live=live, provider=deepseek.profile())))


def response(reply):
    message = dict(role="assistant", content=reply if isinstance(reply, str) else json.dumps(reply),
                   reasoning_content=SENTINEL)
    return dict(id="req_12345", model="deepseek-flash", system_fingerprint="fp_123",
                usage=dict(prompt_tokens=8, completion_tokens=12, total_tokens=20,
                           prompt_cache_hit_tokens=2, prompt_cache_miss_tokens=6),
                choices=[dict(message=message, finish_reason="stop")])


def sample(tmp_path, unit="LIVE-A", role="main", reflection=False):
    active = unit != "LIVE-A"
    owner = unit + "_17" if role == "main" else "v" + "a" * 16 + role
    seeds = [42, 43, 44] if role == "main" else [1042, 1043]
    task = TaskSpec(campaign_id=owner, task_type="next_rating_basket", task_name=SENTINEL,
        backbone_name="BPR-MF", dataset_name="synthetic", dataset_path=SENTINEL, source_dir=SENTINEL,
        train_entrypoint="train", evaluation_entrypoint="evaluate", primary_metric="NDCG@10",
        context_bytes=65536, distill_interval=3, validation_path="search", confirmation_path="confirm",
        protocol=dict(split="validation"),
        metric_direction="maximize", secondary_metrics=["Recall@10", "Hit@10"], random_seeds=seeds,
        gpu_budget=dict(experiment_seconds=20, campaign_seconds=120), max_iterations=6, experiment_timeout=10,
        llm_call_budget=37, max_repairs=0,
        allowed_modifications={scoring.MODEL: ["DIM", "INIT_STD"]}, protected_files=["amazon.py"],
        min_delta=.001, min_seed_wins=2, adapter="torch", context_mode="ENHANCED_CONTEXT", provider="deepseek",
        mutation_mode=sampling.VERSION if active else scoring.VERSION,
        training_config=dict(model="bpr-mf", device="cpu", batch_size=8, n_users=10, n_items=20))
    fixed = {scoring.MODEL: dict(DIM=16, INIT_STD=.03)}
    structure = {scoring.MODEL: dict(source=SENTINEL, editable=fixed[scoring.MODEL])}
    parent = dict(experiment_id=owner + "-0000", primary_metric=.23, secondary_metrics=dict(SEARCH, test=SENTINEL),
                  numeric_settings=fixed, verification=reports(owner + "-0000"), random_seeds=seeds,
                  score_spec=scoring.DOT, method=sampling.DEFAULT, method_sha256=sampling.method_hash(sampling.DEFAULT),
                  sampling_contrast=True)
    current = None
    if reflection:
        current = dict(parent, experiment_id=owner + "-0003", promotion_status="REJECTED", hypothesis="Ranking shift",
                       trials=[dict(seed=seeds[0], metrics=dict(SEARCH, confirm=SENTINEL))],
                       change=sampling.options(sampling.DEFAULT)[0] if active else None)
    ctx = context.ResearchContext(task, tmp_path).build(parent, actions.empty(), structure,
                dict(iterations=3, calls=10, seconds=99, private=SENTINEL), current=current)
    ctx.update(research_objective=SENTINEL, raw_dataset=SENTINEL, other_groups=[SENTINEL])
    if reflection:
        ctx["evidence_index"] = {"1": ctx["verification"][0]["evidence_id"], "2": "EV:champion", "3": SENTINEL}
        ctx["outcome"]["scores_by_seed"][SENTINEL] = SEARCH
    elif active:
        ctx.update(step=1, observation_protocol=P7_VERSION, action_evidence={},
                   tools=dict(submit="proposal", abstain="{}", diagnose=SENTINEL, memory="query", inspect=SENTINEL))
        if unit == "LIVE-B":
            ctx.update(method_evidence=paper_evidence.VERSION)
        else:
            ctx["tools"]["skills"] = "query"
    return task, ctx


def proposal(change):
    result = deepcopy(context.PROPOSAL)
    result["hypothesis"].update(evidence_ids=["EV:champion"], target_component=change["variable"])
    result["experiment_plan"].update(primary_metric="NDCG@10", secondary_metrics=["Recall@10", "Hit@10"])
    result["novelty_check"]["related_experiment_ids"] = []
    result["change"] = change
    return result


def test_multiround_dataset_profile_projection():
    scope = egress._Scope("LIVE-A", "main", "LIVE-A_17", False)
    item = dict(dataset="synthetic", task="next_rating_basket", train_bytes=135, train_sha256="e"*64)
    ident = "semantic:" + "c"*64
    row = dict(id=ident, evidence_id="EV:memory:"+digest(ident)[:20], evidence=["LIVE-A_17-0003"])
    def project(profile):
        return scope.memory("semantic", dict(row, statement=dump(profile)))
    assert project(item)["statement"] == "synthetic (next_rating_basket)"
    for bad in (dict(item, dataset="other"), dict(item, private_record="unapproved")):
        with pytest.raises(ValueError):
            project(bad)


def test_score_wire_and_receipt(tmp_path):
    task, ctx = sample(tmp_path)
    ctx["score_contract"]["grammar"] = SENTINEL
    ctx["backbone_structure"][scoring.MODEL]["editable"]["file"] = SENTINEL
    tree = dict(version=scoring.VERSION, tree=["mean", ["mul", "i", "u"]])
    change = dict(file=scoring.FILE, variable="score", value=tree)
    reply = proposal(change)
    seen = []
    p = provider()
    assert isinstance(p, OpenAICompatible)
    receipt = p.reserve(deepseek.PLAN)
    assert not receipt["sent"] and receipt["status"] == "PENDING"
    with deepseek.simulated(lambda body: seen.append(body) or response(reply)):
        result = ResearchAgent(p).propose_structured(task, ctx)
    assert result["change"] == change and receipt is p.receipt
    assert receipt["status"] == "OK" and receipt["sent"] and receipt["estimated_usd"] is None
    assert receipt["response_id"] == "req_12345" and receipt["system_fingerprint"] == "fp_123"
    assert receipt["model"] == receipt["reported_model"] == "deepseek-flash"
    assert receipt["documented_model"] != receipt["reported_model"]
    assert [receipt[k + "_tokens"] for k in ("input", "output", "cache_hit", "cache_miss")] == [8, 12, 2, 6]
    body, = seen
    assert SENTINEL not in dump([receipt, body]) and "structured_reply" not in receipt
    assert set(body) == {"temperature", "max_tokens", "thinking", "model", "messages", "response_format"}
    assert body["thinking"] == {"type": "disabled"} and body["temperature"] == .3 and body["max_tokens"] == 4096
    assert body["response_format"] == {"type": "json_object"}
    prompt, user = body["messages"]
    view = json.loads(user["content"])
    assert view["operation"] == deepseek.PLAN and view["score_contract"]["parent"] == scoring.DOT
    assert all(x in prompt["content"] for x in ("JSON", "score.json", "tree", "novelty_check", "NO_OP"))
    assert receipt["body_bytes"] == len(deepseek._encode(body).encode()) <= 81920


def boundary_context(tmp_path):
    _, ctx = sample(tmp_path, "LIVE-C", reflection=True)
    ctx["may_learn"] = True
    parent = {str(s):dict(scores=SEARCH, activity={}, frequency=10., gradient_l2=.02,
                          head_recall=.1, tail_recall=.04) for s in (42,43,44)}
    record = dict(experiment="LIVE-C_17-0003", parent="LIVE-C_17-0000", decision="REJECTED", failure=None,
                  change=ctx["outcome"]["change"], parent_by_seed=parent, measured={"42":parent["42"]})
    ctx["feedback"] = dict(current=record, original=dict(suspected_mechanism="Reduced popularity bias",
        predicted_outcomes=["Tail recall rises"], falsification_conditions=["No recall improvement"]),
        prior=[dict(record, experiment=f"LIVE-C_17-{i:04d}", measured=parent) for i in (1,2)])
    ctx["evidence_index"]["4"] = "EV:LIVE-C_17-0003:all:search"
    return ctx


@pytest.mark.parametrize("choice", ["REQUEST_INDUCTION", "DECLINE_INDUCTION", "INSUFFICIENT_EVIDENCE"])
def test_explicit_reflection(tmp_path, choice):
    from mle_rec.v15_report import induction_status
    ctx = boundary_context(tmp_path)
    reply = dict(OBSERVED_FACT=[4], INTERPRETATION="Search score unchanged", HYPOTHESIS="Weak exposure change",
                 INCONCLUSIVE="Not a causal claim", skill_decision=dict(choice=choice, reason="Two prior comparisons."))
    packet = response(reply)
    packet["usage"] = dict(prompt_tokens=100, completion_tokens=80)
    seen = []
    p = provider("LIVE-C")
    receipt = p.reserve(deepseek.REFLECT)
    with deepseek.simulated(lambda b: seen.append(b) or packet):
        value = ResearchAgent(p).reflect_structured(ctx)
    expected = dict(reply, OBSERVED_FACT=[ctx["evidence_index"]["4"]])
    if choice == "REQUEST_INDUCTION":
        expected["request_skill"] = True
    assert value == expected
    assert receipt["cache_hit_tokens"] is receipt["cache_miss_tokens"] is None
    assert SENTINEL not in dump(seen)
    view = json.loads(seen[0]["messages"][1]["content"])
    assert view["outcome"]["scores_by_seed"] == {"42": SEARCH}
    assert set(view["evidence_index"]) == {"1", "2", "4"} and "G4" not in dump(view)
    assert "skill_decision" in seen[0]["messages"][0]["content"]
    assert view["feedback"]["current"]["wins"] is None
    assert view["feedback"]["prior"][0]["wins"] == 0
    assert not view["feedback"]["prior"][0]["search_threshold_met"]
    if choice != "REQUEST_INDUCTION":
        assert induction_status([{}, {}, {}, dict(trials=[{}], structured_reflection=value)]) == choice


@pytest.mark.parametrize("bad", [None, True, {}, {"choice":"REQUEST_INDUCTION","reason":"ok"},
    {"choice":"INVALID","reason":"No supporting results."},
    {"choice":"DECLINE_INDUCTION","reason":"C:/private"},
    {"choice":"REQUEST_INDUCTION","reason":"Review previous data","extra":True}])
def test_bad_decision(tmp_path, bad):
    ctx = boundary_context(tmp_path)
    obj = dict(OBSERVED_FACT=[1], INTERPRETATION="No improvement", HYPOTHESIS="Uncertain mechanism",
               INCONCLUSIVE="Causality unresolved")
    if bad is not None:
        obj["skill_decision"] = bad
    with pytest.raises(ValueError):
        ResearchAgent.check_reflection(ctx, obj)
    d = dict(choice="REQUEST_INDUCTION",reason="Prior observations available.")
    with pytest.raises(ValueError):
        ResearchAgent.check_reflection(ctx, dict(obj, skill_decision=d, request_skill=True))
    with pytest.raises(ValueError):
        ResearchAgent.check_reflection(dict(ctx, may_learn=False), dict(obj, skill_decision=d))


def test_bad_feedback(tmp_path):
    for edit in ("foreign", "future", "score", "prose", "missing", "seed"):
        ctx = boundary_context(tmp_path)
        f = ctx["feedback"]
        if edit == "foreign":
            f["current"]["parent"] = "LIVE-B_17-0000"
        if edit == "future":
            f["prior"][0]["experiment"] = "LIVE-C_17-0004"
        if edit == "score":
            f["current"]["measured"]["42"]["scores"] = dict(SEARCH, **{"Hit@10":.8})
        if edit == "prose":
            f["original"]["predicted_outcomes"] = ["C:/private"]
        if edit == "missing":
            del ctx["may_learn"]
        if edit == "seed":
            f["prior"][0]["parent_by_seed"]["1042"] = {}
        with pytest.raises(ValueError):
            egress.outbound(deepseek.REFLECT, ctx, "LIVE-C", "main", False)


def diagnose(ctx):
    seed = str(ctx["task_specification"]["random_seeds"][0])
    groups = dict(active=dict(users=4, metrics=dict(SEARCH, confirm=SENTINEL), ratings=SENTINEL), test=SENTINEL)
    diag = dict(status="AVAILABLE", groups=groups, search=dict(SEARCH, private=SENTINEL),
                sampling=dict(method=sampling.DEFAULT, draws=10, users=SENTINEL),
                last_epochs=[dict(epoch=1, loss=.9, raw=SENTINEL)])
    value = dict(experiment=ctx["champion_summary"]["experiment_id"], decision="BASELINE",
                 gates={"G3": "PASS", "G4": SENTINEL}, seeds={seed: diag, SENTINEL: diag})
    ctx.update(step=2, action_evidence={DIAG: dict(tool="diagnose", status="OK", value=value)},
               last_observation=dict(name="diagnose", status="OK", evidence_id=DIAG))


def test_sampler_and_paper(tmp_path):
    task, ctx = sample(tmp_path, "LIVE-B")
    diagnose(ctx)
    snapshot, _ = paper_evidence.fixture()
    data = paper_evidence.open_corpus(snapshot)
    item = data["fragment"]
    hit = dict(sources.metadata(data["documents"][0]), rank=1, line=item["start"], headers=SENTINEL)
    ctx.update(untrusted_hits=[hit], external_evidence=[item], read_status="OK")
    plan = proposal(ctx["legal_changes"][0])
    ids = ["EV:champion", DIAG, item["evidence_id"]]
    plan["hypothesis"].update(evidence_ids=ids, external_claim="Sampling weights depend on item frequency.",
        paper_method="Sampling weights depend on item frequency", paper_conditions="Implicit pairwise ranking",
        parameter_choice="Check a negative tilt", replication_gap="Local controlled epoch count")
    action = dict(name="submit", parameters=plan, purpose="Check frequency weighting", evidence_ids=ids)
    seen = []
    p = provider("LIVE-B")
    p.reserve(actions.OP)
    with deepseek.simulated(lambda b: seen.append(b) or response(action)):
        agent = ResearchAgent(p)
        assert agent.act(ctx) == action
        assert agent.check_proposal(task, ctx, plan)["change"] == plan["change"]
    assert SENTINEL not in dump(seen) and paper_evidence.PROMPT in seen[0]["messages"][0]["content"]
    view = json.loads(seen[0]["messages"][1]["content"])
    assert view["external_evidence"][0]["text"] == item["text"] and "inspect" not in view["tools"]
    assert view["action_evidence"][DIAG]["value"]["seeds"]["42"]["search"] == SEARCH


def test_arms_and_memory(tmp_path):
    _, ctx = sample(tmp_path, "LIVE-C", "B")
    diagnose(ctx)
    eid = ctx["champion_summary"]["experiment_id"]
    ctx["retrieved_memory"] = dict(experiments=[dict(id=eid, applicability="SAME_SCOPE", decision="BASELINE",
        hypothesis="Baseline", modification="", interpretation=SENTINEL, evidence_id="EV:memory:" + digest(eid)[:20])])
    ctx["active_skills"] = [dict(skill_id="learned-" + "a" * 24, version=1, category="LEARNED",
        confidence=.25, content_hash="a" * 64,
        strategy=learned.MODE, trust="UNTRUSTED_ADVICE", preconditions=["Repeated failure"], procedure="Inspect Search",
        limitation="Small sample", expected_outcome="Detect failures", verification="Check paired NDCG@10", raw=SENTINEL)]
    view = egress.outbound(actions.OP, ctx, "LIVE-C", "B", False)
    assert SENTINEL not in dump(view) and view["active_skills"][0]["procedure"] == "Inspect Search"
    assert set(view["action_evidence"][DIAG]["value"]["seeds"]) == {"1042"}
    assert "adopted_skills" in deepseek.instruction(actions.OP, view)
    _, control = sample(tmp_path, "LIVE-C", "A")
    for key in ("active_skills", "retrieved_memory", "action_evidence"):
        with pytest.raises(ValueError):
            egress.outbound(actions.OP, dict(control, **{key: ctx[key]}), "LIVE-C", "A", False)
    with pytest.raises(ValueError):
        provider("LIVE-C", "A").reserve(learned.OP)
    _, main = sample(tmp_path, "LIVE-C")
    sid = ctx["active_skills"][0]["skill_id"]
    main["active_skills"] = [dict(ctx["active_skills"][0], confidence=.75,
        evidence_id="EV:memory:" + digest(f"skill:{sid}:1")[:20])]
    with pytest.raises(ValueError):
        egress.outbound(actions.OP, main, "LIVE-C", "main", False)
    main["remaining_budget"]["iterations"] = 2
    assert egress.outbound(actions.OP, main, "LIVE-C", "main", False)["active_skills"][0]["skill_id"] == sid


def test_induction(tmp_path):
    ctx = dict(experiments={}, parents={}, scope=SENTINEL, fields=[SENTINEL])
    for i in (1, 2):
        eid = f"LIVE-C_17-{i:04d}"
        fact = dict(id=eid, iteration=i, metric="NDCG@10", value=.23, delta=0., direction="flat",
                    decision="REJECTED", failure="PERFORMANCE_FAILURE", seeds=[42, 43, 44], wins=0)
        ctx["experiments"][eid] = dict(fact=fact, target=[sampling.FILE, sampling.VARIABLE],
                                       setting=(-1., 1.)[i - 1], external=None, raw=SENTINEL)
    method = dict.fromkeys(learned.TEXT, "Uncertain paired improvement")
    method.update(verification="Check paired NDCG@10", tags=["sampling"], parents=[], action="new",
                  steps=["Inspect NEGATIVE_SAMPLING_EXPONENT before changing exposure", "Contrast Search outcomes"],
                  observations=[v["fact"] for v in ctx["experiments"].values()], counter_evidence=[], external_ids=[])
    p = provider("LIVE-C")
    p.reserve(learned.OP)
    seen = []
    with deepseek.simulated(lambda b: seen.append(b) or response(dict(method=dict(method, observations=[1, 2])))):
        assert ResearchAgent(p).learn_skill(ctx)["method"] == method
    assert SENTINEL not in dump(seen) and "NEGATIVE_SAMPLING_EXPONENT" in seen[0]["messages"][0]["content"]
    for bad in (dict(ctx, parents={SENTINEL: {}}), dict(ctx, experiments={"LIVE-B_17-0001": {}})):
        with pytest.raises(ValueError):
            egress.outbound(learned.OP, bad, "LIVE-C", "main", False)


@pytest.mark.parametrize("finish", ["length", "content_filter", "tool_calls", "insufficient_system_resource", "aborted", SENTINEL])
def test_incomplete_completion(tmp_path, finish):
    _, ctx = sample(tmp_path)
    packet = response(NO_OP)
    packet["choices"][0]["finish_reason"] = finish
    p = provider()
    receipt = p.reserve(deepseek.PLAN)
    with deepseek.simulated(lambda _: packet), pytest.raises(ProviderUnavailable):
        p.complete(deepseek.PLAN, ctx)
    assert receipt["status"] == "INVALID_RESPONSE" and receipt["input_tokens"] == 8
    if finish == "aborted":
        assert receipt["finish_reason"] == finish
    assert SENTINEL not in dump(receipt) and "reply_sha256" not in receipt


@pytest.mark.parametrize("content", ["  ", "[1]", "{", '{"a":1,"a":2}', '{"a":NaN}', "{}",
    dict(NO_OP, reasoning_content=SENTINEL), dict(NO_OP, reason="<think>private</think>"),
    dict(NO_OP, reason="Bearer abc"), dict(NO_OP, reason="C:\\private"), dict(NO_OP, reason="/home/private")])
def test_no_invalid_output_on_receipt(tmp_path, content):
    _, ctx = sample(tmp_path)
    packet = response(content)
    packet.update(id="Bearer bad", system_fingerprint="sk-unsafe", model="deepseek-" + "/tmp")
    p = provider()
    receipt = p.reserve(deepseek.PLAN)
    with deepseek.simulated(lambda _: packet), pytest.raises(ProviderUnavailable) as exc:
        p.complete(deepseek.PLAN, ctx)
    assert receipt["reported_model"] is receipt["response_id"] is receipt["system_fingerprint"] is None
    assert receipt["sent"] and receipt["status"] == "INVALID_RESPONSE" and receipt["output_tokens"] == 12
    assert SENTINEL not in dump(receipt) and exc.value.__context__ is None and "reply_sha256" not in receipt


def test_unknown_usage_provider_error_timeout(tmp_path):
    _, ctx = sample(tmp_path)
    p = provider()
    for packet in [dict(response(NO_OP), usage={}), dict(response(NO_OP), error=dict(message=SENTINEL)),
                   dict(response(NO_OP), usage=dict(prompt_tokens=True, completion_tokens=2))]:
        receipt = p.reserve(deepseek.PLAN)
        with deepseek.simulated(lambda _: packet), pytest.raises(ProviderUnavailable):
            p.complete(deepseek.PLAN, ctx)
        assert receipt["status"] in ("PROVIDER_ERROR", "INVALID_USAGE") and SENTINEL not in dump(receipt)
    calls = []
    def timeout(body):
        calls.append(body)
        raise TimeoutError(SENTINEL)
    receipt = p.reserve(deepseek.PLAN)
    with deepseek.simulated(timeout):
        for _ in range(2):
            with pytest.raises(ProviderUnavailable):
                p.complete(deepseek.PLAN, ctx)
    assert len(calls) == 1 and receipt["status"] == "TIMEOUT" and receipt["input_tokens"] is None


def test_no_implicit_transport_or_oversize_request(tmp_path):
    _, ctx = sample(tmp_path)
    for p in (provider(), provider(live=True)):
        receipt = p.reserve(deepseek.PLAN)
        with pytest.raises(ProviderUnavailable):
            p.complete(deepseek.PLAN, ctx)
        assert not receipt["sent"]
    calls = []
    with deepseek.simulated(calls.append):
        p = provider()
        ctx["recent_experiments"] = [dict(experiment_id="LIVE-A_17-0000", hypothesis="测" * 4000,
            modification_summary="", promotion_status="BASELINE")] * 8
        receipt = p.reserve(deepseek.PLAN)
        with pytest.raises(ProviderUnavailable):
            p.complete(deepseek.PLAN, ctx)
        assert not receipt["sent"] and receipt["body_bytes"] > 81920
        with pytest.raises(ValueError), deepseek.authorized():
            pytest.fail("mixed transports")
        assert not calls


@pytest.mark.parametrize("code", [302, 401, 403, 429, 503])
def test_http_failure_receives_only_safe_metadata(code):
    from io import BytesIO
    from types import SimpleNamespace
    from time import perf_counter
    stream = BytesIO(dump(dict(error=dict(message=SENTINEL))).encode())
    fake = SimpleNamespace(status=code, getheader=lambda _: "req.42", read1=stream.read1)
    receipt = {}
    deepseek._receive(fake, receipt, None, perf_counter() + 1, None)
    assert receipt == dict(status="HTTP_ERROR", http_status=code, request_id="req.42")
    with pytest.raises(TimeoutError):
        deepseek._receive(fake, receipt, None, perf_counter() - 1, None)


def test_invalid_action_never_reaches_cache(tmp_path):
    _, ctx = sample(tmp_path, "LIVE-C")
    p = provider("LIVE-C")
    for reply in [dict(name="submit", parameters=dict(status="PROPOSED", hypothesis=dict(
            evidence_ids=["EV:champion"], hidden=SENTINEL)), purpose="Propose a change", evidence_ids=["EV:champion"]),
            dict(name="memory", parameters=dict(query=SENTINEL, private=True), purpose="Recall history",
                 evidence_ids=["EV:champion"])]:
        receipt = p.reserve(actions.OP)
        with deepseek.simulated(lambda b: response(reply)), pytest.raises(ProviderUnavailable):
            ResearchAgent(p).act(ctx)
        assert receipt["status"] == "INVALID_RESPONSE" and SENTINEL not in dump(receipt)


@pytest.mark.parametrize("bad", ["/etc/private", "C:/private", "Bearer example", "LIVE-B_17-0000",
                                 "test_scores = 1", "def secret_model(x):", {"nested": SENTINEL}])
def test_block_before_dispatch(tmp_path, bad):
    _, ctx = sample(tmp_path, "LIVE-C", reflection=True)
    ctx["outcome"]["hypothesis"] = bad
    p = provider("LIVE-C")
    receipt = p.reserve(deepseek.REFLECT)
    seen = []
    with deepseek.simulated(seen.append), pytest.raises(ProviderUnavailable):
        ResearchAgent(p).reflect_structured(ctx)
    assert not seen and receipt["status"] == "BLOCKED" and not receipt["sent"]


def recent_view(tmp_path):
    from statistics import fmean
    task, ctx = sample(tmp_path)
    parent = ctx["champion_summary"]
    scores = {str(i): dict(SEARCH) for i in (42, 43, 44)}
    parent.update(primary_metric=fmean([.23]*3), secondary_metrics={
        k: fmean([SEARCH[k]]*3) for k in task.secondary_metrics})
    tag = "a"*20
    ctx.update(search_scope=dict(turn=5, tag=tag, private=SENTINEL),
               search_reference=dict(parent=parent["experiment_id"], scores=scores, collected=False))
    for i in (4, 3):
        eid = f"LIVE-A_17-{i:04d}"
        ctx["recent_experiments"].append(dict(experiment_id=eid, promotion_status="REJECTED",
            hypothesis="Earlier trial", modification_summary="Changed dimension", change=None,
            search_check=dict(reason=None, scores=scores), hidden=False, evidence_id=f"EV:recent:{eid}:{tag}"))
    return task, ctx


def test_plan_index_round_trip(tmp_path):
    task, ctx = recent_view(tmp_path)
    ctx["evidence_index"] = {"1": SENTINEL}
    wire = []
    change = dict(file=scoring.MODEL, variable="DIM", value=32)
    def decide(body):
        assert SENTINEL not in dump(body)
        view = json.loads(body["messages"][1]["content"])
        wire.append(view)
        index = view["evidence_index"]
        assert index["1"] == "EV:champion"
        assert set(index.values()) == context.available_ids(view) == context.available_ids(ctx)
        selected = [v["evidence_id"] for v in view["recent_experiments"]]
        plan = proposal(change)
        plan["hypothesis"]["evidence_ids"] = [1]+[int(k) for k,v in index.items() if v in selected]
        return response(plan)
    p = provider()
    receipt = p.reserve(deepseek.PLAN)
    with deepseek.simulated(decide):
        result = ResearchAgent(p).propose_structured(task, ctx)
    assert receipt["status"] == "OK" and len(wire) == 1
    expected = {"EV:champion", *(v["evidence_id"] for v in ctx["recent_experiments"])}
    assert set(result["structured_proposal"]["hypothesis"]["evidence_ids"]) == expected
    assert result["change"] == change


@pytest.mark.parametrize("ids,code", [
    ([1, 0], "PROPOSAL_INDEX"), ([1, 999], "PROPOSAL_INDEX"),
    ([1, True], "PROPOSAL_CITATION_TYPE"), ([1, 2.0], "PROPOSAL_CITATION_TYPE"),
    ([1, "EV:champion"], "PROPOSAL_CITATION_TYPE"),
    ([1, 1], "PROPOSAL_DUPLICATE_ID"), ([2], "PROPOSAL_CHAMPION"),
    (["EV:champion", "EV:recent:LIVE-A_17-0004:"+"b"*20], "PROPOSAL_ID"),
    (["EV:champion", "LIVE-A_17-0004"], "PROPOSAL_ID"),
    (["EV:champion", "EV:external:"+"d"*64], "PROPOSAL_ID"),
    (["EV:champion", "EV:LIVE-B_17-0000:all:gates"], "PROPOSAL_ID"),
    (["EV:champion", "EV:memory:"+SENTINEL], "PROPOSAL_ID"),
    (["EV:champion", "EV:recent:LIVE-A_17-0002:"+"a"*20], "PROPOSAL_ID"),
    ([1], "PROPOSAL_PROSE_ID"),
])
def test_plan_invalid_citations_fail_once(tmp_path, ids, code):
    task, ctx = recent_view(tmp_path)
    plan = proposal(dict(file=scoring.MODEL, variable="DIM", value=32))
    plan["hypothesis"]["evidence_ids"] = ids
    if code == "PROPOSAL_PROSE_ID":
        plan["hypothesis"]["observation"] = "Unknown EV:recent:" + SENTINEL
    seen = []
    p = provider()
    receipt = p.reserve(deepseek.PLAN)
    with deepseek.simulated(lambda _: seen.append(True) or response(plan)):
        for _ in range(2):
            with pytest.raises(ProviderUnavailable):
                ResearchAgent(p).propose_structured(task, ctx)
    assert seen == [True] and receipt["failure_code"] == code
    assert receipt["status"] == "INVALID_RESPONSE" and "reply_sha256" not in receipt
    assert SENTINEL not in dump(receipt)


@pytest.mark.parametrize("bad", ["future", "hidden", "sealed", "foreign", "duplicate", "unbound", "tag"])
def test_no_invented_recent_authority(tmp_path, bad):
    _, ctx = recent_view(tmp_path)
    item = ctx["recent_experiments"][0]
    if bad in ("hidden", "sealed"):
        item[bad] = True
    elif bad == "future":
        ctx["search_scope"]["turn"] = 4
    elif bad == "foreign":
        item["experiment_id"] = "LIVE-C_17-0004"
    elif bad == "duplicate":
        ctx["recent_experiments"].append(deepcopy(item))
    elif bad == "unbound":
        del item["search_check"]
    else:
        item["evidence_id"] += "f"
    with pytest.raises(ValueError):
        egress.outbound(deepseek.PLAN, ctx, "LIVE-A", "main", False)


@pytest.mark.parametrize("unit", ["LIVE-B", "LIVE-C"])
def test_action_cannot_reuse_live_a_evidence(tmp_path, unit):
    _, ctx = sample(tmp_path, unit)
    view = egress.outbound(actions.OP, ctx, unit, "main", False)
    assert "evidence_index" not in view and "search_scope" not in view
    with pytest.raises(ValueError, match="unknown action evidence"):
        actions.validate(dict(name="abstain", purpose="No supported alternative", parameters={},
                              evidence_ids=["EV:recent:LIVE-A_17-0003:"+"a"*20]), view)


@pytest.mark.parametrize("role", ["main", "A", "B"])
def test_live_c_single_envelope(tmp_path, role):
    _, ctx = sample(tmp_path, "LIVE-C", role)
    view = egress.outbound(actions.OP, ctx, "LIVE-C", role, False)
    prompt = deepseek.instruction(actions.OP, view)
    sample_json = prompt.split("(replace placeholders): ", 1)[1].split(" The proposal belongs", 1)[0]
    sample_action = deepseek._decode(sample_json)
    assert list(sample_action) == ["name", "purpose", "parameters", "refs"]
    assert sample_action["refs"] == [1] and "evidence_ids" not in sample_action["parameters"]["hypothesis"]
    assert "change" not in sample_action["parameters"] and "0.5" not in prompt
    assert "INTEGER" in sample_action["parameters"]["change_id"] and "change_index" in prompt
    assert "unique keys" in prompt and prompt.count('"parameters":') == 2
    assert '"parameters":{},"refs":[1]' in prompt and 'ONLY in purpose' in prompt
    assert list(view["change_index"].values()) == view["legal_changes"]
    for key, change in view["change_index"].items():
        action = dict(sample_action, parameters=proposal(change))
        del action["parameters"]["change"]
        action["parameters"]["change_id"] = int(key)
        del action["parameters"]["hypothesis"]["evidence_ids"]
        resolved = deepseek._resolve_action(view, deepseek._decode(dump(action)))
        assert actions.validate(resolved, view)["parameters"] == proposal(change)
    p = provider("LIVE-C", role)
    for invalid in (sample_json.replace('"name":', '"name":"memory","name":', 1),
                    sample_json.replace('"hypothesis":', '"hypothesis":{},"hypothesis":', 1)):
        receipt = p.reserve(actions.OP)
        with deepseek.simulated(lambda _: response(invalid)), pytest.raises(ProviderUnavailable):
            ResearchAgent(p).act(ctx)
        assert receipt["status"] == "INVALID_RESPONSE" and receipt["failure_code"] == "CONTENT_DUPLICATE_KEY"
        assert "reply_sha256" not in receipt and "short public goal" not in dump(receipt)


@pytest.mark.parametrize("overrides,code", [
    (dict(extra=SENTINEL), "ACTION_FIELDS"),
    (dict(name="history"), "ACTION_UNAVAILABLE"),
    (dict(parameters=[]), "ACTION_PARAMETERS"),
    (dict(purpose="a"), "ACTION_PURPOSE"),
    (dict(purpose="Cite EV:champion"), "ACTION_PURPOSE"),
    (dict(evidence_ids=[]), "ACTION_CITATIONS"),
    (dict(evidence_ids=["EV:champion", "EV:champion"]), "ACTION_CITATIONS"),
    (dict(evidence_ids=["EV:action:"+"d"*24]), "ACTION_CITATIONS"),
    (dict(parameters={"query": ""}), "ACTION_QUERY"),
    (dict(name="diagnose"), "ACTION_TARGET"),
    (dict(name="abstain"), "ACTION_ABSTENTION"),
    (dict(name="submit"), "ACTION_SUBMISSION"),
    (dict(name="submit", parameters={"status":"PROPOSED"}), "CONTRACT_KEY_LOOKUP"),
    (dict(name="submit", parameters={"status":"PROPOSED","hypothesis":None}), "CONTRACT_TYPE"),
])
def test_live_c_rejected_action_code(tmp_path, overrides, code):
    _, ctx = sample(tmp_path, "LIVE-C")
    reply = dict(name="skills", parameters={"query":SENTINEL}, purpose="Check local advice",
                 evidence_ids=["EV:champion"])
    reply.update(overrides)
    p = provider("LIVE-C")
    receipt = p.reserve(actions.OP)
    called = []
    with deepseek.simulated(lambda _: called.append(True) or response(reply)):
        for _ in range(2):
            with pytest.raises(ProviderUnavailable):
                ResearchAgent(p).act(ctx)
    assert called == [True]
    assert receipt["status"] == "INVALID_RESPONSE" and receipt["failure_code"] == code
    assert SENTINEL not in dump(receipt) and "reply_sha256" not in receipt


def test_unknown_contract_diagnostic_is_opaque():
    for exc in (ValueError(SENTINEL), RuntimeError(SENTINEL)):
        assert deepseek._failure_code("CONTRACT", exc) == "CONTRACT"


def indexed_ctx(tmp_path):
    task, ctx = sample(tmp_path, 'LIVE-C')
    diagnose(ctx)
    ctx['tools'].update(compare='id', history='id')
    eid = ctx['champion_summary']['experiment_id']
    ctx['retrieved_memory'] = dict(experiments=[dict(id=eid, applicability='SAME_SCOPE', decision='BASELINE',
        hypothesis='Baseline', modification='', evidence_id='EV:memory:' + digest(eid)[:20])])
    ctx['change_index'] = {'4': SENTINEL}
    ctx['action_index'] = {'1': SENTINEL}  # untrusted index must never be forwarded
    return task, ctx, egress.outbound(actions.OP, ctx, 'LIVE-C', 'main', False)


@pytest.mark.parametrize('name,target', [('skills',None), ('memory',None), ('abstain',None),
    ('diagnose',1), ('diagnose',3), ('compare',1), ('compare',3), ('history',3), ('submit',None)])
def test_indexed_action_binding(tmp_path, name, target):
    task, ctx, view = indexed_ctx(tmp_path)
    assert view['action_index']['1'] == 'EV:champion' and view['action_index']['2'] == DIAG
    assert SENTINEL not in dump(view) and view['submit_refs'] == [1, 2, 3]
    args = {}
    if name == 'submit':
        change = view['legal_changes'][0]
        args = proposal(change)
        del args['change']
        args['change_id'] = int(next(iter(view['change_index'])))
        del args['hypothesis']['evidence_ids']
    elif target:
        args = dict(id=target)
    elif name != 'abstain':
        args = dict(query='local sampling evidence')
    wire = dict(name=name, purpose='Check available evidence', parameters=args, refs=[3, 1, 2])
    p = provider('LIVE-C')
    receipt = p.reserve(actions.OP)
    with deepseek.simulated(lambda _: response(wire)):
        result = ResearchAgent(p).act(ctx)
    assert actions.validate(result, ctx) == result
    assert deepseek.indexed_reply(result, view['action_index'], view['change_index']) == wire
    assert receipt['action_index_sha256'] == digest(view['action_index'])
    assert receipt['change_index_sha256'] == digest(view['change_index'])
    assert receipt['reply_sha256'] == digest(wire) != digest(result)
    if target:
        assert result['parameters']['id'] == view['action_index'][str(target)]
    if name == 'submit':
        assert result['parameters']['hypothesis']['evidence_ids'] == result['evidence_ids']
        assert ResearchAgent(p).check_proposal(task, ctx, result['parameters'])['change'] == change


@pytest.mark.parametrize('override,code', [
    (dict(refs=[]), 'ACTION_REF_TYPE'), (dict(refs=[True]), 'ACTION_REF_TYPE'),
    (dict(refs=[1.0]), 'ACTION_REF_TYPE'), (dict(refs=[1, DIAG]), 'ACTION_REF_TYPE'),
    (dict(refs=[1, 1]), 'ACTION_REF_DUPLICATE'), (dict(refs=[0]), 'ACTION_REF_UNKNOWN'),
    (dict(refs=[4]), 'ACTION_REF_UNKNOWN'), (dict(evidence_ids=['EV:champion']), 'ACTION_FIELDS'),
    (dict(name='history'), 'ACTION_HISTORY'), (dict(parameters=dict(id=3)), 'ACTION_TARGET'),
    (dict(parameters=dict(id=True)), 'ACTION_TARGET'), (dict(parameters=dict(id=1, extra=1)), 'ACTION_TARGET'),
    (dict(parameters=dict(id=2), refs=[2]), 'ACTION_EXPERIMENT'),
    (dict(name='memory', parameters={'query':' '}), 'ACTION_QUERY'),
    (dict(name='submit', parameters={'hypothesis':{'evidence_ids':['EV:champion']}}), 'ACTION_NESTED_REFS'),
])
def test_indexed_invalid_actions_fail_closed(tmp_path, override, code):
    _, ctx, _ = indexed_ctx(tmp_path)
    wire = dict(name='diagnose', purpose='Check available evidence', parameters={'id':1}, refs=[1])
    wire.update(override)
    p = provider('LIVE-C')
    receipt = p.reserve(actions.OP)
    seen = []
    with deepseek.simulated(lambda _: seen.append(True) or response(wire)):
        for _ in range(2):
            with pytest.raises(ProviderUnavailable):
                ResearchAgent(p).act(ctx)
    assert seen == [True] and receipt['failure_code'] == code
    assert not {'reply_sha256', 'action_index_sha256'} & receipt.keys() and SENTINEL not in dump(receipt)


def test_indexed_submit_restrictions(tmp_path):
    _, ctx, view = indexed_ctx(tmp_path)
    ctx['action_evidence'][DIAG] = dict(tool='skills', status='EMPTY')
    args = proposal(ctx['legal_changes'].pop())
    del args['hypothesis']['evidence_ids']
    packet = dict(name='submit', purpose='Check available evidence', parameters=args)
    p = provider('LIVE-C')
    for refs, code in [([3], 'PROPOSAL_CHAMPION'), ([1,2], 'ACTION_EMPTY_OBSERVATION'),
                       ([1], 'SAMPLER_UNAVAILABLE')]:
        receipt = p.reserve(actions.OP)
        with deepseek.simulated(lambda _: response(dict(packet, refs=refs))), pytest.raises(ProviderUnavailable):
            ResearchAgent(p).act(ctx)
        assert receipt['failure_code'] == code
    with pytest.raises(ValueError, match='index drift'):
        deepseek._resolve_action(dict(view, action_index={'1':DIAG}), dict(packet, refs=[1]))
    _, fresh = sample(tmp_path, 'LIVE-C')
    view = egress.outbound(actions.OP, fresh, 'LIVE-C', 'main', False)
    with pytest.raises(ValueError, match='ref unknown'):
        deepseek._resolve_action(view, dict(packet, refs=[1, 2]))
    _, b = sample(tmp_path, 'LIVE-B')
    assert not {'action_index', 'change_index'} & egress.outbound(actions.OP, b, 'LIVE-B', 'main', False).keys()


def _submit(**selection):
    params = proposal(sampling.options(sampling.DEFAULT)[0])
    del params["hypothesis"]["evidence_ids"], params["change"]
    params.update(selection)
    return dict(name="submit", purpose="Test one sampling contrast", refs=[1], parameters=params)


def test_filtered_change_menu_and_replay(tmp_path):
    task, ctx, original = indexed_ctx(tmp_path)
    assert set(original['change_index']) == {'1','3','4'}
    ctx['legal_changes'] = [original["change_index"]["4"]]
    view = egress.outbound(actions.OP, ctx, 'LIVE-C', 'main', False)
    assert view['change_index'] == {'4':ctx['legal_changes'][0]}
    p = provider('LIVE-C')
    receipt = p.reserve(actions.OP)
    wire = _submit(change_id=4)
    with deepseek.simulated(lambda _: response(wire)):
        action = ResearchAgent(p).act(ctx)
    assert receipt['reply_sha256'] == digest(wire)
    assert ResearchAgent(p).check_proposal(task, ctx, action['parameters'])['change'] == ctx['legal_changes'][0]
    assert deepseek.indexed_reply(action, view['action_index'], view['change_index']) == wire
    with pytest.raises(ValueError, match='change index drift'):
        deepseek.indexed_reply(action, view['action_index'], {})
    with pytest.raises(ValueError, match='change index drift'):
        deepseek._resolve_action(dict(view,change_index=original['change_index']),wire)
    with pytest.raises(ValueError, match='duplicate sampler'):
        egress.outbound(actions.OP, dict(ctx,legal_changes=ctx['legal_changes']*2), 'LIVE-C','main',False)


@pytest.mark.parametrize('selection,code', [
    ({}, 'CHANGE_ID_REQUIRED'),
    *[(dict(change_id=x), 'CHANGE_ID_TYPE') for x in (True, None, 4.0, "4", [], {})],
    *[(dict(change_id=x), 'CHANGE_ID_DOMAIN') for x in (-1, 0, 5)],
    (dict(change_id=1), 'SAMPLER_UNAVAILABLE'),
    (dict(change_id=3), 'SAMPLER_UNAVAILABLE'),
    (dict(change_id=2), 'SAMPLER_UNCHANGED'),
    (dict(change_id=4,change={}), 'SAMPLER_AMBIGUOUS'),
    *[(dict(change=dict(file=sampling.FILE,variable=sampling.VARIABLE,value=x)),code)
      for x,code in ((True,'SAMPLER_VALUE_TYPE'), (None,'SAMPLER_VALUE_TYPE'),
                     ('1.0','SAMPLER_VALUE_TYPE'), (SENTINEL,'SAMPLER_VALUE_TYPE'),
                     (.25,'SAMPLER_VALUE_DOMAIN'), (0,'SAMPLER_UNCHANGED'),
                     (.5,'SAMPLER_UNAVAILABLE'), (1.0,'CHANGE_ID_REQUIRED'))],
])
def test_invalid_sampler_never_inferred(tmp_path,selection,code):
    _, ctx, _ = indexed_ctx(tmp_path)
    ctx['legal_changes'] = ctx['legal_changes'][-1:]
    p = provider('LIVE-C')
    receipt = p.reserve(actions.OP)
    calls = []
    with deepseek.simulated(lambda _: calls.append(True) or response(_submit(**selection))):
        for _ in range(2):
            with pytest.raises(ProviderUnavailable):
                ResearchAgent(p).act(ctx)
    assert calls == [True] and receipt['status'] == 'INVALID_RESPONSE' and receipt['failure_code'] == code
    assert not {'reply_sha256','change_index_sha256'} & receipt.keys() and SENTINEL not in dump(receipt)


def test_diagnostic_coverage_uses_only_paired_points(tmp_path):
    ctx = boundary_context(tmp_path)
    item = ctx['feedback']['current']
    item['paired_diagnostics'] = {SENTINEL:['44']}
    item['measured']['42'] = dict(item['measured']['42'],gradient_l2=0,frequency=None,
        activity=dict(active=SEARCH,less_active=SEARCH))
    item['parent_by_seed']['42'].update(tail_recall=None,activity=dict(active=SEARCH))
    view = egress.outbound(deepseek.REFLECT,ctx,'LIVE-C','main',False)
    assert not view['gradient_statistics'] and SENTINEL not in dump(view)
    assert view['feedback']['current']['paired_diagnostics'] == dict(gradient_l2=['42'],frequency=[],
        head_recall=['42'],tail_recall=[],active=['42'],less_active=[])
    assert len(view['feedback']['prior'][0]['paired_diagnostics']['gradient_l2']) == 3
    instruction = deepseek.instruction(deepseek.REFLECT,view)
    assert all(k in instruction for k in ('paired_diagnostics','gradient_l2','frequency','decision','activity'))


def _skipped_context(tmp_path):
    ctx = boundary_context(tmp_path)
    ctx["outcome"].update(promotion_status="SKIPPED", hypothesis="", change=None, scores_by_seed={})
    ctx["feedback"].update(abstention_reason="No supported contrast in the current menu.", original=None)
    ctx["feedback"]["current"].update(decision="SKIPPED", measured={}, change=None)
    ctx["feedback"]["prior"][1]["change"] = sampling.options(sampling.DEFAULT)[1]
    ctx["evidence_index"] = {"1":"EV:champion", "2":"EV:LIVE-C_17-0001:all:search",
                             "3":"EV:LIVE-C_17-0002:all:search", "4":"EV:LIVE-C_17-0003:all:search"}
    return ctx


@pytest.mark.parametrize("choice", ["REQUEST_INDUCTION","DECLINE_INDUCTION","INSUFFICIENT_EVIDENCE"])
def test_legal_skip_decision(tmp_path, choice):
    ctx = _skipped_context(tmp_path)
    p = provider("LIVE-C")
    receipt = p.reserve(deepseek.REFLECT)
    reply = dict(OBSERVED_FACT=[2,3], INTERPRETATION="Two observed contrasts.", HYPOTHESIS="Exposure may matter.",
                 INCONCLUSIVE="No third measurement.", skill_decision=dict(choice=choice, reason="Compare both attempts."))
    seen = []
    with deepseek.simulated(lambda b: seen.append(b) or response(reply)):
        result = ResearchAgent(p).reflect_structured(ctx)
    assert receipt["status"] == "OK" and result.get("request_skill",False) == (choice=="REQUEST_INDUCTION")
    assert result["skill_decision"] == reply["skill_decision"]
    view = json.loads(seen[0]["messages"][1]["content"])
    assert set(view["evidence_index"]) == {"1","2","3"}
    assert view["feedback"]["visible_gates"] == [] and view["verification"] == []
    assert not view["feedback"]["current"]["measured"] and not view["feedback"]["current"]["complete"]
    assert "BOTH prior Search" in seen[0]["messages"][0]["content"]
    assert not view["outcome"]["scores_by_seed"] and "confirm" not in dump(view).lower()
    for ids,code in [([2],"ABSTENTION_HISTORY"),([2,3,4],"REFLECTION_INDEX")]:
        rec = p.reserve(deepseek.REFLECT)
        with deepseek.simulated(lambda b: response(dict(reply,OBSERVED_FACT=ids))), pytest.raises(ProviderUnavailable):
            ResearchAgent(p).reflect_structured(ctx)
        assert rec["failure_code"] == code


@pytest.mark.parametrize("params,purpose,code",[
    ({"reason":"extra field"},"No supporting evidence","ACTION_ABSTENTION"),
    ({"change_id":4},"No supporting evidence","ACTION_ABSTENTION"),
    ({}, "skip", "ABSTENTION_REASON"), ({}, "<specific public reason>", "ABSTENTION_REASON"),
    ({}, "No supported intervention", None)])
def test_only_explicit_abstention(tmp_path, params, purpose, code):
    _, ctx, _ = indexed_ctx(tmp_path)
    wire = dict(name="abstain",parameters=params,purpose=purpose,refs=[1])
    p = provider("LIVE-C")
    rec = p.reserve(actions.OP)
    seen = []
    with deepseek.simulated(lambda b: seen.append(True) or response(wire)):
        if code:
            with pytest.raises(ProviderUnavailable):
                ResearchAgent(p).act(ctx)
            assert rec["failure_code"] == code and "reply_sha256" not in rec
        else:
            assert ResearchAgent(p).act(ctx)["purpose"] == purpose
        with pytest.raises(ProviderUnavailable):
            ResearchAgent(p).act(ctx)
    assert seen == [True]


def test_invalid_skip_history(tmp_path):
    for bad in ("partial","future","wrong_decision","unmeasured_claim","no_reason","hidden"):
        ctx = _skipped_context(tmp_path)
        raw = ctx["feedback"]
        if bad=="partial":
            raw["prior"][0]["measured"] = {}
        elif bad=="future":
            raw["prior"][0]["experiment"] = "LIVE-C_17-0004"
        elif bad=="wrong_decision":
            raw["current"]["decision"] = ctx["outcome"]["promotion_status"] = "FAILED"
        elif bad=="unmeasured_claim":
            raw["original"] = {}
        elif bad=="no_reason":
            raw.pop("abstention_reason")
        else:
            raw["abstention_reason"] = "From LIVE-A_17"
        with pytest.raises(ValueError):
            egress.outbound(deepseek.REFLECT,ctx,"LIVE-C","main",False)


def test_skip_boundaries_and_failure_guards():
    from mle_rec.v15_report import induction_status
    purpose = "No evidence for another trial"
    step = dict(name="abstain",status="ABSTAINED",purpose=purpose)
    row = dict(campaign_id="LIVE-C_17",iteration=3,trials=[],actions=[step],plan=purpose,reason=purpose,
               execution_status="SKIPPED",promotion_status="SKIPPED")
    assert learned.boundary_abstention(row)
    for field in ("failure_type","submission","change","attempts","security_event","trials"):
        with pytest.raises(ValueError):
            learned.boundary_abstention(dict(row,**{field:True}))
    for status in ("PENDING","INVALID","UNKNOWN","EMPTY"):
        assert not learned.boundary_abstention(dict(row,actions=[dict(step,status=status)]))
    for values in (dict(iteration=2),dict(iteration=4),dict(campaign_id="LIVE-B_17"),
                   dict(campaign_id="v0123456789abcdefB"),dict(actions=[])):
        assert not learned.boundary_abstention(dict(row,**values))
    assert induction_status([{}, {}, {}, dict(row,distillation_skip="INCOMPATIBLE_PAIRED_EVIDENCE")]) == "INCOMPATIBLE_PAIRED_EVIDENCE"
    for choice in ("DECLINE_INDUCTION","INSUFFICIENT_EVIDENCE"):
        ref = dict(skill_decision=dict(choice=choice, reason=purpose))
        assert induction_status([{}, {}, {}, dict(row,structured_reflection=ref)]) == choice


def d5_sample(tmp_path,role='main'):
    from mle_rec import ablation
    task,ctx=sample(tmp_path,'LIVE-C',role)
    fixed={scoring.MODEL:dict(DIM=32,INIT_STD=.1)}
    ctx['training_contract']=ablation.bpr_contract(dict(method=sampling.DEFAULT,
        method_sha256=sampling.method_hash(sampling.DEFAULT),sampling_contrast=True,numeric_settings=fixed),task.training_config)
    ctx['legal_changes']=ablation.bpr_options(sampling.DEFAULT,fixed,True)
    view=egress.outbound(actions.OP,ctx,'LIVE-C',role,False,ablation.BPR_SPACE)
    return task,ctx,view


@pytest.mark.parametrize('role',['main','A','B'])
def test_d5_choices(tmp_path,role):
    from mle_rec import ablation
    task,ctx,v=d5_sample(tmp_path,role)
    assert set(v['change_index'])==set('1345789')|{'10','11'}
    assert SENTINEL not in dump(v) and 'Change only NEGATIVE' not in dump(v)
    assert 'No direction is preferred' in deepseek.instruction(actions.OP,v)
    with pytest.raises(ValueError):
        egress.outbound(actions.OP,ctx,'LIVE-C',role,False)
    for key, change in v['change_index'].items():
        args=proposal(change)
        del args['change'],args['hypothesis']['evidence_ids']
        del args['hypothesis']['target_component']
        args['change_id']=int(key)
        wire=dict(name='submit',purpose='Test a single intervention',parameters=args,refs=[1])
        result=deepseek._resolve_action(v,wire)
        deepseek._validate(actions.OP,v,result,ctx)
        assert context.proposal(task,ctx,result['parameters'])['change']==change
        assert deepseek.indexed_reply(result,v['action_index'],v['change_index'],ablation.BPR_SPACE)==wire
    for bad in (True,5.,'5',0,2,6,12,13):
        with pytest.raises(ValueError):
            deepseek._resolve_change(v,dict(change_id=bad))
    for bad in (dict(file=scoring.MODEL,variable='DIM',value=16.0),
                dict(file=scoring.MODEL,variable='DIM',value=128),
                dict(file=scoring.MODEL,variable='INIT_STD',value=True),
                dict(file='other.py',variable='DIM',value=16),
                dict(file=scoring.MODEL,variable='DIM',value=16,other=0)):
        with pytest.raises(ValueError):
            ablation.choice_id(bad)
    with pytest.raises(ValueError):
        context.proposal(task,ctx,dict(proposal(v['change_index']['5']),change=v['change_index']['10']))
    filtered=egress.outbound(actions.OP,dict(ctx,legal_changes=ctx['legal_changes'][1:]),'LIVE-C',role,
                             False,ablation.BPR_SPACE)
    assert filtered['change_index']=={k:c for k,c in v['change_index'].items() if k!='1'}
    with pytest.raises(ValueError):
        deepseek._resolve_change(filtered,dict(change_id=1))


@pytest.mark.parametrize("role", ["main","A","B"])
def test_p22_design_inheritance(tmp_path, role):
    from mle_rec import ablation
    task,ctx,v=d5_sample(tmp_path,role)
    parent = sampling.DEFAULT
    settings = v["training_contract"]["settings"]
    prompt = deepseek.instruction(actions.OP,v)
    assert "training_contract.designs" in prompt and "Do not send change," not in prompt
    for key,value in [("score",["sum",["mul","u",["tanh","i"]]]),
                      ("REGULARIZATION",dict(kind="l1",weight=.01)),
                      ("LOSS",dict(kind="hinge",margin=1))]:
        change = dict(file=sampling.FILE,variable=key,value=value)
        args = proposal(change)
        del args["change"],args["hypothesis"]["evidence_ids"]
        del args["hypothesis"]["target_component"]
        args["design"]=dict(variable=key,value=value)
        wire=dict(name="submit",purpose="Test a single intervention",parameters=args,refs=[1])
        result=deepseek._resolve_action(v,wire)
        deepseek._validate(actions.OP,v,result,ctx)
        assert deepseek.indexed_reply(result,v["action_index"],v["change_index"],ablation.BPR_SPACE)==wire
        prior = parent
        parent = ablation.transition(change,prior,settings,True,task.training_config)
        assert all(parent[k]==prior[k] for k in prior)
        with pytest.raises(ValueError,match="unchanged design"):
            ablation.transition(change,parent,settings,True,task.training_config)
        v["training_contract"]["attempted_designs"].append(ablation.canonical(change))
        with pytest.raises(ValueError,match="repeated design"):
            deepseek._resolve_action(v,wire)
        with pytest.raises(ValueError,match="ambiguous design"):
            deepseek._resolve_change(v,dict(args,change_id=1))
    for k in ("1","5","9"):
        child = ablation.transition(v["change_index"][k],parent,settings,True,task.training_config)
        assert all(child[key]==parent[key] for key in sampling.DESIGNS)
    assert sampling.method_hash(parent)!=sampling.method_hash(sampling.DEFAULT)
    assert sampling.artifact(sampling.DEFAULT)==b'{"exponent":0.0,"version":"p7-sampler-v1"}\n'


@pytest.mark.parametrize("key,value,code",[
    ("score",["sum",["exec","i"]],"SCORE_OPERATOR"),
    ("score",["sum","u"],"SCORE_INPUTS"),
    ("score",["sum",["scale",True,["mul","u","i"]]],"SCORE_SCALE"),
    ("REGULARIZATION",dict(kind="l2",weight=True),"REG_DOMAIN"),
    ("REGULARIZATION",dict(kind="none",weight=.01),"REG_DOMAIN"),
    ("REGULARIZATION",dict(kind="l2",weight=.01,raw=SENTINEL),"REG_FIELDS"),
    ("LOSS",dict(kind="softplus",margin=float("nan")),"LOSS_DOMAIN"),
    ("LOSS",dict(kind="hinge",margin=0),"LOSS_DOMAIN"),
    ("LOSS",dict(kind="hinge",margin=1,raw=SENTINEL),"LOSS_FIELDS"),
    ("DIM",32,"DESIGN_TARGET")])
def test_p22_reject(tmp_path,key,value,code):
    task,ctx,v=d5_sample(tmp_path)
    with pytest.raises(ValueError) as exc:
        deepseek._resolve_change(v,dict(design=dict(variable=key,value=value)))
    assert deepseek._failure_code("CONTRACT",exc.value) == code
    assert SENTINEL not in str(exc.value)


def test_p22_score_cost():
    from mle_rec import ablation
    cfg = dict(batch_size=1024,n_items=1670,n_users=943)
    numeric = {scoring.MODEL:dict(DIM=32,INIT_STD=.1)}
    branch = ["mul","u","i"]
    group = ["add",branch,branch]
    parent = dict(sampling.DEFAULT, score=["sum",["add",group,group]])
    options = ablation.bpr_options(parent,numeric,True,cfg)
    assert 96 not in [c["value"] for c in options if c["variable"]=="DIM"]
    with pytest.raises(ValueError,match="resource limit"):
        ablation.transition(dict(file=scoring.MODEL,variable="DIM",value=96),parent,numeric,True,cfg)


@pytest.mark.parametrize("key,value", [("LOSS",dict(kind="hinge",margin=1)),
    ("REGULARIZATION",dict(kind="l2",weight=.001)),("score",["sum",["mul","u",["tanh","i"]]])])
def test_p22_induction(tmp_path,key,value):
    from mle_rec import ablation
    ctx=dict(experiments={},parents={})
    for i in (1,2):
        eid = f"LIVE-C_17-{i:04d}"
        fact = dict(id=eid,iteration=i,metric="NDCG@10",value=.23,delta=-.01,direction="worse",
                    decision="REJECTED",failure="PERFORMANCE_FAILURE",seeds=[42,43,44],wins=0)
        ctx["experiments"][eid]=dict(fact=fact,target=[sampling.FILE,key],setting=value,external=None)
    view=egress.outbound(learned.OP,ctx,"LIVE-C","main",False,ablation.BPR_SPACE)
    assert view["experiments"][eid]["setting"]==sampling.design(key,value)
    assert learned.groups(view)==[[1,2]]


def test_p22_single_target(tmp_path):
    from mle_rec import ablation
    task,ctx,v=d5_sample(tmp_path)
    assert "target_component" not in deepseek.instruction(actions.OP,v)
    args=proposal(v["change_index"]["5"])
    del args["change"], args["hypothesis"]["evidence_ids"]
    args["change_id"]=5
    wire=dict(name="submit",purpose="Test one intervention",parameters=args,refs=[1])
    for extra in ("DIM","score",None):
        args["hypothesis"]["target_component"]=extra
        with pytest.raises(ValueError,match="duplicate design target"):
            deepseek._resolve_action(v,wire)
    del args["hypothesis"]["target_component"]
    action=deepseek._resolve_action(v,wire)
    assert action["parameters"]["hypothesis"]["target_component"]=="DIM"
    action["parameters"]["hypothesis"]["target_component"]="score"
    with pytest.raises(ValueError,match="inconsistent BPR target"):
        deepseek.indexed_reply(action,v["action_index"],v["change_index"],ablation.BPR_SPACE)


def test_p23_equal_summary_and_isolation(tmp_path):
    from mle_rec import ablation
    _,ctx,_ = d5_sample(tmp_path)
    ctx.update(turn=2,history_directory=["LIVE-C_17-0001"],previous=dict(id="LIVE-C_17-0001",
        change=ctx["legal_changes"][0],decision="REJECTED",prediction="NDCG@10 MEAN_GT 0.1",
        paired_delta=-.02, evidence_id="EV:previous",secret_key=SENTINEL))
    ctx["tools"] = dict(submit="proposal",abstain="{}",diagnose="id",compare="id")
    def project(c):
        return egress.outbound(actions.OP,ctx,"LIVE-C","main",False,ablation.BPR_SPACE,c)
    expected=None
    for c in ("M0","M1","M2"):
        ctx["memory_condition"]=c
        if c=="M1":
            ctx["tools"]["memory"]="query"
        if c=="M2":
            ctx["tools"]["recall"]="round"
        view=project(c)
        assert SENTINEL not in dump(view) and "EV:previous" in view["action_index"].values()
        assert "Obtain a diagnosis" not in deepseek.instruction(actions.OP,view)
        if expected:
            assert dict(view,tools={})==expected
        expected=dict(view,tools={})
    for n in [True,0,-1,1.0,2,3,999,"1",None]:
        with pytest.raises(ValueError):
            actions.validate(dict(name="recall",purpose="Review an experiment",parameters=dict(round=n),
                                  evidence_ids=["EV:champion"]),view)
    with pytest.raises(ValueError):
        project("M1")
    for c in ("M0","M1"):
        ctx["memory_condition"]=c
        with pytest.raises(ValueError):
            project(c)
    ctx.update(memory_condition="M0",tools={"submit":"proposal"},retrieved_memory={"experiments":[{}]})
    with pytest.raises(ValueError):
        project("M0")
    ctx.update(memory_condition="M2",retrieved_memory={},history_directory=["LIVE-C_17-0002"])
    with pytest.raises(ValueError):
        project("M2")
