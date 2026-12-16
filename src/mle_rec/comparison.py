"""Strict same-contract comparisons. Every delta uses the same seed on both sides."""
from statistics import fmean

from .schemas import Record, number


def deltas(a, b):
    if isinstance(a, dict) and isinstance(b, dict):
        return {k: d for k in sorted(a.keys() & b.keys())
                if k not in ("seed", "seconds", "interval") and
                (d := deltas(a[k], b[k])) is not None}
    if number(a) and number(b):
        return a-b
    return None


class ExperimentComparator:
    def compare(self, current: Record, ref: Record) -> Record:
        report = dict(experiment_id=current["experiment_id"], reference=ref["experiment_id"])
        reasons = [k for k in ("protocol_hash", "random_seeds", "training_config", "metric_name")
                   if current.get(k) is None or current[k] != ref.get(k)]
        left, right = [{x["seed"]: x["metrics"] for x in r["trials"]} for r in (current, ref)]
        seeds = list(left)
        if (not seeds or seeds != current.get("random_seeds", [])[:len(seeds)] or
                list(right) != ref.get("random_seeds", [])[:len(right)] or
                not all(s in right and left[s].keys() == right[s].keys() for s in seeds)):
            reasons.append("missing or unmatched trials")
        if reasons:
            return dict(report, status="NOT_COMPARABLE", reasons=reasons)
        metrics = {str(s): deltas(left[s], right[s]) for s in seeds}
        primary = current["metric_name"]
        means = {k: fmean(d[k] for d in metrics.values()) for k in left[seeds[0]]}
        status = "CONFIRMED_SEEDS" if len(seeds) == len(current["random_seeds"]) >= 2 else "PRELIMINARY"
        report.update(status=status, per_seed_delta=metrics, primary_metric_delta=means.pop(primary),
                      secondary_metric_delta=means, parameter_delta=current["parameters"]-ref["parameters"],
                      numeric_changes={f"{path}:{k}": [old, v]
                        for path, fields in current.get("numeric_settings", {}).items()
                        for k, v in fields.items()
                        if (old := ref.get("numeric_settings", {}).get(path, {}).get(k)) != v},
                      architecture_changes=[p for p, sha in current.get("manifest", {}).items()
                                            if sha != ref.get("manifest", {}).get(p)],
                      verification_differences={g: [ref["verification"][g]["status"], v["status"]]
                          for g, v in current["verification"].items()
                          if v["status"] != ref["verification"][g]["status"]})
        for name in ("gradient_statistics", "embedding_statistics", "group_metric", "training_time"):
            changes = {}
            for seed in metrics:
                values = []
                for row in (current, ref):
                    data = row.get("diagnostics", {}).get(seed, {})
                    value = (data.get("evaluation_diagnostics", {}).get("groups")
                             if name == "group_metric" else data.get(name))
                    values.append(value)
                changes[seed] = deltas(*values)
            report[name+"_delta"] = changes
        return report

    def report(self, current: Record, history: list[Record]) -> dict:
        if not history:
            return {}
        refs = [history[0], history[current["parent_iteration"]], *history[-3:]]
        return {ref["experiment_id"]: self.compare(current, ref) for ref in refs}
