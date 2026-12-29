"""Stage selection and typed findings. Do not correct scientific judgments."""
from ..schemas import require

PLAN, REFLECT = "plan_enhanced", "reflect_enhanced"
OP = "research_action_enhanced"

STAGED = "p24-evidence-v1"


def staged(arm):
    return (arm.get("role") == "main" and
            (arm.get("runtime") or {}).get("decision_protocol") == STAGED)


def stage(view):
    if "inquiry" in view:
        if "request" not in view["inquiry"]:
            return "acquire"
        if "assessment" not in view["inquiry"]:
            return "assess"
        return "design"


def validate_finding(f):
    """Type check only. Preserve scientific errors for independent assessment."""
    import math
    require(type(f) is dict and set(f) == {"round","parent","ref","delta","direction","promotion"}
            and type(f["round"]) is int and 0 <= f["round"] <= 9999
            and all(f[k] is None or type(f[k]) is int and 0 <= f[k] <= 9999 for k in ("parent","ref"))
            and (f["delta"] is None or type(f["delta"]) in (int,float)
                 and -1 <= f["delta"] <= 1 and math.isfinite(f["delta"]))
            and f["direction"] in ("UP","DOWN","FLAT","UNKNOWN")
            and f["promotion"] in ("PROMOTED","REJECTED","UNKNOWN"), "invalid finding")
    return f


def check_inquiry(name, args, directory, count):
    if name == "acquire":
        require(set(args) == {"sufficiency","missing","rounds"} and
                args["sufficiency"] in ("SUFFICIENT","INSUFFICIENT","UNSURE"), "bad needs")
        gaps, rounds = args["missing"], args["rounds"]
        require(type(gaps) is list and all(x in ("parent","delta","prediction","promotion","reflection")
                for x in gaps) and len(set(gaps)) == len(gaps), "bad evidence gaps")
        require(type(rounds) is list and len(rounds) <= 2 and
                all(type(n) is int and 1 <= n <= len(directory) for n in rounds)
                and len(set(rounds)) == len(rounds), "bad inquiry rounds")
    else:
        require(name == "assess" and set(args) == {"findings"} and
                type(args["findings"]) is list and len(args["findings"]) == count, "bad assessment size")
        for item in args["findings"]:
            validate_finding({k:v for k,v in item.items() if k != "prediction"})
            require(item["prediction"] in ("SUPPORTED","CONTRADICTED","INSUFFICIENT_EVIDENCE","UNKNOWN"),
                    "bad prediction assessment")
