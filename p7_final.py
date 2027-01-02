"""Independent P7 custodian process. No output data goes into the study."""
from argparse import ArgumentParser
from pathlib import Path
import sys

import torch
from filelock import FileLock

sys.path.insert(0,str(Path(__file__).resolve().parent/"src"))
from mle_rec.experiment.recommendation.evaluation.evaluate import measure, model_scores
from mle_rec.experiment.recommendation.backbones.bpr_mf import BPRMF
from mle_rec import scoring
from mle_rec.p7_integrity import extend, public, weights
from mle_rec.schemas import dump, fingerprint, require, write
from mle_rec.skills import digest
from mle_rec.study_runner import directory, history, read
from mle_rec.v15 import sealed


@torch.inference_mode()
def evaluate(root,vault,receipt):
    root,vault = root.resolve(),vault.resolve()
    with FileLock(root/".batch.lock",timeout=0):
        spec,task,seal = sealed(root,receipt)
        require(task.dataset_name=="synthetic","candidate authorizes synthetic evaluation only")
        for path in (root,Path(task.dataset_path).parent,Path(task.source_dir)):
            require(not path.is_relative_to(vault) and not vault.is_relative_to(path),"vault overlap")
        labels = vault/"labels.tsv"
        require(labels.resolve()==labels and read(vault/"commitment.json")==spec["commitment"]
                and fingerprint(labels)==spec["commitment"]["labels_sha256"],"unbound labels")
        out = vault/("outcome-"+seal["batch"])
        reservation = root/"final.reserved"
        require(not out.exists() and not reservation.exists(),"evaluation already reserved")
        count = extend(labels,task.protocol,public(task))
        protocol = dict(task.protocol,validation_users=count)
        # Bind one attempt to the sealed root even if the custodian copies the vault.
        # This marker contains no labels, private path or outcome.
        with reservation.open("x",encoding="ascii") as marker:
            marker.write(receipt)
        out.mkdir(mode=0o700,exist_ok=False)
        write(out/"reservation.json",dump(dict(seal=receipt,batch=seal["batch"])))
        results = {}
        for cell in spec["cells"]:
            name = cell["id"]
            stamp = seal["winners"][name]
            if stamp["index"] is None:
                results[name]=None
                continue
            folder = directory(root,cell)/name
            row = history(folder)[stamp["index"]]
            require(digest(row)==stamp["champion"],"winner drift")
            dim = row["numeric_settings"][scoring.MODEL]["DIM"]
            model = BPRMF(task.training_config)
            model.user_embedding = torch.nn.Embedding(protocol["users"],dim)
            model.item_embedding = torch.nn.Embedding(protocol["items"]+1,dim,padding_idx=0)
            if "score_spec" in row:
                scoring.bind(model,row["score_spec"])
            model.eval()
            trials = []
            for trial in row["trials"]:
                tensors = weights(folder,row,trial)
                model.load_state_dict(tensors,strict=True)
                metrics,_ = measure(labels,protocol,model_scores(model))
                trials.append(dict(seed=trial["seed"],checkpoint=trial["checkpoint_hash"],metrics=metrics))
            results[name] = dict(winner=stamp["champion"],trials=trials)
        require(fingerprint(labels)==spec["commitment"]["labels_sha256"] and
                set(results)==set(seal["winners"]),"final data or roster changed")
        result = dict(seal=receipt,batch=seal["batch"],protocol=digest(task.protocol),
                      commitment=spec["commitment"],users=count,results=results)
        write(out/"results.json",dump(dict(payload=result,sha256=digest(result))))


if __name__=="__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--root",type=Path,required=True)
    parser.add_argument("--vault",type=Path,required=True)
    parser.add_argument("--seal",required=True)
    args = parser.parse_args()
    evaluate(args.root,args.vault,args.seal)
