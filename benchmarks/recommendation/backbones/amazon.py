"""Protected model factory and shared sequence convention for the isolated workers."""
import torch


def build(config: dict) -> torch.nn.Module:
    if config["model"] == "sasrec":
        if config.get("modular"):
            from modular import SASRec
        else:
            from sasrec import SASRec
        model = SASRec(config)
    elif config["model"] == "bpr-mf":
        from bpr_mf import BPRMF
        model = BPRMF(config)
    else:
        raise ValueError("select a single supported backbone")
    if config["device"] == "cpu":
        torch.set_num_threads(min(torch.get_num_threads(), 4))
    return model.to(config["device"])


def left_pad(items: list[int], length: int) -> list[int]:
    tail = items[-length:]
    return [0] * (length - len(tail)) + tail
