"""Compatibility imports for existing P7 studies. New code uses mle_rec.experiment."""

from .experiment.assignment import resolve
from .experiment.authorization import authorize
from .experiment.design import CONFIG, PLAN, VERSION, advice, arms, encoder, validate_task
from .experiment.freeze import candidate, freeze_batch, persist
from .experiment.integrity import check_start, verify
from .experiment.runner import _execute, execute
from .experiment.sealing import closure, sealed
from .experiment.simulation import replies_for, sampling_plan

# Historical controllers, acceptance fixtures and readers import these names here.
from .embedding import DEFAULT
from .llm import settings
from .p7_integrity import baseline, integrity, public
from .schemas import TaskSpec
from .study_runner import ROOT, read
from .workspace import Workspace
