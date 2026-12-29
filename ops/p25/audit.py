"""P25.1 read-only audit of the pre-migration backup and its pinned Git tree."""
import ast
from collections import Counter
import csv
import hashlib
import io
import json
from pathlib import Path
import re
import subprocess
import sys
import zipfile

ROOT = Path(__file__).resolve().parents[2]
BASE = ROOT / "runs/p25_1_backup_6b901cc"
REPORT = ROOT / "docs/p25"
REV = "6b901ccad6696943c52b076ff59284ba95245d6d"
PIN = "0392384ea6bd3832b3e3dc9485bc068b46e8823f7217a54a15635b6b3bcdabba"
MANIFEST = "138044ecdc5cd598042355e4b7ae1312181af60fc2b0e23a48235a004fafe3fb"
CANDIDATE = "runs/k24d-0392384ea6/source/"
PKG = "src/mle_rec/"


def check(ok, message):
    if not ok:
        raise ValueError(message)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def git(*args):
    return subprocess.check_output(["git", "-c", "core.fsmonitor=false", *args], cwd=ROOT)


def compare_git(files, archive):
    tree = {p: meta.split()[2] for entry in git("ls-tree", "-rz", REV).decode().split("\0") if entry
            for meta,p in [entry.split("\t", 1)]}
    check(tree.keys() == files.keys(), "tracked set drift")
    verdict = {}
    for k,oid in tree.items():
        buf = archive.read(k)
        # Git's native object id is used only for comparing the original tracked bytes.
        if hashlib.sha1(b"blob %d\0" % len(buf) + buf).hexdigest() == oid:
            verdict[k] = "exact"
        else:
            committed = git("cat-file", "blob", oid)
            verdict[k] = ("eol_only" if committed.replace(b"\r\n", b"\n") ==
                          buf.replace(b"\r\n", b"\n") else "different")
    return verdict


def describe(k, adopted):
    if k in adopted:
        return "candidate_input"
    if re.match(r"^p\d+\w*/", k):
        return "historical_layer"
    if k.startswith(("tests/", "acceptance/")):
        return "retain_checks"
    if k.startswith(("docs/", "README")):
        return "retain_documentation"
    if k.startswith("ops/"):
        return "review_operations"
    if k.startswith(("dynamics/", "calibration/", "configs/")):
        return "retain_compatibility"
    return "review_root"


def csv_data(header, rows):
    stream = io.StringIO(newline="")
    writer = csv.writer(stream, lineterminator="\n")
    writer.writerow(header)
    writer.writerows(rows)
    return stream.getvalue().encode("utf-8")


def symbols(text):
    return {n.name for n in ast.parse(text).body
            if isinstance(n,(ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef))
            and not n.name.startswith("_")}


def inspect(archive, manifest):
    def text(k):
        return archive.read(k).decode("utf-8-sig")
    files = {k:v[1] for k,v in manifest["files"].items() if not k.startswith("runs/")}
    git_modes = compare_git(files, archive)
    candidate = json.loads(text(CANDIDATE+"docs/p201/candidate-a.json"))["files"]
    chosen, mapping, dependencies = {}, [], []
    for path,h in sorted(candidate.items()):
        matches = sorted(k for k,v in files.items() if h == v and
                         (k == path or re.fullmatch(r"p\d+\w*/"+re.escape(path), k)))
        check(matches, "unresolved candidate path: "+path)
        source = path if path in matches else matches[0]
        status = "same" if source==path else "changed" if path in files else "absent"
        chosen[source] = path
        removed = added = set()
        if path.endswith(".py"):
            before = symbols(text(path)) if path in files else set()
            after = symbols(text(source))
            removed,added = before-after,after-before
        mapping.append([path,status,source,git_modes[source],h,"|".join(matches),
                        "|".join(sorted(removed)), "|".join(sorted(added))])
    inventory = [[k,describe(k,chosen),chosen.get(k,""),git_modes[k],h] for k,h in sorted(files.items())]
    for k in sorted(files):
        if not k.endswith(".py"):
            continue
        body = text(k)
        tree = ast.parse(body)
        imports = set()
        for n in ast.walk(tree):
            if isinstance(n,ast.Import):
                imports.update(a.name for a in n.names)
            if isinstance(n,ast.ImportFrom):
                imports.update("."*n.level + (n.module or a.name) for a in n.names)
        def refs(pattern):
            return "|".join(str(i) for i,line in enumerate(body.splitlines(),1)
                            if re.search(pattern,line,re.I))
        base = manifest["builders"].get(k,"")
        dependencies.append([k,chosen.get(k,""),len(body.splitlines()),base,
                             manifest["pins"].get(base,""),refs(r"runs[/\\]|[\x22']runs[\x22']"),
                             refs(r"\b[a-z]:[/\\]"),refs(r"\.pinned\(|[0-9a-f]{64}"),
                             "|".join(sorted(imports))])
    print("tracked",len(files),Counter(git_modes.values()),Counter(x[1] for x in inventory))
    print("candidate",len(mapping),Counter(x[1] for x in mapping), Counter(x[3] for x in mapping))
    print("layers",Counter(x[2].split("/")[0] for x in mapping if x[1]!="same"))
    print("git mismatch",[(x[2],x[3]) for x in mapping if x[3]!="exact"])
    print("root symbols",[(x[0],x[6]) for x in mapping if x[6]])
    print("python",len(dependencies),"ops runs/absolute/pins",
          [sum(bool(x[i]) for x in dependencies if x[0].startswith("ops/")) for i in [5,6,7]])
    return {
        "inventory.csv":csv_data(["path","disposition","p24b_target","git_bytes","sha256"],inventory),
        "source_map.csv":csv_data(["p24b_target","root_state","matching_path","git_bytes",
             "sha256","all_matches","root_only_public_symbols","candidate_only_public_symbols"],mapping),
        "dependencies.csv":csv_data(["path","p24b_target","lines","builder_base","base_manifest_pin",
             "runs_lines","drive_path_lines","pin_hint_lines","static_import_modules"],dependencies)}


def main():
    check(sys.flags.isolated and sys.dont_write_bytecode and sys.flags.no_site,"use -I -B -S")
    check(sys.argv[1:] in ([], ["--create"]), "unexpected arguments")
    raw = (BASE/"manifest.json").read_bytes()
    check(sha(raw)==MANIFEST,"manifest drift")
    m = json.loads(raw)
    check(m["head"]==REV and m["pins"][CANDIDATE[:-1]]==PIN,"revision drift")
    path = BASE/"sources.zip"
    check(sha(path.read_bytes())==m["zip_sha256"],"backup drift")
    with zipfile.ZipFile(path) as z:
        check(len(z.namelist())==len(m["files"]) and set(z.namelist())==m["files"].keys(),"entry drift")
        for key,(length,h) in m["files"].items():
            data = z.read(key)
            check(len(data)==length and sha(data)==h, "archive mismatch: "+key)
        for prefix,pin in m["pins"].items():
            data = z.read(prefix+"/docs/p201/candidate-a.json")
            check(sha(data)==pin,"pin drift")
            for target,h in json.loads(data)["files"].items():
                check(m["files"][prefix+"/"+target][1]==h, "snapshot drift: "+target)
        output = inspect(z,m)
    check(REPORT.resolve()==REPORT,"redirected report")
    for name,buf in output.items():
        dest = REPORT/name
        if sys.argv[1:]:
            with dest.open("xb") as f:
                f.write(buf)
        check(dest.read_bytes()==buf,"report mismatch: "+name)
    print("VERIFIED",len(m["files"]),"entries",len(m["pins"]),"source snapshots")


if __name__=="__main__":
    main()
