"""Offline scalar fixture. No recommendation data or benchmark scores."""
STEP_SIZE = 0.25


def update(weight: float) -> float:
    return weight - STEP_SIZE * (weight - 1.0)
