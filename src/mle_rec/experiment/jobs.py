"""Only a trusted adapter can bind worker inputs. The ledger stays in the Harness."""
from .recommendation import adapter


def bind(request, task, workspace, job, record, checkpoint):
    adapter.bind(request, task, workspace, job, record, checkpoint)
