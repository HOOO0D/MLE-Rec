"""Repeatable, offline P15 audit of R2. Only --run starts new experiments."""
from argparse import ArgumentParser, Namespace
from collections import Counter
from contextlib import closing
from functools import cached_property
import json
from pathlib import Path
import re
import sqlite3
from statistics import fmean
import subprocess
import sys
from tempfile import TemporaryDirectory

from acceptance.p15_collect import ROOT, collect
from acceptance.p14_rc import MANIFEST, candidate
from mle_rec import actions, scoring, sources, study, study_runner as runner, v15
from mle_rec.memory import scope_of
from mle_rec.p7_integrity import baseline
from mle_rec.schemas import TaskSpec, dump, fingerprint, require
from mle_rec.skills import digest
from mle_rec.study_runner import read

MATRIX = ROOT/"docs/p15/matrix-v1.json"
CELL = "Integration_17"
# Fixed paths only. No traversal of private directories, no result file imports.
FILES = ("chain/interrupt.json", "chain/views.json", "chain/seal.txt",
         "controls/commands.json", "controls/verified.json", "skill/summary.json",
         "skill/knowledge.sqlite3", "skill/p12dev/harness.sqlite3", "skill/p12follow/harness.sqlite3",
         *(f"{base}/{name}" for base in ("chain", "controls")
           for name in ("batch/sealed.json", "batch/baseline.json", "report/development.json")))


def pin(base):
    evidence = {}
    for name in FILES:
        path = base/name
        require(path.resolve() == path.absolute(), "linked audit input")
        evidence[name] = fingerprint(path)
    return digest(dict(files=evidence, matrix=fingerprint(MATRIX), rc=fingerprint(ROOT/MANIFEST),
                       scripts={name:fingerprint(ROOT/"acceptance"/name)
                                for name in ("p15_collect.py","p15_audit.py","p12_skills.py")}))


def verify_pin(base, expected):
    require(re.fullmatch("[0-9a-f]{64}", expected) and pin(base)==expected,
            "pinned evidence mismatch")


def query(path, sql, params=()):
    if not path.is_file():
        raise FileNotFoundError(path.name)
    with closing(sqlite3.connect(path.resolve().as_uri()+"?mode=ro", uri=True)) as db:
        return db.execute(sql, params).fetchall()


def history(folder):
    return [json.loads(r) for r, in query(folder/"harness.sqlite3",
            "SELECT record FROM experiments ORDER BY iteration")]


def refusal(fn, message):
    try:
        fn()
    except ValueError as exc:
        require(str(exc)==message, "unexpected rejection: "+str(exc))
        return message
    raise ValueError("expected rejection: "+message)


def check_commands(log):
    expected = [
        ("p7_final.py","--vault",1,"unsealed"),
        ("study_runner.py","run",1,"batch sealed"),
        ("study_runner.py","final",2,"independent p7_final.py"),
        ("study_runner.py","report",2,"development report only"),
        *(("p7_final.py","--vault",1,reason) for reason in
          ("seal mismatch","unbound labels","already reserved","already reserved"))]
    require([(r["entry"],r["command"],r["exit"],r["expected"]) for r in log if r["exit"] or r["expected"]]
            ==expected, "wrong refusal or unexpected failure")
    require([(r["entry"],r["command"]) for r in log if not r["exit"]]==
            [("study_runner.py",cmd) for cmd in ["--help","freeze",*(["run"]*5),"seal","report"]]
            +[("p7_final.py","--vault")], "incomplete CLI exercise")


def check_resume(before, rows, state):
    require(before==dict(active=2, calls=8, completed=digest(rows[:2]),
                         steps=digest(rows[2]["actions"][:3]), bills=digest(rows[2]["llm_calls"][:3])),
            "interrupted prefix changed")
    require(state["interventions"]==[dict(action="resume",iteration=2)]
            and state["status"]=="COMPLETED" and state["calls"]==16 and len(rows)==4,
            "resume accounting mismatch")
    for r,count in zip(rows[1:], (5,5,6), strict=True):
        require(len(r["llm_calls"])==count and r["submission"] and r["trials"]
                and [a["name"] for a in r["actions"]]==["memory","search","read","submit"],
                "missing or duplicate action")


def check_promotion(rows, replies):
    r = rows[2]
    expected = dict(file=scoring.MODEL, variable="INIT_STD", value=.03)
    require(r["change"]==expected==r["structured_proposal"]["change"]
            ==replies[1]["actions"][-1]["parameters"]["change"]
            and r["numeric_settings"][scoring.MODEL]["INIT_STD"]==.03
            and r["parent_iteration"]==0 and rows[3]["parent_iteration"]==2
            and r["promotion_status"]=="PROMOTED" and r["score_spec"]==rows[0]["score_spec"]
            and all(r["verification"][g]["status"]=="PASS" for g in ("G0","G1","G2","G3","G4"))
            and all([t["seed"] for t in r[k]]==[42,43,44] for k in ("trials","confirmation")),
            "promotion attribution mismatch")


def check_skill(base):
    summary = read(base/"summary.json")
    sid,version,content = summary["candidate"]
    key = summary["study"]
    require(re.fullmatch("[a-f0-9]{16}",key), "invalid study id")
    folder = base/"studies"/key
    report = read(folder/"report.json")
    db = base/"knowledge.sqlite3"
    saved, = query(db,"SELECT report FROM studies WHERE id=?",(key,))
    events = [s for s, in query(db,"SELECT status FROM skill_events WHERE id=? ORDER BY rowid",(sid,))]
    rows = history(base/"p12dev")
    state, = query(base/"p12follow/harness.sqlite3","SELECT state FROM campaign")
    require(json.loads(saved[0])==report and report["content_hash"]==content
            ==digest(rows[-1]["learned_output"]["method"]) and report["skill_id"]==sid
            and report["version"]==version and report["provider"]=="mock"
            and events==summary["lifecycle"]==["PROPOSED","CANDIDATE","DEPRECATED"]
            and json.loads(state[0])["skill_snapshot"]==summary["follow_snapshot"]==[],
            "skill lifecycle mismatch")
    seeds = report["seeds"]
    require(report["held_out_seeds"] and seeds==[103,104]
            and set(seeds).isdisjoint(rows[0]["random_seeds"])
            and len(set(report["evidence"]))>=2
            and set(report["evidence"])<={r["experiment_id"] for r in rows[1:]}, "skill evidence drift")
    arms = report["arms"]
    for name in ("A","B"):
        campaign = "v"+key+name
        dest = folder/name/campaign
        trials = history(dest)
        spec = json.loads(query(dest/"harness.sqlite3","SELECT spec FROM campaign")[0][0])
        measured = study.metrics(trials,TaskSpec(**spec))
        arm = arms[name]
        require(len(trials)==4 and arm["campaign"]==campaign
                and all(arm[k]==v for k,v in measured.items())
                and arm["baseline"]==trials[0]["primary_metric"]
                and arm["experiments"]==[r["experiment_id"] for r in trials[1:]]
                and all(r["random_seeds"]==seeds and r["phase"]=="COMPLETED" for r in trials)
                and all(r["skills_used"]==([[sid,version]] if name=="B" else []) for r in trials[1:]),
                "independent validation mismatch")
    require(summary["arms"]==arms and arms["A"]["baseline"]==arms["B"]["baseline"]
            and not study.passes(arms["A"],arms["B"])
            and summary["decision"]==report["decision"]=="REJECTED", "skill outcome mismatch")
    return dict(route="scripted scalar Campaign", lifecycle=events, seeds=seeds, rounds_per_arm=3)


def check_report(report, seal, folders):
    require(report["seal"]==digest(seal) and report["batch"]==seal["batch"] and not report["live"]
            and sorted(c["campaign"] for c in report["campaigns"])==sorted(folders), "report binding")
    for c in report["campaigns"]:
        folder = folders[c["campaign"]]
        rows = history(folder)
        ledger = read(folder/"budget_ledger.json")
        incumbent = None
        for point,r in zip(c["trajectory"],rows,strict=True):
            if r["promotion_status"] in ("BASELINE","PROMOTED"):
                incumbent = r
            prefix = rows[:r["iteration"]+1]
            require(point["cost"]["llm_calls"]==sum(len(x.get("llm_calls",[])) for x in prefix)
                    and point["cost"]["device_seconds"]==sum(x["gpu_seconds"] for x in prefix)
                    and point["round"]==r["iteration"] and point["decision"]==r["promotion_status"]
                    and point["search"]==incumbent["primary_metric"]
                    and point["confirm"]==fmean(t["metrics"]["NDCG@10"] for t in incumbent["confirmation"]),
                    "incorrect trajectory")
        calls = [v for r in rows for v in r.get("llm_calls",[])]
        total = c["total"]
        require(c["final_test"] is None and c["final_seconds"] is None and c["total_usd"] is None
                and total["llm_calls"]==len(calls)==len(ledger["entries"])
                and total["training_runs"]==sum(a["stage"]=="train" for r in rows for a in r["attempts"])
                and total["device_seconds"]==sum(r["gpu_seconds"] for r in rows)
                and abs(total["device_seconds"]-ledger["device_seconds"])<1e-5
                and all(total[k]==sum(v[k] for v in calls) for k in ("input_tokens","output_tokens"))
                and total["api_usd"]==sum(v["estimated_usd"] for v in calls)
                and c["gates"]=={g:dict(Counter(r["verification"][g]["status"] for r in rows[1:]))
                                 for g in ("G0","G1","G2","G3","G4")}, "invalid costs or gates")


class Audit:
    def __init__(self, root):
        self.root = root
        self.chain = root/"chain"
        self.control = root/"controls"
        self.folder = self.chain/"batch/arms"/CELL/CELL

    @cached_property
    def main(self):
        seal = (self.chain/"seal.txt").read_text(encoding="ascii")
        spec, task, receipt = v15.sealed(self.chain/"batch", seal)
        require(not spec["live"] and task.dataset_name=="synthetic" and set(receipt["winners"])=={CELL},
                "wrong audit fixture")
        return spec, task, receipt

    @cached_property
    def controls(self):
        verified = read(self.control/"verified.json")
        spec, task, receipt = v15.sealed(self.control/"batch",verified["seal"])
        require(not spec["live"] and task.dataset_name=="synthetic"
                and verified["cells"]==[c["id"] for c in spec["cells"]]
                and set(verified["cells"])=={"Agent_17","Memory_17","Random_17","Generated_17"}
                and verified["report"]==fingerprint(self.control/"report/development.json"),
                "control binding")
        return receipt

    @cached_property
    def rows(self):
        rows = history(self.folder)
        require(digest(rows)==self.main[2]["winners"][CELL]["history"], "history mismatch")
        return rows

    @cached_property
    def state(self):
        state = runner.checkpoint(self.folder)
        require(digest(state)==self.main[2]["winners"][CELL]["state"], "state mismatch")
        return state

    def base(self):
        ref = self.control/"original/reference"
        row, = history(ref)
        stamp = baseline(ref,row)
        require(self.controls and self.main and stamp==read(self.chain/"batch/baseline.json")
                ==read(self.control/"batch/baseline.json") and digest(stamp)==read(self.control/"verified.json")["baseline"]
                and all([t["seed"] for t in stamp[k]]==[42,43,44] for k in ("search","confirm")),
                "unpaired reference")
        return dict(reference=digest(stamp), seeds=[42,43,44], cells=5)

    def init(self):
        check_promotion(self.rows, self.state["replies"])
        return dict(origin="offline_reply", iteration=2, change=self.rows[2]["change"],
                    gates="G0-G4", score_inherited=True)

    def score(self):
        row = self.rows[1]
        witness = row["score_witnesses"]["42"]
        require(row["change"]["file"]==scoring.FILE and row["score_spec"]==row["change"]["value"]
                and row["score_spec"]!=scoring.DOT and scoring.sha(row["score_spec"])==row["score_sha256"]
                and witness["train"]==witness["evaluate"] and row["trials"]
                and row["verification"]["G3"]["status"]=="FAIL" and row["promotion_status"]=="REJECTED"
                and self.rows[2]["parent_iteration"]==0, "missing score evidence")
        return dict(score=row["score_sha256"], witness=witness["train"], decision=row["promotion_status"])

    def observe(self):
        views = read(self.chain/"views.json")
        steps = [a for r in self.rows[1:] for a in r["actions"]]
        require(len(views)==12 and [v["input"] for v in views]==[a["input"] for a in steps]
                and "diagnose" in steps[0]["available"] and not any(v["diagnostics"] for v in views)
                and not self.main[1].collect_diagnostics, "diagnostic evidence changed")
        measurements = actions.local_tool(None,None,self.rows[0],{},"diagnose",{})
        require(not measurements, "reassess diagnostic availability")
        return dict(provider_views=len(views), diagnostic_fields=0, parent_measurements=len(measurements))

    def training_probe(self, var):
        t = self.main[1]
        change = dict(file=scoring.MODEL,variable=var,value=.01)
        settings = self.rows[0]["numeric_settings"][scoring.MODEL]
        reason = refusal(lambda: scoring.change_for(change,settings,scoring.DOT,t.training_config),
                         "forbidden BPR change")
        require(t.allowed_modifications=={scoring.MODEL:["DIM","INIT_STD"]}, "reassess numeric policy")
        return dict(probe=var, parser=reason, fixed=t.allowed_modifications[scoring.MODEL])

    def regularize(self):
        return self.training_probe("L2_REG")

    def sample(self):
        return self.training_probe("NEGATIVE_SAMPLING_EXPONENT")

    def literature(self):
        from acceptance.p11_sources import READ
        spec, task, _ = self.main
        corpus = spec["corpus"]
        data = sources.open_snapshot(corpus)
        fragment = data["fragment"]
        for row in self.rows[1:]:
            link = row["source_link"]
            submit = row["actions"][-1]
            require(link["evidence_id"]==fragment["evidence_id"] and link["evidence_id"] in submit["cited"]
                    and link["evidence_id"] in submit["visible"] and link["snapshot"]==corpus["sha256"]
                    and link["change"]==digest(row["change"]) and link["experiment"]==row["experiment_id"]
                    and row["trials"], "unbound source")
        # Counterfactual at reply construction only. No second candidate is trained.
        text = "No recommendation method is described here."
        other = sources.fragment(data["documents"][0],READ,[text],digest(text),fragment["rights"])
        payload = dict(data,fragment=other)
        changed = v15.replies_for(task,spec["groups"]["Integration"],dict(payload=payload,sha256=digest(payload)))
        plans = [x["actions"][-1]["parameters"] for x in changed]
        require(all(p["hypothesis"]["external_claim"]==text and p["change"]==r["structured_proposal"]["change"]
                    for p,r in zip(plans,self.rows[1:],strict=True)), "reassess fixture grounding")
        return dict(linked=3, changed_claims=3, changed_scripted_edits=0, origin=data["origin"])

    def history(self):
        first, second = self.rows[1:3]
        eid = first["experiment_id"]
        failures = query(self.folder.parent/"knowledge.sqlite3",
                         "SELECT kind FROM failures WHERE episode=?",(eid,))
        item, = second["actions"][0]["memory"]["result"]
        submit = second["actions"][-1]
        require(failures and item["id"]==eid and item["decision"]==first["promotion_status"]=="REJECTED"
                and second["retrievals"][0]["provided"]==[eid] and item["evidence_id"] in submit["visible"],
                "failure not delivered")
        return dict(previous=eid, visible=True, cited=item["evidence_id"] in submit["cited"])

    def skill(self):
        return check_skill(self.root/"skill")

    def bootstrap(self):
        spec,task,_ = self.main
        original,_,_,_ = v15.resolve(spec,task,spec["cells"][0])
        require(scope_of(original,self.state)!=scope_of(task,self.state) and spec["study_boundary"]==3
                and self.rows[-1]["skill_event"]==dict(triggers=["LEARNED_V1","abstain"],versions=[]),
                "reassess skill boundary")
        public = self.chain/"public"
        with TemporaryDirectory() as tmp:
            args = Namespace(task=public/"task.json",commitment=public/"commitment.json",
                             root=Path(tmp)/"probe",seeds=[17],wall=900,scripted=True,live=False,
                             vault=None,variants=None,corpus=None,encoder=None,snapshot=None,skill_sha256=None)
            reasons = []
            for arm,n,msg in (("Integration",4,"scripted fixture supports up to three rounds"),
                              ("Evolve",3,"evolution requires a live study with a post-validation round"),
                              ("Validated",1,"independently pinned validated skill required")):
                args.groups,args.rounds = [arm],n
                reasons.append(refusal(lambda:v15.freeze_batch(args),msg))
                require(not args.root.exists(), "unexpected probe batch")
        return dict(scripted_limits=reasons, same_scope=False, synthesized=0)

    def reservation(self):
        with TemporaryDirectory() as tmp:
            base = Path(tmp)
            marker = base/"study_reservation.json"
            marker.write_text(dump(dict(id="test",version=1,start=1)),encoding="ascii")
            # Probe only the reservation guard, without launching a study or a provider.
            result = runner.validate_boundary(base,base/"absent",None,None,None,None)
            require(result is None and list(base.iterdir())==[marker], "reservation behavior changed")
        return dict(probe="marker only", result_written=False, explicit_pause=False)

    def resume(self):
        check_resume(read(self.chain/"interrupt.json"),self.rows,self.state)
        return dict(interrupt="round 2 after read", calls_before=8, calls_after=16, submissions=3)

    def off(self):
        folder = self.control/"batch/arms/Agent_17/Agent_17"
        rows = history(folder)
        require(digest(rows)==self.controls["winners"]["Agent_17"]["history"], "off history drift")
        _,r = rows
        require(r["injection"]["legal_changes"] and not r["injection"]["skills"]
                and not r["injection"]["recent"] and not r["injection"]["retrieved"]
                and not any(r.get(k) for k in ("literature","actions","skill_event"))
                and r["retrievals"] and all(t["mode"]=="off" and not t["provided"] for t in r["retrievals"])
                and [c["operation"] for c in r["llm_calls"]]==["plan_enhanced","reflect_enhanced"],
                "off arm leak")
        return dict(mode="off", local_calls=2, tools=0)

    def seal(self):
        log = read(self.control/"commands.json")
        check_commands(log)
        seal = self.controls
        require((self.control/"batch/final.reserved").read_text(encoding="ascii")==digest(seal)
                and len(seal["winners"])==4, "bad reservation")
        return dict(commands=len(log), expected_rejections=8, seal=digest(seal))

    def report(self):
        for base,seal in ((self.chain,self.main[2]),(self.control,self.controls)):
            report = read(base/"report/development.json")
            check_report(report,seal,{name:base/"batch/arms"/name/name for name in seal["winners"]})
            require((not report["pairs"] if base==self.chain else
                     len(report["pairs"])==3 and all(p["paired_seeds"]==[17] and p["n"]==1
                     and p["ci95"] is None for p in report["pairs"])), "incorrect sample unit")
        return dict(campaigns=5,paired_campaign_seeds=[17], final_results_imported=False)

    def sources_live(self):
        origin = sources.open_snapshot(self.main[0]["corpus"])["origin"]
        require(origin=="fixture", "not offline")
        return dict(origin=origin)

    def model_live(self):
        require(self.main[0]["provider"]==dict(model="scripted-development")
                and all(c["status"]=="LOCAL" for r in self.rows[1:] for c in r["llm_calls"]),
                "unexpected provider")
        return dict(provider="offline_reply")


# These probes assert the exact R2 limitation. Changed behavior must be reviewed,
# not silently counted as either a pass or an expected rejection.
LIMITS = {"observe":"NOT_CONNECTED", "regularize":"UNSUPPORTED", "sample":"UNSUPPORTED",
          "literature":"NOT_CONNECTED", "bootstrap":"NOT_CONNECTED", "reservation":"NOT_CONNECTED",
          "sources-live":"NOT_RUN", "model-live":"NOT_RUN", "seal":"EXPECTED_REJECTION"}


def assess(check):
    try:
        return check()
    except FileNotFoundError as exc:
        return "MISSING_EVIDENCE", str(exc)
    except (ValueError, KeyError, IndexError, TypeError, AttributeError, sqlite3.DatabaseError) as exc:
        return "INVALID_EVIDENCE", str(exc)
    except (subprocess.SubprocessError, OSError, RuntimeError) as exc:
        return "EXECUTION_FAILED", str(exc)


def run_checks(base, matrix, only=None):
    audit = Audit(base)
    tasks = matrix["tasks"]
    ids = [t["id"] for t in tasks]
    known = {k.replace("_","-") for k,v in vars(Audit).items()
             if callable(v) and not k.startswith("_") and k!="training_probe"}
    require(matrix["version"]=="p15-v1" and len(ids)==len(known) and set(ids)==known,
            "task registry mismatch")
    require(only is None or only in ids, "unknown task")
    results = {}
    for name in ids:
        if only and name!=only:
            continue
        probe = getattr(audit,name.replace("-","_"))
        outcome = LIMITS.get(name,"VERIFIED")
        state,facts = assess(lambda:(outcome,probe()))
        verdict = ("BLOCKED" if state!=outcome else "CONDITIONAL" if state=="NOT_RUN"
                   else "BLOCKED" if state in ("NOT_CONNECTED","UNSUPPORTED") else "PASS")
        results[name] = dict(status=verdict, finding=state, evidence=facts)
    return results


def audit_batch(base, expected=None, only=None):
    matrix = read(MATRIX)
    require(read(ROOT/MANIFEST)==candidate(), "not the P14 R2 working tree")
    if expected is not None:
        verify_pin(base, expected)
    stamp = pin(base)
    results = run_checks(base,matrix,only)
    verify_pin(base,stamp)
    errors = [k for k,item in results.items() if item["finding"] in
              ("MISSING_EVIDENCE","INVALID_EVIDENCE","EXECUTION_FAILED")]
    return dict(version=matrix["version"], candidate=fingerprint(ROOT/MANIFEST),
                matrix=fingerprint(MATRIX), pin=stamp, root=base.name,
                checker="FAIL" if errors else "PASS", errors=errors, tasks=results)


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--root",type=Path,required=True)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--run",action="store_true",help="collect in a NEW root and audit")
    mode.add_argument("--record",action="store_true",help="first audit of a freshly collected root")
    mode.add_argument("--pin",help="verify against the original independently retained audit pin")
    parser.add_argument("--task",help="single matrix ID on replay")
    args = parser.parse_args()
    base = args.root.resolve()
    if args.task and args.pin is None:
        parser.error("--task requires --pin")
    if args.pin is None and (base/"audit.json").exists():
        parser.error("already recorded, use --pin")

    def execute():
        if args.run:
            require(read(ROOT/MANIFEST)==candidate(),"R2 drift before collection")
            collect(base)
        record = audit_batch(base,args.pin,args.task)
        if args.pin is None and not record["errors"]:
            with (base/"audit.json").open("x",encoding="utf-8") as f:
                f.write(dump(record))
        return record["checker"],record

    result,record = assess(execute)
    print(dump(record if isinstance(record,dict) else dict(checker="FAIL",finding=result,error=record)))
    return 0 if result=="PASS" else 1


if __name__=="__main__":
    sys.exit(main())
