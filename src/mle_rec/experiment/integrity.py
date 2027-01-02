"""Verify frozen inputs and enforce the shared baseline anchor."""
from acceptance.p14_rc import candidate

from ..p7_integrity import baseline
from ..schemas import TaskSpec, dump, require, write
from ..skills import digest
from ..study_runner import read
from .assignment import resolve
from .design import encoder


def verify(root,spec):
    from .config import check_lock
    check_lock(root, spec)
    if "runtime" in spec:
        from .. import live_protocol
        live_protocol.isolated_environment()
    task = TaskSpec(**spec["task"])
    if "runtime" in spec:
        require(spec.get("root_sha256")==digest(str(root.resolve())) and len(spec["cells"])==1,
                "foreign P20.1 batch root or roster")
        resolve(spec,task,spec["cells"][0])
    else:
        require(task.provider!="deepseek" and not any(g.startswith("LIVE-") for g in spec["groups"]),
                "missing runtime")
    require(spec["inputs"]==task.inputs() and spec["code"]==candidate()==candidate(root/"frozen-code")
            and spec["encoder"]==encoder(spec["groups"],spec["model_dir"]),"P7 input or source drift")
    return spec,task


def check_start(root,t,folder,row):
    if t.dataset_name!="synthetic":
        from acceptance.p8_campaign import check_baseline
        check_baseline(row,t)
    stamp = baseline(folder,row)
    anchor = root/"baseline.json"
    if not anchor.exists():
        write(anchor,dump(stamp))
    require(read(anchor)==stamp,"unpaired baseline")
