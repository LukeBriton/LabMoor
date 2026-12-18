"""Fixed trusted CPU import check, separate from metadata collection."""

import os
import subprocess
from pathlib import Path
from secrets import token_hex
from threading import Thread
from typing import BinaryIO

from ..private import Problem, Record, decode, encode, require
from ..snapshot.policy import hash_bytes
from .observe import paths

TIMEOUT_SECONDS = 10
OUTPUT_LIMIT = 4096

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
    try:
        mod=importlib.import_module(name)
    except SystemExit:
        raise SystemExit(12) from None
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
            stderr=subprocess.PIPE,
        )
    except OSError as exc:
        raise Problem("INTERPRETER_UNAVAILABLE", 5) from exc
    output: dict[str, bytes] = {}

    def read(stream: BinaryIO, label: str) -> None:
        try:
            with stream:
                data = stream.read(OUTPUT_LIMIT + 1)
                output[label] = data
                if len(data) > OUTPUT_LIMIT:
                    proc.kill()
        except OSError:
            # Missing pipe data must never be interpreted as clean EOF.
            return

    assert proc.stdout and proc.stderr
    readers = [
        Thread(target=read, args=(pipe, label), daemon=True)
        for pipe, label in ((proc.stdout, "out"), (proc.stderr, "err"))
    ]
    try:
        for reader in readers:
            reader.start()
        proc.wait(timeout=TIMEOUT_SECONDS)
    except subprocess.TimeoutExpired as exc:
        raise Problem("VALIDATION_TIMEOUT", 5) from exc
    finally:
        try:
            if proc.poll() is None:
                proc.kill()
                proc.wait(timeout=2)
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise Problem("VALIDATION_CLEANUP_UNCONFIRMED", 5) from exc
        finally:
            for reader in readers:
                if reader.ident is not None:
                    reader.join(1)
        require(not any(r.is_alive() for r in readers), "VALIDATION_CLEANUP_UNCONFIRMED", 5)
    require(len(output) == 2, "VALIDATION_INCOMPLETE", 5)
    require(
        all(len(data) <= OUTPUT_LIMIT for data in output.values()), "VALIDATION_OUTPUT_LIMIT", 5
    )
    require(proc.returncode != 10, "RUNTIME_MISMATCH", 5)
    require(proc.returncode != 11, "IMPORT_ORIGIN", 5)
    require(proc.returncode == 0, "IMPORT_FAILED", 5)
    require(not output["err"], "VALIDATION_STDERR", 5)
    expected = dict(runtime=d["target"], imports=d["imports"], smoke=hash_bytes(b"labmoor-cpu-v1"))
    require(output["out"] == encode(expected) + b"\n", "INVALID_VALIDATION", 5)
    return decode(output["out"])
