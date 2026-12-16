"""Proposed fixed p10 read-only payload. No connection code or Runner imports."""

import hashlib
import json
import os
import re
import selectors
import stat
import sys
import time
import uuid
from pathlib import Path


def metadata(info):
    return {"uid": info.st_uid, "mode": stat.S_IMODE(info.st_mode), "device": info.st_dev}


def filesystem(mounts, mount_id, device):
    # Filter in this process. Never return mount paths, options or sources.
    remaining = 1024 * 1024
    while remaining:
        line = mounts.readline(remaining + 1)
        if not line or len(line) > remaining:
            break
        remaining -= len(line)
        if not line.startswith(mount_id + b" "):
            continue
        fields, _, tail = line.partition(b" - ")
        head, detail = fields.split(), tail.split()
        if (
            not line.endswith(b"\n")
            or len(head) < 6
            or head[2] != device
            or len(detail) < 3
            or not re.fullmatch(rb"[A-Za-z0-9_.-]{1,32}", detail[0])
        ):
            break
        return detail[0].decode("ascii")
    return "unknown"


def mount_type(path, info):
    fd = os.open(path, os.O_PATH | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        if not os.path.samestat(info, os.fstat(fd)):
            raise ValueError
        with open(f"/proc/self/fdinfo/{fd}", "rb") as stream:
            match = re.search(rb"^mnt_id:\s*([0-9]+)\n", stream.read(4096), re.MULTILINE)
        if not match:
            return "unknown"
        device = f"{os.major(info.st_dev)}:{os.minor(info.st_dev)}".encode("ascii")
        with open("/proc/self/mountinfo", "rb") as mounts:
            return filesystem(mounts, match[1], device)
    except FileNotFoundError:
        return "unknown"
    finally:
        os.close(fd)


def regular(path, owner, limit):
    try:
        info = path.lstat()
    except FileNotFoundError:
        return {"status": "absent"}
    if (
        not stat.S_ISREG(info.st_mode)
        or info.st_uid != owner
        or info.st_nlink != 1
        or info.st_mode & 0o6022
        or info.st_size > limit
        or path.resolve(strict=True) != path
    ):
        return {"status": "unsafe"}
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as stream:
        if not os.path.samestat(info, os.fstat(fd)):
            raise ValueError
        prefix = stream.read(4)
        digest = hashlib.sha256(prefix)
        length = len(prefix)
        while chunk := stream.read(65536):
            length += len(chunk)
            if length > limit:
                raise ValueError
            digest.update(chunk)
        final = os.fstat(fd)
        if length != info.st_size or final.st_ctime_ns != info.st_ctime_ns:
            raise ValueError
    return {
        **metadata(info),
        "status": "present",
        "size": length,
        "sha256": digest.hexdigest(),
        "elf": prefix == b"\x7fELF",
        "executable": os.access(path, os.X_OK),
    }


def directory(path, uid):
    try:
        info = path.lstat()
    except FileNotFoundError:
        return {"status": "absent"}
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != uid or info.st_mode & 0o077:
        return {"status": "unsafe"}
    return {**metadata(info), "status": "present", "filesystem": mount_type(path, info)}


def inspect():
    if sys.platform != "linux" or sys.version_info < (3, 11):
        raise ValueError
    uid = os.getuid()
    home = Path(os.environ["HOME"])
    if not uid or uid != os.geteuid() or home.resolve(strict=True) != home:
        raise ValueError
    info = home.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != uid or info.st_mode & 0o022:
        raise ValueError
    fs = os.statvfs(home)
    proc = Path("/proc/self")
    fields = (proc / "stat").read_bytes().rsplit(b") ", 1)[1].split()
    boot = uuid.UUID(Path("/proc/sys/kernel/random/boot_id").read_text("ascii").strip())
    if proc.stat().st_uid != uid or not boot.int or int(fields[19]) < 1:
        raise ValueError
    folder = home / "labmoor-qualification"
    qualification = directory(folder, uid)
    script = {"status": "unchecked"}
    if qualification["status"] == "present":
        script = regular(folder / "smoke.py", uid, 1048576)
    elif qualification["status"] == "absent":
        script = {"status": "absent"}
    system = Path("/usr/bin/python3").resolve(strict=True)
    if (
        not re.fullmatch(r"/usr/bin/python3\.[0-9]{2}", str(system))
        or system.name != f"python{sys.version_info.major}.{sys.version_info.minor}"
        or system != Path(sys.executable).resolve(strict=True)
        or not system.samefile(proc / "exe")
    ):
        raise ValueError
    return {
        "platform": sys.platform,
        "arch": os.uname().machine,
        "utc_seconds": int(time.time()),
        "uid": uid,
        "home": str(home),
        "home_metadata": {**metadata(info), "filesystem": mount_type(home, info)},
        "available_bytes": fs.f_bavail * fs.f_frsize,
        "read_only": bool(fs.f_flag & os.ST_RDONLY),
        "system_python": sys.version.split()[0],
        "system_path": str(system),
        "interpreter": regular(system, 0, 128 * 1024 * 1024),
        "boot": str(boot),
        "start_ticks": int(fields[19]),
        "parent_matches": int(fields[1]) == os.getppid(),
        "selector": selectors.DefaultSelector.__name__,
        "interfaces": {
            name: hasattr(os, name) for name in ("setsid", "pipe", "waitpid", "fsync", "replace")
        },
        "runner_root": directory(home / ".labmoor-runner-v1", uid),
        "qualification": qualification,
        "script": script,
    }


if __name__ == "__main__":
    try:
        result = json.dumps(inspect(), allow_nan=False, sort_keys=True)
        if len(result) > 8191:
            raise ValueError
    except (OSError, ValueError, KeyError, IndexError, RuntimeError):
        raise SystemExit(2) from None
    print(result)
