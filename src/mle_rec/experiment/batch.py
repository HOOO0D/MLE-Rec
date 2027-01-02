"""One profile and one LIVE-C cell per immutable, location-bound batch."""
from argparse import Namespace

from .. import live_protocol, study_runner
from ..schemas import require
from ..skills import digest
from . import config
from .freeze import freeze_batch

CELL = "LIVE-C_17"


def profile(source, name):
    return source / "configs/experiments" / (name + ".yaml")


def freeze(folder, source, args):
    public = folder / "public"
    request = Namespace(root=folder / "batch", task=public / ("task.yaml" if args.live else "task.json"),
                        commitment=public / "commitment.json",
                        experiment=profile(source, args.experiment or "memory_with_skill"),
                        live=args.live, simulate=not args.live, protocol=None, unit=None,
                        research_space=None, memory_condition=None)
    config.apply(request)
    if args.live:
        live_protocol.check_date(args.price_date)
        require(request.experiment_config["budget"]["pricing"] == args.review_pricing,
                "unreviewed price schedule")
        request.price_date, request.price_calendar = args.price_date, args.price_calendar
    else:
        from acceptance.p17_sampler import fixture
        folder.mkdir(parents=True, exist_ok=False)
        fixture(folder)
    return freeze_batch(request)


def load(folder, live):
    """Check fixed public filenames and transport before StudyRunner resolves any inputs."""
    batch = folder / "batch"
    public = folder / "public"
    template = "task.yaml" if live else "task.json"
    for path in (batch / "batch.json", batch / "freeze.json", batch / "experiment.lock.json",
                 public / template, public / "commitment.json", public / "train.tsv",
                 public / "search.tsv", public / "confirm.tsv"):
        require(path.resolve() == path and path.is_file() and path.stat().st_nlink == 1, "foreign input")
    raw = study_runner.read(batch / "batch.json")
    task = raw["task"]
    expected = ("MovieLens-100K", "openai_compatible") if live else ("synthetic", "offline_reply")
    require(raw["live"] is live and raw["runtime"]["live"] is live and raw["template"] == template
            and raw["runtime"]["unit"] == "LIVE-C" and (task["dataset_name"], task["provider"]) == expected
            and raw["cells"] == [dict(id=CELL, group="LIVE-C", seed=17, variant=None)]
            and not raw["initial_memory"] and not raw["static"] and not raw["validated"]
            and raw["corpus"] is None and "experiment" in raw, "foreign batch")
    for field, name in (("dataset_path", "train"), ("validation_path", "search"), ("confirmation_path", "confirm")):
        require(task[field] == str(public / (name + ".tsv")), "foreign split")
    spec, task = study_runner.load(batch)
    require(digest(spec) == digest(raw), "batch changed")
    return spec, task


def registration(spec):
    runtime = spec["runtime"]
    return dict(batch=digest(spec), profile=spec["experiment"]["experiment"]["name"],
                experiment_sha256=digest(spec["experiment"]), synthetic=not spec["live"],
                cell=CELL, model=spec["provider"]["model"], budget=runtime["budget"],
                price_date=runtime.get("price_date"), price_calendar=runtime.get("price_calendar"))
