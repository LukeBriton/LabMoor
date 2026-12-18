"""Fixed trusted CPU import check, separate from metadata collection."""

import os
import subprocess
from pathlib import Path
from secrets import token_hex
from threading import Thread

from ..private import Problem, Record, decode, encode, require
from ..snapshot.policy import hash_bytes
from .observe import paths

SCRIPT = r"""
import hashlib, importlib.util, json, os, platform, sys, sysconfig
from pathlib import Path
exe,site,modules,target=json.loads(sys.argv[1])
runtime=dict(python=platform.python_version(),
             abi=sysconfig.get_config_var("SOABI") or sys.implementation.cache_tag,
             platform=sysconfig.get_platform())
if (runtime!=target or sys.implementation.name!="cpython"
        or not os.path.samefile(exe,sys.executable)):
    raise SystemExit(10)
def guard(event,args):
    if event.startswith(("subprocess.","socket.","os.exec","os.spawn","os.fork")) or event in (
        "os.system","os.posix_spawn","os.remove","os.rename","os.mkdir","os.rmdir",
        "os.symlink","os.link","os.chmod","os.truncate"):
        raise PermissionError
    if event=="open" and args[2] & (os.O_WRONLY|os.O_RDWR|os.O_CREAT|os.O_TRUNC|os.O_APPEND):
        raise PermissionError
sys.addaudithook(guard)
sys.path.append(site)
for name in modules:
    spec=importlib.util.find_spec(name)
    expected=Path(site)/(name+".py")
    if not expected.exists():
        expected=Path(site)/name/"__init__.py"
    if not spec or not spec.origin or Path(spec.origin)!=expected:
        raise SystemExit(11)
    mod=importlib.import_module(name)
    if Path(mod.__file__)!=expected:
        raise SystemExit(11)
smoke=hashlib.sha256(b"labmoor-cpu-v1").hexdigest()
sys.stdout.buffer.write(json.dumps(dict(runtime=runtime,imports=modules,smoke=smoke),sort_keys=True,
                                    separators=(",",":")).encode()+b"\n")
"""


def validate(d: Record, prefix: Path | None) -> Record:
    root, exe, site = paths(d["environment"], prefix)
    payload = encode([str(exe), str(site), d["imports"], d["target"]]).decode()
    env = {key: os.environ[key] for key in ("SystemRoot", "WINDIR") if key in os.environ}
    env.update(LC_ALL="C", CUDA_VISIBLE_DEVICES="", OMP_NUM_THREADS="1")
    require(d["accelerator"] == "cpu", "GPU_UNVERIFIED", 3)
    try:
        proc = subprocess.Popen(
            [
                str(exe),
                "-I",
                "-B",
                "-S",
                "-X",
                "pycache_prefix=" + str(root / token_hex(16)),
                "-c",
                SCRIPT,
                payload,
            ],
            cwd=root,
            shell=False,
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
        )
    except OSError as exc:
        raise Problem("INTERPRETER_UNAVAILABLE", 5) from exc
    output = []

    def read() -> None:
        assert proc.stdout
        with proc.stdout as stream:
            data = stream.read(4097)
            if len(data) > 4096:
                proc.kill()
            output.append(data)

    reader = Thread(target=read, daemon=True)
    try:
        reader.start()
        proc.wait(timeout=10)
    except subprocess.TimeoutExpired as exc:
        raise Problem("VALIDATION_TIMEOUT", 5) from exc
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait(timeout=2)
        reader.join(1)
    require(proc.returncode != 10, "RUNTIME_MISMATCH", 5)
    require(proc.returncode != 11, "IMPORT_ORIGIN", 5)
    require(
        proc.returncode == 0 and len(output) == 1 and len(output[0]) <= 4096, "IMPORT_FAILED", 5
    )
    expected = dict(runtime=d["target"], imports=d["imports"], smoke=hash_bytes(b"labmoor-cpu-v1"))
    require(output[0] == encode(expected) + b"\n", "INVALID_VALIDATION", 5)
    return decode(output[0])
