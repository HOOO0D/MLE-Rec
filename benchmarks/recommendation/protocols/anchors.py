"""Map the immutable P7 manifest to the reorganized recommendation sources."""
from mle_rec.schemas import fingerprint, require
from ..adapter import BASE, PREPARE, PROJECT

CONFIG = "configs/benchmarks/p7.json"
MOVED = {
    "backbone/amazon.py": "backbones/amazon.py",
    "backbone/bpr_mf.py": "backbones/bpr_mf.py",
    "backbone/train.py": "training/train.py",
    "benchmark_p7/prepare.py": "datasets/prepare.py",
    "benchmark_p7/evaluate.py": "evaluation/evaluate.py",
    "benchmark_p7/__init__.py": "protocols/__init__.py",
    "benchmark_p7/check.py": "protocols/check.py",
    "benchmark_p7/report.py": "protocols/report.py",
    "benchmark_p7/calibrate.py": "protocols/calibrate.py",
}
# Only the import/path dependent support modules changed. Pin both revisions.
REVISED = {
    "benchmark_p7/prepare.py": (
        "dce99f7d02bb963a4248e97aafa1df9e0f16891962056da6c9068d7f5c9e8f21",
        "2cca8f6b375e4a351e08ad651e36216651c2707d9f44d0e5cbb9cde6bf7d9df9",
    ),
    "benchmark_p7/check.py": (
        "bd49352a38acb1ad71df30365208bb3d2ccd5c0657c56604a2a56ef7b59848af",
        "67b9ab1b05f5e0c85dd59397bbe7f4c6c82121112606d002872dca04a3df83c7",
    ),
    "benchmark_p7/report.py": (
        "e74c8b9196a846a353ffaea94413a0997b255bc90809594a27a150d036ab521b",
        "914b03555b6ab10280d829aae8474237c498614bd50e7a110bda92442e0a6ad7",
    ),
    "benchmark_p7/calibrate.py": (
        "6c64db95544003ea581f37930f6cbd9ea581987fcccaf18d51ba1b17c9e13638",
        "808b29fda471d0bc91d14d7b4f23e9deb015ff54e468cd6a5c13bb640d84cea3",
    ),
}


def original_protocol(protocol, *, synthetic=False):
    """Compare a copy against P7. Never rewrite a task or a historical receipt."""
    old, current = REVISED["benchmark_p7/prepare.py"]
    supplied = protocol.get("prepare_sha256")
    require(fingerprint(PREPARE) == current and
            (supplied == current or (not synthetic and supplied == old)), "unexpected P7 preparation")
    return dict(protocol, prepare_sha256=old)


def verify_sources(original):
    """Return only current, verified paths for a new snapshot."""
    require(set(original) == set(MOVED) | {CONFIG}, "unexpected P7 inventory")
    verified = {}
    for name, digest in original.items():
        path = PROJECT / CONFIG if name == CONFIG else BASE / MOVED[name]
        old, current = REVISED.get(name, (digest, digest))
        require(path.resolve() == path and path.is_file() and path.stat().st_nlink == 1
                and digest == old and fingerprint(path) == current, "P7 source drift")
        verified[path.relative_to(PROJECT).as_posix()] = current
    return verified


def report_sources():
    """Inventory used by both the development report and its independent reader."""
    from mle_rec.package_files import package_files

    files = {CONFIG: PROJECT / CONFIG}
    files.update({name: path for name, path in package_files().items()
                  if name.startswith("benchmarks/recommendation/")})
    return {name: fingerprint(path) for name, path in files.items()}


def verify_report(primary, protocol):
    sources = primary["source_sha256"]
    if set(sources) == set(MOVED) | {CONFIG}:
        verify_sources(sources)
        expected = original_protocol(protocol)
    else:
        require(sources == report_sources(), "P7 report source drift")
        expected = protocol
    require(primary["protocol"] == expected, "P7 report protocol drift")
