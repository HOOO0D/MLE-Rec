"""Redacted CLI summaries backed by the original ledger, seal and development report."""
from .. import live_budget
from ..schemas import require
from ..skills import digest
from .batch import CELL, registration


def accounting(bill):
    if not bill["live"]:
        return dict(synthetic=True, calls_simulated=bill["calls"], real_requests=0, actual_cny=0)
    return dict(synthetic=False, calls_simulated=0, reserved_or_charged_calls=bill["calls"],
                real_requests=sum(c.get("sent") is True for c in bill["receipts"]),
                estimated_cny=bill["estimated_cny"], actual_cny=None)


def status(batch, spec):
    bill = live_budget.summary(batch)
    result = dict(registration(spec), status="FROZEN", iterations=0, sealed=(batch / "sealed.json").is_file(),
                  blocked=bill["blocked"], unknown=bill["unknown"], reserved=bill["reserved_calls"],
                  remaining_cny=bill["remaining_cny"])
    result.update(accounting(bill))
    if "main" in bill["roles"]:
        state, _ = live_budget._read(batch / "arms" / CELL / CELL / "harness.sqlite3")
        result.update(status=state["status"], iterations=state["iterations"], baseline=bool(state["baseline"]),
                      remaining=bill["roles"]["main"]["remaining"])
    else:
        require(not bill["roles"] and not (batch / "arms").exists(), "missing main ledger")
    return result


def results(folder, spec, *, publish=False):
    from .. import v15_report
    from ..study_runner import history, read

    batch = folder / "batch"
    report = folder / "report/development.json"
    seal = batch / "sealed.json"
    require(report.resolve() == report and seal.resolve() == seal and seal.is_file(), "expected seal")
    if publish and not report.parent.exists():
        v15_report.report(batch, report.parent)
    verified = v15_report.development(batch, digest(read(seal)))
    campaign, = verified["campaigns"]
    bill = campaign["budget"]
    require(campaign["synthetic"] is not spec["live"] and bill["live"] is spec["live"]
            and not bill["blocked"] and verified["batch"] == digest(spec), "invalid settlement")
    require(report.is_file() and report.stat().st_nlink == 1 and digest(read(report)) == digest(verified),
            "saved report differs from the sealed study")
    rounds = []
    for row in history(batch / "arms" / CELL / CELL):
        steps = row.get("actions", [])
        rounds.append(dict(round=row["iteration"], parent=row["parent_iteration"],
                           variable=(row.get("change") or {}).get("variable"),
                           action=steps[-1]["name"] if steps else None,
                           measured_seeds=len(row["trials"]), search=row.get("primary_metric"),
                           delta=row.get("delta"), decision=row["promotion_status"],
                           failure=row.get("failure_type")))
    return dict(status=campaign["status"], profile=spec["experiment"]["experiment"]["name"],
                **accounting(bill),
                baseline=campaign["baseline"], best=campaign["best"], gain=campaign["gain"],
                measured=campaign["measured"], abstentions=campaign["abstentions"],
                skill_decision=campaign.get("study_decision"), rounds=rounds,
                report=report.relative_to(folder.parents[1]).as_posix())
