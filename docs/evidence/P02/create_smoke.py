"""P02 Gate B only. stdin is the Gate A identity digest and the pinned 134 bytes."""

import hashlib
import json
import os
import stat
import sys
from contextlib import ExitStack
from pathlib import Path

SCRIPT = "fd655600a8de56840df9aeb69ee7bcab2ae9b33a88bbe6c26f9935392a8dc062"
FOLDER = "labmoor-qualification"
FILE = "smoke.py"
RUNNER = ".labmoor-runner-v1"


def require(condition):
    if not condition:
        raise ValueError


def absent(parent, name):
    try:
        os.stat(name, dir_fd=parent, follow_symlinks=False)
    except FileNotFoundError:
        return
    raise FileExistsError


def verify(fd, parent, name, device, kind, mode):
    info = os.fstat(fd)
    current = os.stat(name, dir_fd=parent, follow_symlinks=False)
    require(os.path.samestat(info, current) and info.st_dev == device)
    require(info.st_uid == os.getuid() and info.st_mode == (kind | mode))
    if kind == stat.S_IFREG:
        require(info.st_nlink == 1)
    return info


def identity(path, home):
    uid = os.getuid()
    require(sys.platform == "linux" and uid == os.geteuid() != 0)
    require(home.st_uid == uid and not home.st_mode & 0o022)
    boot = Path("/proc/sys/kernel/random/boot_id").read_text("ascii").strip()
    exe = Path("/usr/bin/python3.12")
    require(Path("/usr/bin/python3").resolve(strict=True) == exe)
    require(Path(sys.executable).resolve(strict=True) == exe and exe.samefile("/proc/self/exe"))
    with os.fdopen(os.open(exe, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as stream:
        info = os.fstat(stream.fileno())
        require(os.path.samestat(info, exe.lstat()) and stat.S_ISREG(info.st_mode))
        require(info.st_uid == 0 and info.st_nlink == 1 and info.st_size <= 128 * 1024 * 1024)
        require(os.access(exe, os.X_OK) and not info.st_mode & 0o6022)
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
        require(os.fstat(stream.fileno()).st_ctime_ns == info.st_ctime_ns)
    fields = [
        uid,
        boot,
        str(path),
        home.st_dev,
        stat.S_IMODE(home.st_mode),
        sys.version.split()[0],
        str(exe),
        digest,
        info.st_dev,
        info.st_size,
        stat.S_IMODE(info.st_mode),
    ]
    raw = json.dumps(fields, separators=(",", ":")).encode("ascii")
    return hashlib.sha256(raw).hexdigest().encode("ascii")


def create(request, report):
    script = request[64:]
    require(len(script) == 134 and hashlib.sha256(script).hexdigest() == SCRIPT)
    report["stage"] = "identity"
    path = Path(os.environ["HOME"])
    require(path.resolve(strict=True) == path)
    with ExitStack() as stack:

        def acquire(name, flags, parent=None):
            fd = os.open(name, flags | os.O_NOFOLLOW, 0o600, dir_fd=parent)
            stack.callback(os.close, fd)
            return fd

        base = acquire(path, os.O_RDONLY | os.O_DIRECTORY)
        home = os.fstat(base)
        dev = home.st_dev
        mode = stat.S_IMODE(home.st_mode)
        verify(base, None, path, dev, stat.S_IFDIR, mode)
        require(identity(path, home) == request[:64])
        report["stage"] = "absence"
        absent(base, RUNNER)
        absent(base, FOLDER)
        report["stage"] = "mkdir"
        os.mkdir(FOLDER, 0o700, dir_fd=base)
        report["created"].append("directory")
        first = os.stat(FOLDER, dir_fd=base, follow_symlinks=False)
        folder = acquire(FOLDER, os.O_RDONLY | os.O_DIRECTORY, base)
        directory = verify(folder, base, FOLDER, dev, stat.S_IFDIR, 0o700)
        require(os.path.samestat(first, directory))
        report["directory"] = [dev, directory.st_ino, directory.st_uid, directory.st_mode]
        report["stage"] = "open"
        absent(base, RUNNER)
        fd = acquire(FILE, os.O_WRONLY | os.O_CREAT | os.O_EXCL, folder)
        report["created"].append("file")
        info = verify(fd, folder, FILE, dev, stat.S_IFREG, 0o600)
        require(info.st_size == 0)
        report["file"] = [dev, info.st_ino, info.st_uid, info.st_mode]
        report["stage"] = "write"
        report["written"] = os.write(fd, script)
        require(report["written"] == 134)
        report["stage"] = "sync"
        for name, handle in (("file", fd), ("directory", folder), ("home", base)):
            os.fsync(handle)
            report["synced"].append(name)

        report["stage"] = "readback"
        reader = acquire(FILE, os.O_RDONLY | os.O_NONBLOCK, folder)
        before = verify(reader, folder, FILE, dev, stat.S_IFREG, 0o600)
        require(os.path.samestat(info, before) and before.st_size == 134)
        data = os.read(reader, 135)
        require(data == script)
        report["sha256"] = hashlib.sha256(data).hexdigest()
        final = verify(reader, folder, FILE, dev, stat.S_IFREG, 0o600)
        require(final.st_ctime_ns == before.st_ctime_ns and final.st_size == len(data))
        report["links"] = final.st_nlink
        verify(folder, base, FOLDER, dev, stat.S_IFDIR, 0o700)
        verify(base, None, path, dev, stat.S_IFDIR, mode)
        absent(base, RUNNER)
        report["runner_absent"] = True
    report["stage"] = "complete"


def main():
    os.umask(0o077)
    report = dict(ok=False, stage="input", created=[], synced=[])
    try:
        create(sys.stdin.buffer.read(199), report)
        report["ok"] = True
    except (OSError, ValueError, RuntimeError, KeyError) as exc:
        report["error"] = type(exc).__name__
    print(json.dumps(report, sort_keys=True, separators=(",", ":")))


if __name__ == "__main__":
    main()
