"""Control-plane declaration. The immutable model source remains in backbone/bpr_mf.py."""
from mle_rec import scoring

MODEL = scoring.MODEL
SETTINGS = {"DIM": [16, 32, 64, 96], "INIT_STD": [.01, .03, .05, .1]}
