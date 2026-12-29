"""Build or check an offline source candidate from an explicit public allowlist."""
from argparse import ArgumentParser
from importlib.metadata import version
from pathlib import Path
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
MANIFEST = Path("docs/p14/candidate-r2.json")
sys.path.insert(0, str(ROOT/"src"))
from mle_rec.embedding import FILES, REVISION
from mle_rec.harness import environment
from mle_rec.workspace import git_environment
from mle_rec.schemas import dump, fingerprint, require, write
from mle_rec.skills import digest
from mle_rec.study_runner import read

PATTERNS = ("study_runner.py", "p7_final.py", "src/mle_rec/**/*.py", "src/mle_rec/**/*.sql",
            "benchmarks/recommendation/**/*.py", "benchmark_p7/*.py", "backbone/*.py", "backbone/score.json", "configs/studies/*.json",
            "configs/benchmarks/p7.json", "configs/benchmarks/p9_reply.json", "configs/benchmarks/p10.json",
            "docs/p7/benchmark_manifest.json",
            "docs/p7/baseline_results.csv", "tests/test_p14.py",
            *(f"acceptance/{name}.py" for name in ("p8_campaign","p9_campaign","p10_retrieval","p11_sources",
                                                  "p13_actions","p14_study","p14_rc")))


def candidate(base=ROOT):
    files = {}
    for pattern in PATTERNS:
        matches = sorted(base.glob(pattern))
        require(matches, "missing resource "+pattern)
        for path in matches:
            require(path.is_file() and path.resolve()==path.absolute(), "unexpected resource link")
            files[path.relative_to(base).as_posix()] = fingerprint(path)
    return dict(version="p7-v15", files=files, environment=environment(),
                packages={p:version(p) for p in ("torch","numpy","filelock","PyYAML","pytest")},
                git=subprocess.check_output(["git","--version"],env=git_environment(),text=True).strip(),
                optional_encoder=dict(revision=REVISION, required_files=FILES),
                scope="CPU scripted development only. External resources not bundled.")


def copy_code(target, manifest):
    target.mkdir(parents=True,exist_ok=False)
    for name,sha in manifest["files"].items():
        dest = target/name
        dest.parent.mkdir(parents=True,exist_ok=True)
        shutil.copyfile(ROOT/name,dest)
        require(fingerprint(dest)==sha,"copy drift")
    require(candidate(target)==manifest,"incomplete reconstruction")


if __name__=="__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--create",action="store_true")
    parser.add_argument("--rebuild",type=Path)
    args = parser.parse_args()
    path = ROOT/MANIFEST
    manifest = candidate()
    if args.create:
        require(not path.exists() and not args.rebuild,"new manifest only")
        path.parent.mkdir(parents=True,exist_ok=True)
        write(path,dump(manifest))
    require(read(path)==manifest,"candidate drift")
    if args.rebuild:
        copy_code(args.rebuild,manifest)
        (args.rebuild/"docs/p14").mkdir()
        write(args.rebuild/MANIFEST,dump(manifest))
    print(len(manifest["files"]),"verified",digest(manifest))
