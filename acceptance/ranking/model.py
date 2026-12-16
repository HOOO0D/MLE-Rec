"""A controlled one-user scorer. The harness edits only these three constants."""
STEP_SIZE = 0.25
WIDTH = 4
BLOCK_SIZE = 8


def update(weight):
    return weight + STEP_SIZE * (1.0 - weight)


def scores(weight):
    return [weight, 0.6, 0.45, 0.3][:WIDTH]
