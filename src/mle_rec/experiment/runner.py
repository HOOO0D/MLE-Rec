"""Dispatch one frozen study cell. StudyRunner owns the lock, Harness owns the jobs."""
from .. import study_runner
from ..harness import Harness
from ..llm import settings
from ..schemas import require
from .assignment import resolve
from .integrity import check_start


def execute(root, spec, task, cell, authorize_live, resume, baseline_only, *,
            simulate=None, approve_batch=None, price_date=None):
    """Keep live transport authorization scoped to the checked assignment."""
    if "runtime" in spec:
        from .. import live_protocol

        live_protocol.controls(spec, authorize_live, simulate, approve_batch, price_date)
        assignment = resolve(spec, task, cell)
        if authorize_live:
            from .. import deepseek

            with deepseek.authorized():
                return _execute(root, spec, cell, assignment, resume, baseline_only, price_date)
    else:
        require(not simulate and approve_batch is None and price_date is None
                and authorize_live == spec["live"]
                and (not authorize_live or settings() == spec["provider"]),
                "explicit matching provider required")
        assignment = resolve(spec, task, cell)
    return _execute(root, spec, cell, assignment, resume, baseline_only, None)


def _open_campaign(root, base, folder, assignment, resume, baseline_only, runtime):
    task, study, config, replies = assignment
    if runtime:
        from .. import live_protocol

        live_protocol.check_root(root, folder)
    if resume:
        saved = study_runner.checkpoint(folder)
        require(saved["study"] == study, "study drift")
        if runtime:
            live_protocol.check_resume(folder, task, study, config)
            require(not baseline_only or saved["iterations"] == 0,
                    "baseline-only cannot resume an active search")
            if saved["baseline"] and saved["iterations"]:
                check_start(root, task, folder, study_runner.history(folder)[0])
        harness = Harness(folder)
        state = harness.run("resume")
    else:
        base.mkdir(parents=True, exist_ok=False)
        harness = Harness.initialize(base, task, study=study, config=config, replies=replies)
        state = harness.run("baseline")
    if state["status"] == "CREATED":
        state = harness.run("baseline")
    if state["baseline"]:
        check_start(root, task, folder, study_runner.history(folder)[0])
    return harness, state


def _execute(root, spec, cell, assignment, resume, baseline_only, price_date):
    task, study, config, _ = assignment
    base = study_runner.directory(root, cell)
    folder = base / task.campaign_id
    harness, state = _open_campaign(root, base, folder, assignment, resume, baseline_only,
                                    runtime="runtime" in spec)
    if baseline_only:
        return state

    from ..skills.lifecycle import terminal, cutoff as terminal_cutoff
    from ..skills.lifecycle import cutoff as research_cutoff

    def check_date():
        if price_date is not None:
            from ..live_protocol import check_date as verify_date
            verify_date(price_date)

    runtime = spec.get("runtime", {})
    while state["status"] == "READY":
        check_date()
        boundary = (research_cutoff(study_runner.history(folder)) if runtime.get("research_space")
                    else spec["study_boundary"])
        if config.skill_mode == "LEARNED_V1" and state["iterations"] == boundary:
            study_runner.validate_boundary(base, folder, task, study["comparison"], spec, state)
            check_date()
        state = harness.run("run")

    # A final review has no next proposal. Resume the same durable boundary without
    # scheduling another research round, even after an interruption during validation.
    if (state["status"] == "COMPLETED" and terminal(runtime, state["iterations"])
            and terminal_cutoff(study_runner.history(folder)) == state["iterations"]):
        check_date()
        study_runner.validate_boundary(base, folder, task, study["comparison"], spec, state)
    return state
