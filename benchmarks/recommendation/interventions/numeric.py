"""Numeric research permissions. Model implementations live under backbones/."""
from . import scoring

NUMERIC = {
    scoring.MODEL: {"DIM": [16, 32, 64, 96], "INIT_STD": [.01, .03, .05, .1]},
    "sasrec.py": {"DIM": [32, 50, 64, 96], "BLOCKS": [1, 2, 3], "DROPOUT": [.1, .2, .3, .4, .5]},
}
