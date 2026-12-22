"""P18. One approved source, one interpretable sampling rule and a bounded decision."""
import json
import re
from pathlib import Path

from . import literature, paper_evidence, sampling, sources
from .schemas import fingerprint, require
from .skills import digest

VERSION = "sampler-evidence-v1"
GAP = "Which frequency weighting rule applies to unseen negatives in pairwise ranking"
QUERY = dict(query="negative sampling",source=sources.NOTE,limit=1,purpose=GAP)
CONDITION = "Implicit pairwise ranking with a training-only catalog and unseen negatives."
CHOICES = ["P7 training prefixes", "BPR dot product", "Adam", "paired seeds", "Search top 10"]
LIMIT = "Only the weighting rule is tested locally. Tail ranking may deteriorate."
RULE = re.compile(r"For implicit pairwise ranking, sample unseen negatives with probability proportional "
                  r"to \(training frequency \+ 1\)\^(-1|0\.5|1)\.")


def approve(snapshot, pin, live):
    data = sources.open_snapshot(snapshot)
    require(pin==snapshot["sha256"] and data["origin"]==("live" if live else "fixture"),
            "unapproved method snapshot")
    src = "europepmc" if live else sources.NOTE
    require(all(d["source"]==src and d["credit"] and d["rights"] in (
        ("cc by","cc by 3.0","cc by 4.0","cc0","metadata_only") if live else ("local_fixture",))
                for d in data["documents"]), "unapproved method source")
    item = data["fragment"]
    if item and item["status"]=="AVAILABLE":
        require(set(item)=={"source_id","identifier","source","title","credit","version","content_version",
                            "kind","start","count","rights","text","truncated","sha256","status",
                            "evidence_id","fetched_at","trust"} and type(item["truncated"]) is bool
                and re.fullmatch("[a-f0-9]{64}",item["content_version"])
                and item["kind"]=="body" and (re.fullmatch(
                    r"https?://creativecommons\.org/(licenses/by/[34]\.0|publicdomain/zero/1\.0)/?",item["rights"])
                    if live else item["rights"]=="local_fixture" and item["fetched_at"] is None
                    and item["content_version"]==item["version"]
                    and (item["truncated"] or item["sha256"]==item["version"])),
                "invalid method excerpt or rights")
    return src


def script():
    # No source, selection, citation, exponent or proposal is preloaded into these actions.
    return dict(actions=[dict(policy=VERSION) for _ in range(6)],
                reflect_enhanced=dict(OBSERVED_FACT=["EV:champion"],
                    INTERPRETATION="Only the paired development gates determine promotion.",
                    HYPOTHESIS="Sampling may change exposure to popular negatives.",
                    INCONCLUSIVE="This trial does not establish generalization."))


def diagnostic(view):
    return next((eid for eid,obs in view["action_evidence"].items()
                 if obs["tool"]=="diagnose" and obs["status"]=="OK"
                 and obs["value"]["experiment"]==view["champion_summary"]["experiment_id"]),None)


def interpret(view):
    items = view.get("external_evidence",[])
    if len(items)!=1 or view.get("read_status")!="OK":
        return None,"No readable authorized method excerpt"
    item, = items
    if item["status"]!="AVAILABLE" or item["kind"]!="body" or item["truncated"]:
        return None,"Incomplete or truncated method evidence"
    match = RULE.fullmatch(item["text"])
    if not match:
        reason = ("Dynamic model scores are outside the sampler contract" if "model scores" in item["text"]
                  else "Missing or ambiguous training frequency rule")
        return None,reason
    exponent = float(match[1])
    change = dict(file=sampling.FILE,variable=sampling.VARIABLE,value=exponent)
    if change not in view["legal_changes"]:
        return None,"No new legal change for this parent"
    return change,None


def validate(view, proposal):
    if view.get("method_evidence") == paper_evidence.VERSION:
        return paper_evidence.validate(view, proposal)
    change,reason = interpret(view)
    h = proposal["hypothesis"]
    require(view["method_evidence"]==VERSION and change and proposal["change"]==change,
            reason or "unsupported intervention")
    item, = view["external_evidence"]
    require(h.get("external_claim")==item["text"] and diagnostic(view) in h["evidence_ids"]
            and item["evidence_id"] in h["evidence_ids"] and "EV:champion" in h["evidence_ids"],
            "missing local diagnosis or unsupported source claim")


def decide(view):
    """Offline provider policy. Branch only on delivered observations and current capabilities."""
    def act(name,purpose,args=None,ids=None):
        return dict(name=name,purpose=purpose,parameters=args or {},evidence_ids=ids or ["EV:champion"])

    if view["step"]==1:
        return act("diagnose","Inspect the parent sampling and subgroup measurements",dict(id="EV:champion"))
    local = diagnostic(view)
    if not local:
        return act("abstain","No valid local sampling diagnosis")
    if "untrusted_hits" not in view:
        return act("search",GAP,{k:v for k,v in QUERY.items() if k!="purpose"},[local])
    if not view["untrusted_hits"]:
        return act("abstain","No matching source was delivered",ids=[local])
    if "read_status" not in view:
        hit = view["untrusted_hits"][0]
        return act("read","Check the selected weighting rule and conditions",
                   dict(source_id=hit["source_id"],kind="body",start=1,count=1),[local])
    change,reason = interpret(view)
    if reason:
        return act("abstain",reason,ids=[local,view["last_observation"]["evidence_id"]]
                   if view["last_observation"].get("evidence_id") else [local])
    item, = view["external_evidence"]
    ids = ["EV:champion",local,item["evidence_id"]]
    value = change["value"]
    h = dict(evidence_ids=ids,external_claim=item["text"],assumptions=[CONDITION],
        observation="Parent Search and sampled training frequencies are available by seed.",
        suspected_mechanism="Altering popular negative exposure could change tail ranking.",
        target_component=sampling.VARIABLE,proposed_intervention=f"Set the training frequency exponent to {value}.",
        alternative_explanations=["Variation between training seeds."],
        predicted_outcomes=["Mean sampled frequency changes and Search NDCG improves."],
        falsification_conditions=["No improvement on paired Search NDCG."],uncertainty=LIMIT)
    plan = dict(primary_metric="NDCG@10",secondary_metrics=["Recall@10","Hit@10"],
        controlled_variables=CHOICES,diagnostic_targets=["sampled frequency","tail recall"],
        success_criteria="Pass all frozen gates.",failure_criteria="Insufficient paired improvement.",
        estimated_cost="One candidate with at most three CPU training runs.")
    novelty = dict(related_experiment_ids=[],difference_from_prior_attempts="One new weighting exponent.",
                   justification="Isolate sampling while retaining the scorer.")
    return act("submit","Test the supported negative weighting rule",
               dict(status="PROPOSED",change=change,hypothesis=h,experiment_plan=plan,novelty_check=novelty),ids)


def verify(folder,row,spec):
    """At seal and report time, re-derive permitted results from the frozen corpus, never the network."""
    config = spec["method_evidence"]
    papers = config["version"] == paper_evidence.VERSION
    require((papers or config["version"] == VERSION) and config["mode"] in ("snapshot", "replay"),
            "invalid method version or mode")
    if papers:
        require(not row.get("actions") or row.get("method_evidence") == paper_evidence.VERSION,
                "method version drift")
    if papers and "runtime" in spec:
        from .live_protocol import approve_papers
        require(spec["runtime"]["live"] is spec["live"], "paper transport drift")
        src = approve_papers(spec["runtime"], spec["corpus"], config["pin"])
    else:
        authorize = paper_evidence.approve if papers else approve
        src = authorize(spec["corpus"], config["pin"], spec["live"])
    tool = sources.SourceTool(dict(version=sources.VERSION,mode=config["mode"],sources=[src],
                                   snapshot=spec["corpus"]))
    ledger = row.get("literature",{})
    if ledger:
        require(ledger["mode"]==config["mode"],"source mode drift")
        if papers:
            require(ledger["origin"] == tool.data["origin"] and ledger["snapshot_sha256"] == config["pin"],
                    "paper origin or authorization drift")
            require(all(ledger[k]["requests"] == ledger[k]["bytes"] == ledger[k]["retries"] == 0
                        for k in ("search", "read") if k in ledger), "unexpected paper network access")
        for key in ("search","read"):
            step = ledger.get(key)
            if step and step["status"]=="OK":
                require(step["sha256"]==digest(step["result"]) and step["requests"]==0
                        and step["request"]==ledger["query" if key=="search" else "selection"],
                        "frozen receipt integrity")
    if "search" in ledger and ledger["search"]["status"]=="OK":
        hits = tool.search(ledger["query"])
        require(ledger["search"]["result"]==dict(hits=hits,documents=tool.docs),"search projection drift")
    if "read" in ledger and ledger["read"]["status"]=="OK":
        item = tool.read(ledger["selection"])
        require(item==ledger["read"]["result"] and ledger["snapshot_sha256"]==config["pin"],
                "source replay drift")
    if not row.get("submission"):
        require(not row["attempts"] and not row["trials"] and not row.get("source_link"),
                "unsubmitted candidate trained")
        if row.get("actions") and row["actions"][-1]["status"]=="ABSTAINED":
            path = folder/row["experiment_id"]/"research_context_actions.json"
            require(fingerprint(path)==row["research_contexts"][-1]["sha256"]
                    and digest(json.loads(path.read_bytes()))==row["actions"][-1]["input"],
                    "abstention context drift")
            if papers:
                paper_evidence.check_view(json.loads(path.read_bytes()), row, tool.config)
        return
    from .actions import seal
    require(row["submission"]==seal(row) and row.get("source_link"),"unbound method proposal")
    literature.verify(row,folder)
    path = folder/row["experiment_id"]/"research_context_actions.json"
    require(fingerprint(path)==row["research_contexts"][-1]["sha256"],"proposal context drift")
    view = json.loads(path.read_bytes())
    require(view["method_evidence"] == config["version"], "method evidence version drift")
    validate(view,row["structured_proposal"])
    require(row["actions"][-1]["status"]=="SUBMITTED" and
            any(s.get("name")=="read" and view["external_evidence"][0]["evidence_id"] in s.get("delivered",[])
                for s in row["actions"][:-1]),"missing excerpt delivery")
    require(row["actions"][-1]["input"]==digest(view) and
            row["actions"][-1]["cited"]==row["structured_proposal"]["hypothesis"]["evidence_ids"]
            and row["change"]==row["structured_proposal"]["change"],"method attribution drift")


def report(row):
    ledger = row.get("literature",{})
    item = ledger.get("read",{}).get("result",{})
    actions = row.get("actions",[])
    costs = [ledger[k] for k in ("search","read") if k in ledger]
    result = dict(experiment=row["experiment_id"],snapshot=ledger.get("snapshot_sha256"),
        origin=ledger.get("origin"),mode=ledger.get("mode"),decision=row["promotion_status"],
        location={k:item[k] for k in ("source","identifier","source_id","kind","credit","version",
             "content_version","rights","start","count","truncated","sha256","evidence_id") if k in item},
        lookup=dict(requests=sum(x["requests"] for x in costs),bytes=sum(x["bytes"] for x in costs),
                    seconds=sum(x["seconds"] for x in costs),retries=sum(x["retries"] for x in costs)),
        terminal=actions[-1]["status"] if actions else None,
        known_api_usd=sum(c["estimated_usd"] for c in row.get("llm_calls",[]) if c.get("estimated_usd") is not None),
        missing_prices=sum(c.get("estimated_usd") is None for c in row.get("llm_calls",[])))
    papers = row.get("method_evidence") == paper_evidence.VERSION
    if papers:
        result.pop("known_api_usd")
        result.pop("missing_prices")
        result["version"] = paper_evidence.VERSION
    if result["terminal"]=="ABSTAINED":
        result["gap"] = row["reason"] if ledger.get("origin")=="fixture" else "No supported proposal"
    if row.get("source_link"):
        if papers:
            link = row["source_link"]
            result.update(claim=link["claim"], mapping=link["mapping"], permissions=link["permissions"],
                          review_pin=link["review_pin"], receipts_sha256=link["receipts_sha256"])
            result["location"].update(link["location"])
        else:
            result.update(claim="Weight unseen training negatives by a power of smoothed training frequency.",
                supported_exponent=row["change"]["value"],conditions=CONDITION,local_choices=CHOICES,
                interpretation="Test whether changing exposure improves paired Search ranking.",limitation=LIMIT)
        result.update(hypothesis_sha256=row["source_link"]["hypothesis"],
            citations=actions[-1]["cited"],change=row["change"],method_sha256=row.get("method_sha256"),
            training=[dict(seed=j["seed"],receipt=fingerprint(Path(j["directory"])/"receipt.json"),
                output=j.get("output_sha256"),
                weights=j.get("weights_sha256"),status=j["status"]) for j in row["attempts"] if j["stage"]=="train"],
            search=[dict(seed=t["seed"],metrics=t["metrics"]) for t in row["trials"]],
            gates={k:v["status"] for k,v in row["verification"].items()})
    return result
