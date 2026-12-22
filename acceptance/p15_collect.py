"""Acquire disposable P15 receipts. Always offline, no access to pre-existing vaults."""
from contextlib import redirect_stdout
from io import StringIO
import os
from pathlib import Path
import subprocess
import sys
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]


def collect(base):
    base.mkdir(parents=True, exist_ok=False)
    env = {k:v for k,v in os.environ.items() if not k.startswith(("MLE_REC_", "PYTHONPATH"))}
    env.update(CUDA_VISIBLE_DEVICES="-1", OMP_NUM_THREADS="1", PYTHONIOENCODING="utf-8",
               HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1", PYTHONPATH="src")
    for module, args in (("p15_collect", [base/"chain"]),
                         ("p12_skills", [base/"skill"]),
                         ("p14_study", ["--root",base/"controls"])):
        subprocess.run([sys.executable, "-B", "-m", "acceptance."+module, *map(str,args)],
                       cwd=ROOT, env=env, check=True, timeout=1800)


def chain(base):
    """Run the official CLI in-process to observe the provider and interrupt after a committed read."""
    import study_runner as cli
    from acceptance.p14_study import fixture
    from mle_rec.agent import OfflineReplies
    from mle_rec.schemas import dump, require, write
    from mle_rec.skills import digest
    from mle_rec.storage import Store
    from mle_rec.study_runner import history, checkpoint

    base.mkdir(parents=True, exist_ok=False)
    fixture(base)
    public, root = base/"public", base/"batch"
    cell = "Integration_17"
    folder = root/"arms"/cell/cell

    def invoke(*args):
        buf = StringIO()
        with patch.object(sys, "argv", ["study_runner.py", "--root", str(root), *map(str,args)]), redirect_stdout(buf):
            cli.main()
        print(args[0], buf.getvalue().strip(), flush=True)
        return buf.getvalue().strip()

    invoke("freeze", public/"task.json", "--protocol", "p7-v15", "--scripted", "--groups", "Integration",
           "--seeds", 17, "--rounds", 3, "--commitment", public/"commitment.json", "--corpus", public/"corpus.json")
    original, save = OfflineReplies.complete, Store.save
    views = []

    def observe(self, operation, context):
        if operation == "research_action_enhanced":
            fields = ("dataset_profile", "evaluation_diagnostics", "training_diagnostics",
                      "gradient_statistics", "embedding_statistics")
            views.append(dict(input=digest(context), step=context["step"],
                              diagnostics=[k for k in fields if context.get(k)]))
        return original(self, operation, context)

    class Interrupted(KeyboardInterrupt):
        pass

    def interrupt(db, state, row, event, **details):
        save(db, state, row, event, **details)
        if event=="action_observed" and row["iteration"]==2 and row["actions"][-1]["name"]=="read":
            raise Interrupted

    with patch.object(OfflineReplies, "complete", observe):
        try:
            with patch.object(Store, "save", interrupt):
                invoke("run", cell)
        except Interrupted:
            state = checkpoint(folder)
            rows = history(folder)
            before = dict(active=state["active"], calls=state["calls"], completed=digest(rows[:2]),
                          steps=digest(rows[2]["actions"]), bills=digest(rows[2]["llm_calls"]))
            write(base/"interrupt.json", dump(before))
        else:
            raise RuntimeError("interrupt not reached")
        invoke("run", cell, "--resume")
    write(base/"views.json", dump(views))
    seal = invoke("seal")
    require(len(seal)==64, "missing seal")
    write(base/"seal.txt", seal)
    invoke("report", "--output", base/"report")


if __name__=="__main__":
    from argparse import ArgumentParser
    p = ArgumentParser(description=__doc__)
    p.add_argument("root", type=Path)
    p.add_argument("--all", action="store_true")
    args = p.parse_args()
    (collect if args.all else chain)(args.root.resolve())
