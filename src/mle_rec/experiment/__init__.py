"""Trusted benchmark implementations. No module names come from a task or an agent."""
from pathlib import Path

# The source tree keeps benchmark code outside the framework. Wheels use package-dir.
_benchmarks = Path(__file__).resolve().parents[3] / "benchmarks"
if _benchmarks.is_dir() and not (Path(__file__).parent / "recommendation").is_dir():
    __path__.append(str(_benchmarks))
