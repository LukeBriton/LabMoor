"""P02 Gate C only. Two identity digests followed by the fixed inert p02.1 archive."""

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
DIGEST = "8380607b71680ca31bb9e78b7923054c2336dfec85f1ec49ad789fc0e7103bad"
ARCHIVE = DIGEST + ".pyz"
SIZE = 34612
INPUT = 128 + SIZE


def require(condition):
    if not condition:
        raise ValueError


def require_absent(parent):
    try:
        os.stat(RUNNER, dir_fd=parent, follow_symlinks=False)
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
    return binding(fields)


def binding(fields):
    raw = json.dumps(fields, separators=(",", ":")).encode("ascii")
    return hashlib.sha256(raw).hexdigest().encode("ascii")


def entry(info):
    return [info.st_dev, info.st_ino, info.st_uid, info.st_mode]


def snapshot(info):
    return entry(info), info.st_size, info.st_ctime_ns, info.st_mtime_ns


def gate_b(base, dev, expected):
    with ExitStack() as stack:
        folder = acquire(stack, FOLDER, os.O_RDONLY | os.O_DIRECTORY, base)
        directory = verify(folder, base, FOLDER, dev, stat.S_IFDIR, 0o700)
        named = os.stat(FILE, dir_fd=folder, follow_symlinks=False)
        require(binding([entry(directory), entry(named)]) == expected)
        reader = acquire(stack, FILE, os.O_RDONLY | os.O_NONBLOCK | os.O_NOATIME, folder)
        before = verify(reader, folder, FILE, dev, stat.S_IFREG, 0o600)
        require(snapshot(before) == snapshot(named) and before.st_size == 134)
        data = os.read(reader, 135)
        require(len(data) == 134 and hashlib.sha256(data).hexdigest() == SCRIPT)
        final = verify(reader, folder, FILE, dev, stat.S_IFREG, 0o600)
        require(snapshot(before) == snapshot(final))
        current = verify(folder, base, FOLDER, dev, stat.S_IFDIR, 0o700)
        require(snapshot(directory) == snapshot(current))
        return snapshot(directory), snapshot(final)


def acquire(stack, name, flags, parent=None):
    fd = os.open(name, flags | os.O_NOFOLLOW, 0o600, dir_fd=parent)
    stack.callback(os.close, fd)
    return fd


def install(request, report):
    data = request[128:]
    require(len(request) == INPUT and hashlib.sha256(data).hexdigest() == DIGEST)
    report["input_bytes"] = len(request)
    report["stage"] = "identity"
    path = Path(os.environ["HOME"])
    require(path.resolve(strict=True) == path)
    with ExitStack() as stack:
        base = acquire(stack, path, os.O_RDONLY | os.O_DIRECTORY)
        home = os.fstat(base)
        dev = home.st_dev
        mode = stat.S_IMODE(home.st_mode)
        verify(base, None, path, dev, stat.S_IFDIR, mode)
        require(identity(path, home) == request[:64])
        report["stage"] = "gate_b"
        original = gate_b(base, dev, request[64:128])
        report["stage"] = "absence"
        require_absent(base)
        verify(base, None, path, dev, stat.S_IFDIR, mode)
        report["stage"] = "mkdir"
        os.mkdir(RUNNER, 0o700, dir_fd=base)
        report["created"].append("root")
        first = os.stat(RUNNER, dir_fd=base, follow_symlinks=False)
        root = acquire(stack, RUNNER, os.O_RDONLY | os.O_DIRECTORY, base)
        directory = verify(root, base, RUNNER, dev, stat.S_IFDIR, 0o700)
        require(snapshot(first) == snapshot(directory))
        report["root"] = entry(directory)
        report["stage"] = "open"
        fd = acquire(stack, ARCHIVE, os.O_WRONLY | os.O_CREAT | os.O_EXCL, root)
        report["created"].append("archive")
        info = verify(fd, root, ARCHIVE, dev, stat.S_IFREG, 0o600)
        require(info.st_size == 0)
        report["archive"] = entry(info)
        report["stage"] = "write"
        populated = verify(root, base, RUNNER, dev, stat.S_IFDIR, 0o700)
        report["written"] = os.write(fd, data)
        require(report["written"] == SIZE)
        report["stage"] = "sync"
        for name, handle in (("archive", fd), ("root", root), ("home", base)):
            os.fsync(handle)
            report["synced"].append(name)

        report["stage"] = "readback"
        written = verify(fd, root, ARCHIVE, dev, stat.S_IFREG, 0o600)
        require(written.st_size == SIZE)
        reader = acquire(stack, ARCHIVE, os.O_RDONLY | os.O_NONBLOCK, root)
        before = verify(reader, root, ARCHIVE, dev, stat.S_IFREG, 0o600)
        require(snapshot(written) == snapshot(before))
        actual = os.read(reader, SIZE + 1)
        digest = hashlib.sha256(actual).hexdigest()
        require(actual == data and digest == DIGEST)
        report["read_bytes"] = len(actual)
        report["sha256"] = digest
        report["stage"] = "recheck"
        require(gate_b(base, dev, request[64:128]) == original)
        report["gate_b_unchanged"] = True
        final = verify(reader, root, ARCHIVE, dev, stat.S_IFREG, 0o600)
        require(snapshot(final) == snapshot(before))
        report["links"] = final.st_nlink
        current = verify(root, base, RUNNER, dev, stat.S_IFDIR, 0o700)
        require(snapshot(current) == snapshot(populated))
        verify(base, None, path, dev, stat.S_IFDIR, mode)
    report["stage"] = "complete"


def main():
    os.umask(0o077)
    report = dict(ok=False, stage="input", created=[], synced=[])
    try:
        install(sys.stdin.buffer.read(INPUT + 1), report)
        report["ok"] = True
    except (OSError, ValueError, RuntimeError, KeyError) as exc:
        report["error"] = type(exc).__name__
    print(json.dumps(report, sort_keys=True, separators=(",", ":")))


if __name__ == "__main__":
    main()
