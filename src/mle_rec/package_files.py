"""Identify source files for environment fingerprints and frozen study archives."""
from pathlib import Path


def package_files():
    """Package-relative POSIX keys keep sibling filenames distinct across machines."""
    root = Path(__file__).parent
    files = {}

    def collect(directory, base, prefix):
        for path in sorted(directory.iterdir()):
            if path.resolve() != path.absolute():
                raise ValueError("aliased package path")
            if path.is_dir():
                if path.name != "__pycache__":
                    collect(path, base, prefix)
            elif path.suffix.lower() in (".py", ".sql") or path.name == "score.json":
                name = prefix + path.relative_to(base).as_posix()
                if not path.is_file() or path.stat().st_nlink != 1:
                    raise ValueError("invalid package source")
                files[name] = path

    collect(root, root, "")
    benchmark = root.parents[1] / "benchmarks" / "recommendation"
    if benchmark.is_dir():
        if benchmark.resolve() != benchmark.absolute():
            raise ValueError("aliased benchmark")
        collect(benchmark, benchmark, "benchmarks/recommendation/")
    return files
