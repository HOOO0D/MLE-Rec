"""Compatibility exports for the skill induction API."""
from .skills.contract import FIELDS, INSTRUCTIONS, MODE, OP, PROMPT, TEXT, validate
from .skills.evidence import compatible, evidence, groups, paired_search
from .skills.induction import _induction, boundary_abstention, persist, prepare, review_basis
from .skills.lifecycle import DEFAULT as WINDOWS, EXTENDED, cutoff, due
