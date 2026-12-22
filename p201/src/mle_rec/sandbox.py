"""Linux-only, CPU-only job launcher. Never fall back to direct execution."""
import json
import math
import os
from pathlib import Path
import shutil
import stat
import subprocess
import sys
import tempfile


def require(condition, reason):
    if not condition:
        raise RuntimeError(reason)


def launch(stage: Path, output: Path, timeout: float):
    require(sys.platform == "linux" and os.geteuid() != 0, "requires non-root Linux")
    env = dict(PATH="/usr/bin:/bin", XDG_RUNTIME_DIR=f"/run/user/{os.getuid()}")
    cmd = ["systemd-run", "--user", "--quiet", "--wait", "--pipe", "--collect",
           "-p", "MemoryMax=5G", "-p", "MemorySwapMax=0", "-p", "TasksMax=64",
           "-p", "CPUQuota=200%", "-p", f"RuntimeMaxSec={math.ceil(timeout)}s",
           "-p", "KillMode=control-group", "-p", "TimeoutStopSec=2s",
           "/usr/bin/env", "-i", "PATH=/usr/bin:/bin", "/usr/bin/unshare",
           "--user", "--map-root-user", "--mount", "--propagation", "private",
           "--net", "--ipc", "--uts", "--pid", "--fork", "--kill-child",
           "/usr/bin/python3", "-I", "-B", str(Path(__file__).resolve()),
           str(stage.resolve()), str(output.resolve()), sys.prefix, str(timeout)]
    subprocess.run(cmd, env=env, close_fds=True, stdin=subprocess.DEVNULL, check=True, timeout=timeout+5)


def mounted(stage: Path, output: Path, runtime: Path, timeout: float):
    cgroup = Path("/sys/fs/cgroup") / Path("/proc/self/cgroup").read_text().split("::")[1].strip().lstrip("/")
    limits = {name: (cgroup/name).read_text().strip() for name in
              ("memory.max", "memory.swap.max", "cpu.max", "pids.max")}
    cpu, period = limits["cpu.max"].split()
    require(int(limits["memory.max"]) <= 5*2**30 and int(limits["memory.swap.max"]) == 0 and
            int(limits["pids.max"]) <= 64 and int(cpu) <= 2*int(period), "cgroup limits missing")
    require([x.split(":")[0].strip() for x in Path("/proc/net/dev").read_text().splitlines()[2:]]
            == ["lo"], "network not private")
    def mount(*args):
        subprocess.run(["/usr/bin/mount", *args], env=dict(PATH="/usr/bin:/bin"),
                       close_fds=True, stdin=subprocess.DEVNULL, check=True)
    # A fresh proc view for namespace setup. It is never mounted in the guest.
    mount("-t", "proc", "proc", "/proc")
    root = stage.parent / "rootfs"
    root.mkdir()
    mount("-t", "tmpfs", "-o", "size=16m,nosuid,nodev", "tmpfs", root)

    def bind(path, name, device=False):
        dest = root / name
        dest.parent.mkdir(exist_ok=True, parents=True)
        if path.is_dir():
            dest.mkdir(exist_ok=True)
        else:
            dest.touch()
        mount("--bind", path, dest)
        mount("-o", "remount,bind,ro,nosuid" + ("" if device else ",nodev"), dest)

    bind(Path("/usr/lib/x86_64-linux-gnu"), "usr/lib/x86_64-linux-gnu")
    (root/"lib").symlink_to("usr/lib")
    if Path("/usr/lib64").is_dir():
        bind(Path("/usr/lib64"), "usr/lib64")
        (root/"lib64").symlink_to("usr/lib64")
    bind(Path("/usr/bin/setpriv"), "usr/bin/setpriv")
    bind(Path("/etc/ld.so.cache"), "etc/ld.so.cache")
    for name in ("null", "urandom", "random"):
        bind(Path("/dev")/name, "dev/"+name, True)
    require(runtime not in (Path("/"), Path("/usr")), "use a dedicated Python environment")
    bind(runtime / "lib", "runtime/lib")
    bind(runtime / "bin/python", "runtime/bin/python")
    bind(stage, "input")
    (root/"work").mkdir()
    mount("-t", "tmpfs", "-o", "size=512m,nosuid,nodev,noexec,mode=700", "tmpfs", root/"work")
    mount("-o", "remount,bind,ro,nosuid,nodev", root)
    cmd = ["/usr/bin/unshare", "--user", "--map-user=65534", "--map-group=65534",
           "--root="+str(root), "--wd=/work", "/usr/bin/setpriv", "--no-new-privs",
           "/runtime/bin/python", "-I", "-B", "/input/guard.py"]
    # No inherited control handles. stdin is closed and stdout/stderr go to the job log.
    env = dict(PATH="/runtime/bin", HOME="/nonexistent", TMPDIR="/work", CUDA_VISIBLE_DEVICES="",
               OMP_NUM_THREADS="1", OPENBLAS_NUM_THREADS="1", MKL_NUM_THREADS="1")
    with (output/"sandbox.log").open("xb") as log:
        child = subprocess.run(cmd, stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT,
                               env=env, close_fds=True, timeout=timeout)
    work = root/"work"
    for name in ("guard.json", "error.json", "output.json", "weights.pt", "gradients.json",
                 "epochs.jsonl", "diagnostics.json", "scores.bin"):
        path = work/name
        if not path.is_symlink() and path.exists():
            require(stat.S_ISREG(path.lstat().st_mode), "invalid result type")
            with path.open("rb") as src, (output/name).open("xb") as dst:
                shutil.copyfileobj(src, dst)
    require(child.returncode == 0, "sandbox job failed")
    proof = json.loads((output/"guard.json").read_text())
    require(proof["uid"] == 65534 and proof["blocked"] and proof["no_new_privs"], "guard failed")
    (output/"isolation.json").write_text(json.dumps(dict(cgroup=limits, network="lo", **proof)))


def check():
    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp)
        stage = base/"input"
        stage.mkdir()
        shutil.copyfile(Path(__file__).with_name("guard.py"), stage/"guard.py")
        try:
            launch(stage, base, 35)
        except Exception:
            if (base/"sandbox.log").exists():
                print((base/"sandbox.log").read_text(errors="replace")[-1200:], file=sys.stderr)
            raise
        return json.loads((base/"isolation.json").read_text())


if __name__ == "__main__":
    if len(sys.argv) == 1:
        print(check())
    else:
        mounted(Path(sys.argv[1]), Path(sys.argv[2]), Path(sys.argv[3]), float(sys.argv[4]))
