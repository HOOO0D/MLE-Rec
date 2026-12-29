"""Select exactly one development split for an existing checkpoint."""
from mle_rec.schemas import require


def bind(request, task, stage):
    require(stage in ("evaluate", "confirm"), "invalid evaluation stage")
    request.update(entry=task.evaluation_entrypoint, protocol=task.protocol,
                   validation_path=(task.confirmation_path if stage == "confirm"
                                    else task.validation_path))
    if stage=="confirm" and "confirmation_users" in task.protocol:
        request["protocol"]=dict(task.protocol,validation_users=task.protocol["confirmation_users"])
