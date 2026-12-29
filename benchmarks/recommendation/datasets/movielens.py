"""P7 development splits only. Check hashes, coverage, vocabulary and prefixes."""
from pathlib import Path

from mle_rec.schemas import fingerprint, require


def extend(path, protocol, prefixes, expected=None):
    population = set()
    for line in path.read_text(encoding="ascii").splitlines():
        user, positives, history = line.split("\t")
        uid = int(user)
        targets = list(map(int, positives.split()))
        seen = list(map(int, history.split()))
        items = seen + targets
        require(uid not in population and prefixes.get(uid)==seen and targets
                and len(set(items))==len(items) and min(items)>=1 and max(items)<=protocol["items"]
                and protocol["items"]-len(seen)>=10, "invalid P7 prefix or targets")
        prefixes[uid] = items
        population.add(uid)
    count = len(population)
    require(count >= .95*protocol["users"] and expected in (None,count), "P7 coverage mismatch")
    return count


def public(task):
    p = task.protocol
    files = [Path(x) for x in (task.dataset_path, task.validation_path, task.confirmation_path)]
    require([fingerprint(f) for f in files]==[p[key+"_sha256"] for key in
            ("train","validation","confirmation")], "split drift")
    histories = {}
    for line in files[0].read_text(encoding="ascii").splitlines():
        uid,*items = map(int,line.split())
        require(uid not in histories and len(items)>=2 and len(set(items))==len(items),"train mismatch")
        histories[uid]=items
    require(set(histories)==set(range(p["users"])) and
            {i for items in histories.values() for i in items}==set(range(1,p["items"]+1)),
            "P7 vocabulary mismatch")
    extend(files[1],p,histories,p["validation_users"])
    extend(files[2],p,histories,p["confirmation_users"])
    return histories
