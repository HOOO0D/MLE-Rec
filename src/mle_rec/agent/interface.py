"""Provider protocol for one metered operation."""
from __future__ import annotations

from typing import Protocol

from ..schemas import Record


class Provider(Protocol):
    def complete(self, operation: str, context: Record) -> Record: ...


class ProviderUnavailable(RuntimeError):
    """No usable HTTP response. Retrying requires another budgeted call."""
