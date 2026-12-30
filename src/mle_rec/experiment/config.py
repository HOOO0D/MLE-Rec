"""Closed LIVE-C configuration. YAML cannot grant transport, budget or filesystem authority."""
from pathlib import Path
import re

import yaml

from ..schemas import require
from ..knowledge import lifecycle
from ..skills import digest


MODES = {"off": "M0", "previous": "M0", "related": "M1", "autonomous": "M2", "staged": None}
VERSION = "live-c-config-v1"


def profile(name, mode, version=VERSION):
    """Resolve one supported treatment using the original provider and Harness limits."""
    from .. import deepseek, live_budget, live_protocol, actions
    from .recommendation.interventions.space import BPR_SPACE
    require(type(name) is str and re.fullmatch("[a-z][a-z0-9_]{0,47}", name), "invalid experiment name")
    require(type(mode) is str and mode in MODES, "invalid memory treatment")
    condition = MODES[mode]
    learn = condition is None
    require(version == VERSION or version in ("live-c-config-v2", "live-c-config-v3") and learn, "unsupported lifecycle")
    policy = lifecycle.VERSION if version != VERSION else None
    provider = deepseek.profile()
    plan = live_budget.design("LIVE-C", BPR_SPACE, condition, policy)
    return dict(version=version,
                experiment=dict(name=name, unit="LIVE-C", protocol=live_protocol.VERSION,
                                rounds=plan["roles"]["main"]["rounds"], campaign_seed=17),
                agent=dict(decision_mode=actions.STAGED if learn else actions.VERSION, reflection=True),
                provider=dict(name=provider["provider"], model=provider["model"], thinking=False,
                              temperature=provider["sampling"]["temperature"], response_format="json_object"),
                memory=dict(enabled=mode != "off", retrieval=mode),
                tools=dict(diagnosis=True, history=mode in ("related", "autonomous", "staged"),
                           literature=False),
                skills=dict(enabled=learn, induction_windows=plan["induction"]["iterations"] if learn else [],
                            independent_validation=learn, max_generations=int(learn)),
                benchmark=dict(task="recommendation", dataset="movielens_100k", backbone="bpr_mf",
                               device="cpu", seeds=[42, 43, 44]),
                research_space=dict(version=BPR_SPACE),
                verification=dict(protocol=live_protocol.GATE_VERSION, independent_confirmation=True),
                budget=dict(version=plan["version"], auto_retry=0, invalid_retry=0,
                            request_seconds=plan["request_seconds"], input_tokens=plan["request_input"],
                            output_tokens=plan["request_output"], roles=plan["roles"],
                            global_cny=plan["global_cny"], pricing=plan["pricing"]["version"]),
                safety=dict(explicit_transport=True, require_live_batch_approval=True,
                            require_price_review=True, final_evaluation=False, raw_data_egress=False))


def validate(config):
    try:
        expected = profile(config["experiment"]["name"], config["memory"]["retrieval"], config["version"])
        matches = digest(config) == digest(expected)
    except (KeyError, TypeError, ValueError, AttributeError, RecursionError):
        matches = False
    require(matches, "configuration differs from the permitted LIVE-C profile")
    return expected


class StrictLoader(yaml.SafeLoader):
    def construct_mapping(self, node, deep=False):
        result = {}
        for k, v in node.value:
            key = self.construct_object(k, deep=True)
            require(type(key) is str and key not in result, "duplicate or invalid experiment key")
            result[key] = self.construct_object(v, deep=True)
        return result


def read_config(path):
    path = Path(path)
    require(path.suffix in (".yaml", ".yml") and path.resolve() == path.absolute()
            and path.is_file() and path.stat().st_size <= 16384, "expected local experiment YAML")
    raw = path.read_bytes()
    try:
        text = raw.decode("utf-8-sig")
        require(not any(isinstance(token, (yaml.tokens.AnchorToken, yaml.tokens.AliasToken, yaml.tokens.TagToken))
                        for token in yaml.scan(text)), "no tags, anchors or aliases")
        data = yaml.load(text, Loader=StrictLoader)
    except (yaml.YAMLError, UnicodeError, TypeError, ValueError, RecursionError, OverflowError):
        raise ValueError("invalid experiment YAML") from None
    return validate(data)


def treatment(config):
    return MODES[config["memory"]["retrieval"]]


def attach(spec, config):
    """Bind the effective values to the batch and to every child arm."""
    config = validate(config)
    rt = spec["runtime"]
    mode = config["memory"]["retrieval"]
    require(rt["unit"] == "LIVE-C" and rt.get("memory_condition") == treatment(config)
            and rt.get("research_space") == config["research_space"]["version"]
            and rt["provider"]["thinking"] == "disabled" and rt["provider"]["response_format"] == "json_object"
            and rt["budget"]["roles"] == config["budget"]["roles"]
            and spec["task"]["random_seeds"] == config["benchmark"]["seeds"]
            and spec["cells"][0]["seed"] == config["experiment"]["campaign_seed"],
            "configuration does not match assignment")
    spec["experiment"] = config
    rt["experiment_sha256"] = digest(config)
    if config["version"] == "live-c-config-v3":
        from ..decision.intent import VERSION as intent_version
        rt["intent_protocol"] = intent_version
    if config["version"] in ("live-c-config-v2", "live-c-config-v3"):
        from .. import live_budget, live_cycle
        rt["lifecycle"] = lifecycle.VERSION
        rt["budget"] = live_budget.for_runtime(rt)
        spec["cycle_design"] = live_cycle.expanded_design(rt)
    if mode == "off":
        rt["history_disabled"] = True
        spec["memory_design"].update(recent="none")


def check_lock(root, spec):
    path = root / "experiment.lock.json"
    if "experiment" in spec:
        require(path.resolve() == path.absolute() and path.is_file()
                and path.read_bytes() == lock_bytes(spec), "experiment lock drift")
    else:
        require(not path.exists(), "orphan experiment lock")


def lock_bytes(spec):
    from ..schemas import dump
    return dump(dict(experiment=spec["experiment"], experiment_sha256=digest(spec["experiment"]),
                     batch_sha256=digest(spec))).encode("utf-8")


def apply(args):
    """Only the reviewed protocol determines executable switches. No hidden CLI overrides."""
    require(args.protocol in (None, "p201-a") and args.unit is None and args.research_space is None
            and args.memory_condition is None, "do not combine experiment YAML with condition overrides")
    config = read_config(args.experiment)
    args.protocol = config["experiment"]["protocol"]
    args.unit = config["experiment"]["unit"]
    args.research_space = config["research_space"]["version"]
    args.memory_condition = treatment(config)
    args.experiment_config = config
