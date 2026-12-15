"""Checkout entry point. No package installation required."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "src"))

from mle_rec.cli import entry

if __name__ == "__main__":
    raise SystemExit(entry())
