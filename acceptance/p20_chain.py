"""P20: same public P17 fixture, isolated offline Studies, no skill treatment or ranking."""
from argparse import ArgumentParser
from copy import deepcopy
from math import isclose
from pathlib import Path
import socket
from unittest.mock import patch

import torch

from acceptance.p18_evidence import CELL, TEXT, invoke, note
from mle_rec.experiment.recommendation.backbones.bpr_mf import BPRMF
from mle_rec.experiment.recommendation.evaluation.evaluate import measure, model_scores
from mle_rec import actions, campaign, method_evidence, observations, p20_decision, sampling, source_http, v15, v15_report
from mle_rec.agent import OfflineReplies
from mle_rec.diagnostics import P7_VERSION
from mle_rec.memory import scope_of
from mle_rec.p7_integrity import baseline, weights
from mle_rec.schemas import dump, require, write
from mle_rec.skills import digest
from mle_rec.storage import Store
from mle_rec.study_runner import checkpoint, history, read

PAIRED = ("manual", "fixed", "adaptive")
CASES = (*PAIRED, "unsupported", "off")
STOPS = ("read", "submitted", "trained")


def policy(case):
    return p20_decision.config((case if case in PAIRED else "adaptive") + "-v1",
                               "favor-frequent" if case == "manual" else None)


def public_inputs(base, public):
    require(public.is_absolute() and public.name == "public" and public.resolve() == public
            and not base.resolve().is_relative_to(public), "separate absolute public root required")
    for name in ("task.json", "commitment.json", "train.tsv", "search.tsv", "confirm.tsv"):
        path = public/name
        require(path.resolve() == path and path.is_file(), "missing or linked public input")
    commitment = read(public/"commitment.json")
    require(commitment == dict(labels_sha256=digest("P17 synthetic, no final data")) and
            read(public/"task.json")["dataset_name"] == "synthetic", "P17 fixture required")
    task = v15.validate_task(public/"task.json", commitment, True)
    require(task.task_name == "P17 CPU synthetic" and task.protocol["users"] == 8 and task.protocol["items"] == 32
            and task.llm_call_budget == 24, "wrong synthetic fixture")


def freeze(root, public, case):
    mode = policy(case)
    args = ["freeze", public/"task.json", "--protocol", v15.VERSION, "--scripted", "--groups", "Active",
            "--seeds", 17, "--rounds", 2, "--commitment", public/"commitment.json", "--diagnostics", P7_VERSION,
            "--training-method", sampling.VERSION, "--decision-policy", mode["policy"]]
    if mode["intent"]:
        args.extend(["--manual-intent", mode["intent"]])
    if case != "off":
        kind = "positive" if case in PAIRED else "unsupported"
        args.extend(["--method-evidence", method_evidence.VERSION, "--corpus", root.parent/(kind+".json"),
                     "--corpus-sha256", note(TEXT[kind])["sha256"]])
    invoke(root, *args)


def prefix(row, point):
    n = next(i+1 for i,s in enumerate(row["actions"]) if s["name"] == ("read" if point == "read" else "submit"))
    return dict(point=point, actions=digest(row["actions"][:n]), calls=digest(row["llm_calls"][:n]),
                search=digest(row["literature"]["search"]), read=digest(row["literature"]["read"]),
                submission=row.get("submission") if point != "read" else None,
                attempts=digest(row["attempts"][:2] if point == "trained" else []))


def acquire(base, public, case):
    root = base/case
    freeze(root, public, case)
    folder = root/"arms"/CELL/CELL
    views, stops = [], []
    complete, save = OfflineReplies.complete, Store.save

    def observe(provider, operation, context):
        if operation == actions.OP:
            views.append(deepcopy(context))
        return complete(provider, operation, context)

    class Stop(KeyboardInterrupt):
        pass

    def interrupt(db, state, row, event, **details):
        save(db, state, row, event, **details)
        if not row or row["iteration"] != 1 or case != "adaptive":
            return
        if ((event == "action_observed" and row["actions"][-1]["name"] == "read") or
                (event == "transition" and row["phase"] in ("CANDIDATE", "EVALUATION"))):
            raise Stop

    invoke(root, "run", CELL, "--baseline-only")
    require(checkpoint(folder)["calls"] == 0 and len(history(folder)) == 1, "baseline not isolated")
    with patch.object(OfflineReplies, "complete", observe), patch.object(Store, "save", interrupt):
        while True:
            try:
                invoke(root, "run", CELL, "--resume")
                break
            except Stop:
                point = STOPS[len(stops)]
                row = history(folder)[1]
                require(row["phase"] == dict(read="PROPOSAL", submitted="CANDIDATE", trained="EVALUATION")[point]
                        and len(row["attempts"]) == (2 if point == "trained" else 0)
                        and len(row["actions"]) == checkpoint(folder)["calls"] == len(views), "wrong resume boundary")
                stops.append(prefix(row, point))
                write(root/"stops.json", dump(stops))
    write(root/"views.json", dump(views))
    seal = invoke(root, "seal")
    invoke(root, "report", "--output", base/(case+"-report"))
    return seal


def replay_scores(folder, task, row):
    """Independently score the actual tensor envelope, never train during verification."""
    jobs = [(j["stage"], j["seed"]) for j in row["attempts"]]
    expected = [("verify", task.random_seeds[0])] if row["trials"] else []
    expected += [(stage, t["seed"]) for t in row["trials"] for stage in ("train", "evaluate")]
    expected += [("confirm", t["seed"]) for t in row["confirmation"]]
    require(jobs == expected and all(j["status"] == "OK" for j in row["attempts"]), "missing or duplicate job")
    for job in row["attempts"]:
        request = read(Path(job["directory"])/"request.json")
        if job["stage"] in ("train", "verify"):
            require("validation_path" not in request and "protocol" not in request, "future input in training")
        else:
            split = task.confirmation_path if job["stage"] == "confirm" else task.validation_path
            require(request["validation_path"] == split and "prefix_sha256" not in request, "ranking input drift")
    for i, trial in enumerate(row["trials"]):
        model = BPRMF(task.training_config)
        model.load_state_dict(weights(folder, row, trial), strict=True)
        model.eval()
        with torch.inference_mode():
            score = model_scores(model)
            require(measure(Path(task.validation_path), task.protocol, score)[0] == trial["metrics"], "Search drift")
            if row["confirmation"]:
                protocol = dict(task.protocol, validation_users=task.protocol["confirmation_users"])
                actual = measure(Path(task.confirmation_path), protocol, score)[0]
                require(row["confirmation"][i] == dict(seed=trial["seed"], metrics=actual), "Confirm drift")


def replay_views(folder, state, rows, views, off):
    expected = [step for row in rows for step in row.get("actions", [])]
    require([digest(v) for v in views] == [s["input"] for s in expected], "decision view drift")
    stream = iter(views)
    for row in rows[1:]:
        provider = OfflineReplies(dict(state, active=row["iteration"]))
        for i, step in enumerate(row["actions"]):
            view = next(stream)
            require(view["step"] == i+1 and view["remaining_budget"] == step["remaining"]
                    and view["tools"] == actions.menu(state, view, step["remaining"])
                    and sorted(view["tools"]) == step["available"] and sorted(actions.visible(view)) == step["visible"]
                    and not view["active_skills"] and "skills" not in view["tools"], "permission drift")
            if off:
                require(not {"search", "read"}.intersection(view["tools"]) and not {"method_evidence", "external_evidence",
                        "untrusted_hits", "read_status"}.intersection(view), "source exposure while off")
            decision = actions.validate(provider.complete(actions.OP, deepcopy(view)), view)
            require(digest(decision) == step["output"] and decision["name"] == step["name"]
                    and decision["evidence_ids"] == step["cited"] and step["bill"]["id"] == row["llm_calls"][i]["id"]
                    and step["requests"] == step["bytes"] == 0, "action or billing drift")
            if step["name"] not in ("abstain", "submit"):
                receipt = row.get("literature", {})[step["name"]] if step["name"] in ("search", "read") else step[step["name"]]
                require(receipt["sha256"] == digest(receipt["result"]) and receipt["seconds"] == step["seconds"]
                        and receipt["status"] == "OK" and receipt["requests"] == receipt["retries"] == 0, "tool receipt drift")
        operations = [actions.OP]*len(row["actions"])
        if row.get("submission"):
            require(decision["parameters"] == row["structured_proposal"], "decision not submitted")
            context = read(folder/row["experiment_id"]/f"reflection_context_{len(operations)}.json")
            require(context["outcome"]["promotion_status"] == row["promotion_status"] and
                    context["outcome"]["scores_by_seed"] == {str(t["seed"]):t["metrics"] for t in row["trials"]}
                    and provider.complete("reflect_enhanced", context) == row["structured_reflection"]
                    and len(row["structured_reflection"]["OBSERVED_FACT"]) > 1, "missing gate reflection")
            operations.append("reflect_enhanced")
        else:
            require(step["status"] == "ABSTAINED" and row["promotion_status"] == "SKIPPED"
                    and not row.get("change") and not row["attempts"] and not row["trials"], "invalid abstention")
        require(operations == [c["operation"] for c in row["llm_calls"]], "unexpected provider operation")


def check(base, public, case, seal):
    root = base/case
    folder = root/"arms"/CELL/CELL
    report = read(base/(case+"-report")/"development.json")
    require(dump(report) == dump(v15_report.development(root, seal)) and not report["pairs"], "development report drift")
    spec = read(root/"batch.json")
    task, study, cfg, _ = v15.resolve(spec, v15.TaskSpec(**spec["task"]), spec["cells"][0])
    state = checkpoint(folder)
    rows = history(folder)
    parent, trial, review = rows
    views = read(root/"views.json")
    require(spec["task"] == dict(read(public/"task.json"), max_iterations=2, distill_interval=3)
            and spec["commitment"] == read(public/"commitment.json") and spec["decision"] == policy(case)
            and study["comparison"]["decision"] == spec["decision"] and state["status"] == "COMPLETED"
            and state["campaign"]["actions"] == cfg.actions and state["campaign"]["retrieval"] == cfg.retrieval
            and state["campaign"].get("literature") == cfg.literature and state["campaign"]["skill_mode"] == "STATIC"
            and state["source_meter"]["requests"] == state["source_meter"]["bytes"] == 0, "study scope drift")
    replay_views(folder, state, rows, views, case == "off")
    for row in rows:
        replay_scores(folder, task, row)
    ledger = read(folder/"budget_ledger.json")
    calls = [dict(c, iteration=r["iteration"]) for r in rows for c in r.get("llm_calls", [])]
    require(calls == ledger["entries"] and campaign.accounting(rows) == ledger["totals"]
            and [c["id"] for c in calls] == list(range(1, state["calls"]+1))
            and all(c["model"] == "offline_reply" and c["status"] == "LOCAL" for c in calls)
            and state["calls"] <= task.llm_call_budget and isclose(sum(r["gpu_seconds"] for r in rows), state["seconds"]),
            "call or cost drift")
    history_step = review["actions"][0]
    prior, = history_step["memory"]["result"]
    trace = review["research_trace"]
    require(prior["id"] == trial["experiment_id"] and prior["decision"] == trial["promotion_status"]
            and prior["applicability"] == "SAME_SCOPE" and prior["evidence_id"] in history_step["delivered"]
            and views[-1]["retrieved_memory"]["experiments"] == [prior] and trace["cited_experiments"] == [prior["id"]]
            and trace["next_step"] == "ABSTAIN" and not review.get("submission")
            and trace["previous_sha256"] == digest(trial["research_trace"]), "missing cited prior trial")
    diag, = [s for s in trial["actions"] if s["name"] == "diagnose"]
    require(diag["diagnose"]["result"]["seeds"] == observations.summary(parent) and diag["status"] == "OK",
            "missing diagnostic")
    if case == "off":
        require(spec["corpus"] is None and "method_evidence" not in spec and not cfg.literature
                and all(not r.get("literature") and not r.get("source_link") for r in rows), "implicit source")
    else:
        kind = "positive" if case in PAIRED else "unsupported"
        require(spec["corpus"] == read(base/(kind+".json")) == note(TEXT[kind])
                and trial["literature"]["read"]["result"] == spec["corpus"]["payload"]["fragment"]
                and trial["literature"]["query"] == method_evidence.QUERY, "material drift")
    if case in PAIRED:
        ref, actual = [r["sampling_witnesses"]["42"] for r in (parent, trial)]
        gates = {g:v["status"] for g,v in trial["verification"].items()}
        require(trial["submission"] and trial["source_link"] and trial["method"]["exponent"] == 1.
                and ref["initial"] == actual["initial"] and ref["samples"] == actual["uniform"]
                and ref["samples"] != actual["samples"] and ref["final"] != actual["final"] and actual["changed"] > 0
                and trial["research_trace"]["expected_observation"] and len(trial["trials"]) == 1
                and trial["delta"] == trial["trials"][0]["metrics"][task.primary_metric] - parent["trials"][0]["metrics"][task.primary_metric]
                and trial["delta"] < task.min_delta and trial["promotion_status"] == "REJECTED"
                and gates == dict(G0="PASS", G1="PASS", G2="PASS", G3="FAIL", G4="NOT_VERIFIABLE")
                and not trial["confirmation"] and state["champion"] == 0, "missing intervention or natural rejection")
    else:
        require(not trial.get("submission") and not trial["trials"] and not trial["attempts"], "unjustified training")
    stops = [prefix(trial, p) for p in STOPS] if case == "adaptive" else []
    if stops:
        require(read(root/"stops.json") == stops, "resume prefix drift")
    common = {k:v for k,v in state["campaign"].items() if k not in ("comparison_hash", "replies_sha256")}
    first = deepcopy(views[0])
    first["remaining_budget"].pop("seconds")  # actual elapsed time, not the cap
    return dict(policy=spec["decision"], seal=seal, report=digest(report), scope=scope_of(task,state),
                protocol=state["protocol_hash"], baseline=digest(baseline(folder,parent)), snapshot=(spec["corpus"] or {}).get("sha256"),
                boundary=digest([common,first]), tools=sorted(first["tools"]), limits=ledger["limits"],
                actions=[[s["name"] for s in r["actions"]] for r in rows[1:]], views=digest(views),
                calls=ledger["totals"], seconds=state["seconds"], stops=stops, champion=state["champion"],
                trace=[r["research_trace"] for r in rows[1:]], training=len(trial["trials"]),
                measured=digest(baseline(folder,trial)) if trial["trials"] else None,
                decision=trial["promotion_status"], gates={g:v["status"] for g,v in trial["verification"].items()})


def evidence(base, public, seals):
    results = {case:check(base, public, case, seals[case]) for case in CASES}
    for field in ("scope", "baseline", "protocol", "limits"):
        require(len({digest(r[field]) for r in results.values()}) == 1, "shared fixture or budget drift")
    for field in ("boundary", "snapshot", "measured"):
        require(len({results[c][field] for c in PAIRED}) == 1, "incomparable policies")
    require(len({digest(results[c]["actions"]) for c in PAIRED}) == 3, "indistinguishable decisions")
    return dict(version=p20_decision.VERSION, scope=results["adaptive"]["scope"], baseline=results["adaptive"]["baseline"],
                comparable=list(PAIRED), cases=results)


def run(base, public):
    base = base.resolve()
    public_inputs(base, public)
    base.mkdir(parents=True, exist_ok=False)
    for kind in ("positive", "unsupported"):
        write(base/(kind+".json"), dump(note(TEXT[kind])))
    seals = {case:acquire(base, public, case) for case in CASES}
    result = evidence(base, public, seals)
    write(base/"evidence.json", dump(result))
    print("PASS", digest(read(base/"evidence.json")))


def verify(base: Path, pin: str):
    base = base.resolve()
    expected = read(base/"evidence.json")
    require(digest(expected) == pin and set(expected["cases"]) == set(CASES), "evidence drift")
    seals = {c:expected["cases"][c]["seal"] for c in CASES}
    # Authenticate the batch before dereferencing any paths inside it.
    for case, seal in seals.items():
        receipt = read(base/case/"sealed.json")
        require(digest(receipt) == seal and digest(read(base/case/"batch.json")) == receipt["batch"],
                "untrusted seal or batch")
    public = Path(read(base/"adaptive"/"batch.json")["task"]["dataset_path"]).parent
    public_inputs(base, public)
    actual = evidence(base, public, seals)
    require(digest(actual) == pin, "chain evidence mismatch")
    return actual


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--public", type=Path)
    mode.add_argument("--verify", metavar="PIN")
    args = parser.parse_args()
    with patch.object(socket.socket, "connect", side_effect=AssertionError("network denied")), \
         patch.object(source_http, "https", side_effect=AssertionError("source network denied")):
        if args.verify is not None:
            verify(args.root, args.verify)
            print("verified", args.verify)
        else:
            run(args.root, args.public)
