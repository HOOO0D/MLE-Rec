"""Verify and export the current core or reconstruct a pinned historical release offline."""
import argparse
from hashlib import sha256
import io
import json
from pathlib import Path
import sys
import sysconfig
import zipfile


ROOT = Path(__file__).absolute().parents[2]
INDEX = "docs/p28/core-287.json"
PIN = "6f7a29afcdfce9ed605db755a6ffeeee31ed1b9ea5a853b8971bc606a59b8d56"
P286 = "docs/p28/core-286.json"
P286_PIN = "160c8dd4f4987eeda9363655138ed4d99498e8bce3ced51099fd1e513346526b"
P285 = "docs/p28/core-285.json"
P285_PIN = "cfe4c6f85446ede12b4db1b6911eb0ef111b9ed3fd0337c2a367c9ec79c37b85"
P284 = "docs/p28/core-284.json"
P284_PIN = "bcda39037d03791f6cda0bd42a8547940a90d0a425f809b2f7dc3b771db94c43"
P283 = "docs/p28/core-283.json"
P283_PIN = "0f252bcb13511ff7c17052ff1f4c59feb9bd31ea212a27cd17f4c9bc68e08c55"
P282 = "docs/p28/core-282.json"
P282_PIN = "b765cbebe013a14d4f0250a454cd03822f50a51a52320ad50ee86f3754cc5c78"
P274 = "docs/p27/core-274.json"
P274_PIN = "574cd6b2d4324ea4b73b09da647a166be0b0148ca8b2bf4be6a3fcf4d414c8e8"
P272 = "docs/p27/core.json"
P272_PIN = "672c0a9855222350ca6dc01677ddc28b7a1986978c8622dd26f92d60f04ce263"
P257 = "docs/p25/p257.json"
ORIGINALS = "docs/p27/p257-originals.zip"
P257_PIN = "e59d18042f34673ec0c49e861ffe81cf7bd9b52a6324c5b76b9f1d83f6d75e7a"
BUILDER = "ops/p25/release.py"
PREVIOUS = "ops/p25/mainline.py"
ARCHIVE = "docs/p25/p254-originals.zip"


def pinned(root, name, expected):
    p = root / name
    if p != p.resolve() or not p.is_file() or p.stat().st_nlink != 1:
        raise ValueError("invalid input: " + name)
    data = p.read_bytes()
    if sha256(data).hexdigest() != expected:
        raise ValueError("pinned input drift: " + name)
    return data


def verifier(base, inputs):
    # Share the original strict inventory checks. Only execute authenticated verifier code.
    ns = dict(__name__="p254", __file__=str(base / PREVIOUS))
    exec(compile(inputs[PREVIOUS], PREVIOUS, "exec"), ns)
    return ns


def verify(base, detached):
    raw = pinned(base, INDEX, PIN)
    files = json.loads(raw)["files"]
    data = {n: pinned(base, n, h) for n, h in files.items()}
    helpers = verifier(base, data)
    exact = helpers["exact"]
    if detached:
        exact(base, set(files) | {INDEX, BUILDER})
        pinned(base, BUILDER, sha256(Path(__file__).read_bytes()).hexdigest())
    else:
        for prefix in ("src/mle_rec/", "benchmarks/"):
            exact(base / prefix, [n[len(prefix):] for n in files if n.startswith(prefix)])
    entry = "acceptance/p201_rc.py"
    ns = dict(__file__=str(base / entry), __name__="p257_verifier")
    exec(compile(data[entry], entry, "exec"), ns)
    expected = json.loads(data[helpers["OLD"]])
    # The P20 verifier addresses source constants and P7 anchors by their old paths.
    # Project the current byte-identical implementations under those names in memory.
    view = protocol_view(data)
    expected["files"] = {n: sha256(raw).hexdigest() for n, raw in view.items()}
    helpers["check"](ns["describe"](ns["validator"](), view) == expected, "protocol or environment drift")
    return data | {INDEX: raw, BUILDER: Path(__file__).read_bytes()}


def _restore_delta(data, index, pin, originals, builder_pin):
    """Apply only the predecessor's changed files, checking the entire restored tree."""
    check = verifier(ROOT, data)["check"]
    check(sha256(data[index]).hexdigest() == pin, "historical index drift")
    hashes = json.loads(data[index])["files"]
    hashes[BUILDER] = builder_pin
    with zipfile.ZipFile(io.BytesIO(data[originals])) as archive:
        names = set(archive.namelist())
        check(names <= hashes.keys() and len(names) == len(archive.infolist()), "invalid historical subset")
        result = {n: archive.read(n) if n in names else data[n] for n in hashes}
    check(all(sha256(result[n]).hexdigest() == h for n, h in hashes.items()), "historical file drift")
    return result | {index: data[index]}


def restore_p286(data):
    return _restore_delta(data, P286, P286_PIN, "docs/p28/p286-originals.zip",
                          "c5d82b8a93bee0be67a0753eacd76f567c7ce6eb19d42d265055c57a2b03e294")


def restore_p285(data):
    return _restore_delta(data, P285, P285_PIN, "docs/p28/p285-originals.zip",
                          "47be558c5745555d91db68053f8c01f9ed6d3ea411140f3ea35e4c4ebac900f9")


def restore_p284(data):
    return _restore_delta(data, P284, P284_PIN, "docs/p28/p284-originals.zip",
                          "26d4c031719816afd324464e68436126df6529bcf5a507fefb5b4899493cbbd6")


def restore_p283(data):
    return _restore_delta(data, P283, P283_PIN, "docs/p28/p283-originals.zip",
                          "0a45e83667a796d9bfdc3030eb69e05068b5f72fa118fa649a384fdff098e80e")


def restore_p282(data):
    return _restore_delta(data, P282, P282_PIN, "docs/p28/p282-originals.zip",
                          "350e1bebbd9c15be69e6f36a2eb563c09599385a1c5fca08eb98560e3196c447")


def protocol_view(data):
    previous = restore_p282(restore_p283(restore_p284(restore_p285(restore_p286(data)))))
    view = dict(data)
    for name in json.loads(data["docs/p7/benchmark_manifest.json"])["primary"]["source_sha256"]:
        if name not in view:
            view[name] = previous[name]
    for old, current in {
        "src/mle_rec/sampling.py": "interventions/sampling.py",
        "src/mle_rec/scoring.py": "interventions/scoring.py",
        "src/mle_rec/diagnostics.py": "diagnostics/measurements.py",
        "backbone/amazon.py": "backbones/amazon.py",
        "backbone/bpr_mf.py": "backbones/bpr_mf.py",
        "backbone/sasrec.py": "backbones/sasrec.py",
        "backbone/train.py": "training/train.py",
        "backbone/evaluate.py": "evaluation/sampled.py",
        "benchmark_p7/evaluate.py": "evaluation/evaluate.py",
    }.items():
        raw = data["benchmarks/recommendation/" + current]
        if raw != previous[old]:
            raise ValueError("implementation drift: " + current)
        view[old] = raw
    return view


def restore_p274(data):
    return _restore_delta(data, P274, P274_PIN, "docs/p28/p274-originals.zip",
                          "46222fa1113d03cc227b7090f2b7d6b190e0d719f15d1cc3411f1d6609664d47")


def restore_p272(data):
    return _restore_delta(data, P272, P272_PIN, "docs/p27/p272-originals.zip",
                          "536d5f74045c8b606871a1018123a9aee5684839b21245d4e7dacbb317356d74")


def restore_p257(data):
    return _restore_delta(data, P257, P257_PIN, ORIGINALS,
                          "662b2d0c7ce180482b918c94650240de3ac768e9cffd8fe3490e88db1f07636f")


def restore(data):
    helpers = verifier(ROOT, data)
    index, check = helpers["INDEX"], helpers["check"]
    check(sha256(data[index]).hexdigest() == helpers["PIN"], "legacy index drift")
    old = json.loads(data[index])["files"]
    with zipfile.ZipFile(io.BytesIO(data[ARCHIVE])) as archive:
        names = set(archive.namelist())
        check(names <= old.keys() and len(names) == len(archive.infolist()), "invalid historical subset")
        result = {n: archive.read(n) if n in names else data[n] for n in old}
    check(all(sha256(result[n]).hexdigest() == h for n, h in old.items()), "legacy drift")
    return result | {index: data[index], PREVIOUS: data[PREVIOUS]}


def restore_p24b(data):
    previous = restore(data)
    helpers = verifier(ROOT, data)
    old, check = helpers["OLD"], helpers["check"]
    check(sha256(data[old]).hexdigest() == helpers["OLD_PIN"], "P24b index drift")
    files = json.loads(data[old])["files"]
    with zipfile.ZipFile(io.BytesIO(data[helpers["ARCHIVE"]])) as archive:
        names = set(archive.namelist())
        check(names <= files.keys() and len(names) == len(archive.infolist()), "invalid P24b subset")
        result = {n: archive.read(n) if n in names else previous[n] for n in files}
    check(all(sha256(result[n]).hexdigest() == h for n, h in files.items()), "P24b drift")
    result.update({old: data[old], "docs/p201/candidate-a.json": data[old]})
    for n in ("ops/p25/rebuild.py", "ops/p25/dependencies.py", "docs/p25/imports.json"):
        result[n] = data[n]
    return result


def main():
    if not (sys.flags.isolated and sys.flags.no_site and sys.dont_write_bytecode):
        raise ValueError("use -I -B -S")
    sys.path.append(sysconfig.get_path("purelib"))
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--verify", type=Path)
    mode.add_argument("--output", type=Path)
    mode.add_argument("--p286", type=Path, help="new P28.6 tree")
    mode.add_argument("--p285", type=Path, help="new P28.5 tree")
    mode.add_argument("--p284", type=Path, help="new P28.4 tree")
    mode.add_argument("--p283", type=Path, help="new P28.3 tree")
    mode.add_argument("--p282", type=Path, help="new P28.2 tree")
    mode.add_argument("--p274", type=Path, help="new P27.4 tree")
    mode.add_argument("--p272", type=Path, help="new P27.2 tree")
    mode.add_argument("--p257", type=Path, help="new P25.7 tree")
    mode.add_argument("--legacy", type=Path, help="new P25.4 tree")
    mode.add_argument("--p24b", type=Path, help="new P24b tree with its verifier")
    args = parser.parse_args()
    historical = args.legacy or args.p24b or args.p257 or args.p272 or args.p274 or args.p282 or args.p283 or args.p284 or args.p285 or args.p286
    path = (args.verify or args.output or historical or ROOT).absolute()
    if path.resolve() != path or not path.is_relative_to(ROOT):
        raise ValueError("choose a workspace path")
    data = verify(path if args.verify else ROOT, bool(args.verify))
    helpers = verifier(ROOT, data)
    if historical:
        for target, restore_version in (
            (args.p286, restore_p286),
            (args.p285, restore_p285),
            (args.p284, restore_p284),
            (args.p283, restore_p283), (args.p282, restore_p282), (args.p274, restore_p274),
            (args.p272, restore_p272), (args.p257, restore_p257),
        ):
            data = restore_version(data)
            if target:
                break
    if args.p24b:
        data = restore_p24b(data)
    elif args.legacy:
        data = restore(data)
    if args.output or historical:
        path.mkdir(parents=True, exist_ok=False)
        for name, raw in data.items():
            dest = path / name
            dest.parent.mkdir(parents=True, exist_ok=True)
            with dest.open("xb") as stream:
                stream.write(raw)
        if historical and not args.legacy:
            helpers["exact"](path, data)
            for name, raw in data.items():
                pinned(path, name, sha256(raw).hexdigest())
        elif args.legacy:
            verifier(path, data)["verify"](path, True)
        else:
            verify(path, True)
    if args.p286:
        print("P28.6 restored", len(data), P286_PIN)
    elif args.p285:
        print("P28.5 restored", len(data), P285_PIN)
    elif args.p284:
        print("P28.4 restored", len(data), P284_PIN)
    elif args.p283:
        print("P28.3 restored", len(data), P283_PIN)
    elif args.p282:
        print("P28.2 restored", len(data), P282_PIN)
    elif args.p274:
        print("P27.4 restored", len(data), P274_PIN)
    elif args.p272:
        print("P27.2 restored", len(data), P272_PIN)
    elif args.p257:
        print("P25.7 restored", len(data), P257_PIN)
    elif args.p24b:
        print("P24b restored", len(data), helpers["OLD_PIN"])
    else:
        print("P25.4 restored" if args.legacy else "P28.7 verified", len(data),
              helpers["PIN"] if args.legacy else PIN)


if __name__ == "__main__":
    main()
