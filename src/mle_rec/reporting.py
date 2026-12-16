from pathlib import Path

from .schemas import Record, TaskSpec, dump, write


def export(root: Path, t: TaskSpec, state: Record, records: list[Record]) -> Path:
    title = "MOCK · no recommendation benchmark" if t.adapter == "mock" else "Validation only"
    lines = [f"# {t.task_name}", "", title, "",
             f"Campaign `{t.campaign_id}` · {state['status']} · {state.get('reason') or ''}",
             f"Champion iteration {state['champion']} · {state['seconds']:.3f} reserved-device seconds used"
             f" · {state['calls']} provider calls", "",
             f"| Iteration | {t.primary_metric} | Execution | Decision | Seconds |",
             "|---|---|---|---|---|"]
    for r in records:
        lines.append(f"| {r['iteration']} | {r['primary_metric']} | {r['execution_status']} | "
                     f"{r['promotion_status']} | {r['training_time']:.3f} |")
    calls = [(r["iteration"], c) for r in records for c in r.get("llm_calls", [])]
    if calls:
        lines.extend(["", "## LLM usage", "",
                      "| Iteration | Operation | Model | Status | ms | Input | Output | Estimated USD |",
                      "|---|---|---|---|---|---|---|---|"])
        for i, call in calls:
            values = [call[k] for k in ("operation", "model", "status", "latency_ms",
                                        "input_tokens", "output_tokens", "estimated_usd")]
            lines.append(f"| {i} | " + " | ".join("unknown" if v is None else str(v)
                                                  for v in values) + " |")
        for field in ("input_tokens", "output_tokens", "estimated_usd"):
            amounts = [c[field] for _, c in calls]
            total = "unknown" if None in amounts else sum(amounts)
            lines.extend(["", f"Total {field} · {total}"])
    for r in records:
        folder = root / r["experiment_id"]
        folder.mkdir(exist_ok=True)
        body = [f"## {r['experiment_id']}", "", r["hypothesis"], "", r["plan"],
                "", r["modification_summary"], "", f"Decision · {r.get('reason', '')}",
                "", r["reflection"], "", "~~~diff", r["code_diff"], "~~~",
                "", "~~~json", dump({k: v for k, v in r.items() if k != "code_diff"}), "~~~"]
        write(folder / "record.json", dump(r))
        if "comparisons" in r:
            write(folder / "comparison.json", dump(r["comparisons"]))
        if "proposal_status" in r:
            body[2:2] = ["### Research proposal", "", r["proposal_status"], "",
                         "~~~json", dump(r["structured_proposal"]), "~~~", ""]
        if "duplicate" in r:
            used = [f"{sid} v{v}" for sid, v in r.get("skills_used", [])]
            body[2:2] = ["### Memory", "", f"Duplicate check · {r['duplicate']['status']}",
                         f"Related experiment · {r['duplicate']['related'] or 'none'}",
                         f"Skills supplied · {', '.join(used) or 'none'}", ""]
        if "verification" in r:
            write(folder / "verification.json", dump(r["verification"]))
            gates = ["### Verification", "", "| Gate | Status | Seconds | Failures | Unverified |",
                     "|---|---|---|---|---|"]
            for gate, report in r["verification"].items():
                unknown = [k for k, status in report["checks"].items() if status == "NOT_VERIFIABLE"]
                gates.append(f"| {gate} | {report['status']} | {report['execution_time']:.5f} | "
                             f"{', '.join(report['failed_checks'])} | {', '.join(unknown)} |")
            gates.extend(["", r.get("confirmation_scope", "Confirmation not reached"),
                          "", r.get("failure_type", ""), ""])
            body[2:2] = gates
        write(folder / "report.md", "\n".join([title, "", *body]))
        lines.extend(["", *body])
    if state["champion"] is not None:
        write(root / "champion.json", dump(records[state["champion"]]))
    write(root / "forbidden_patterns.json",
          dump([p for r in records for p in r.get("failure_patterns", [])]))
    path = root / "report.md"
    if "campaign" in state:
        from .campaign_report import export_campaign
        lines.extend(export_campaign(root,t,state,records))
    write(path, "\n".join(lines))
    return path
