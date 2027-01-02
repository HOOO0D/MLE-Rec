"""Select exactly one development split for an existing checkpoint."""
from mle_rec.schemas import require


def bind(request, task, stage):
    require(stage in ("evaluate", "confirm"), "invalid evaluation stage")
    # Checkpoint scoring needs no training path. Do not mutate the frozen task.
    if "config" in request:
        request["config"] = dict(request["config"])
        request["config"].pop("train_file", None)
    request.update(entry=task.evaluation_entrypoint, protocol=task.protocol,
                   validation_path=(task.confirmation_path if stage == "confirm"
                                    else task.validation_path))
    if stage=="confirm" and "confirmation_users" in task.protocol:
        request["protocol"]=dict(task.protocol,validation_users=task.protocol["confirmation_users"])
