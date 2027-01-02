"""Trusted method templates and provenance primitives."""
from __future__ import annotations

import hashlib
from datetime import datetime, timezone

from ..schemas import dump


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


def digest(data) -> str:
    return hashlib.sha256(dump(data).encode()).hexdigest()


# These are compiler templates, not pre-approved skills.
METHODS = {
    "DIAGNOSIS": ("Trace recurring failures",
                  "Compare the first failing checks on two attempts. Separate an execution fault "
                  "from a failed validation hypothesis.", "Identify a testable failure mechanism."),
    "RESEARCH": ("Contrast supported and unsupported directions",
                 "Compare validation changes against the immediate parent. Predict a direction "
                 "and state which observation would disprove it.", "A falsifiable hypothesis."),
    "MODIFICATION": ("Check the effect of one edit",
                     "Trace the chosen assignment to the bound module attribute before changing it. "
                     "Keep unrelated settings fixed.", "One interpretable model change."),
    "EXPERIMENT_DESIGN": ("Avoid repeated unsuccessful edits",
                          "Compare the proposed assignment with prior rejections on this parent. "
                          "Choose an untried value if it repeats.", "Fewer duplicate experiments."),
    "REFLECTION": ("Separate evidence from interpretation",
                   "Report measured validation change, failed gates and available seed evidence. "
                   "List a competing explanation before drawing a conclusion.", "Calibrated reflection."),
}
