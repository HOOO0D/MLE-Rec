"""Bind task-specific worker inputs without handing the benchmark a manager or ledger."""
from .recommendation.training import jobs as training
from .recommendation.evaluation import jobs as evaluation


def bind(request, task, workspace, job, record, checkpoint):
    training.bind(request, task, workspace, job, record)
    if checkpoint:
        evaluation.bind(request, task, job["stage"])
