"""Proposed one-shot, read-only residual inventory for the three approved Attempts."""

import hashlib
import json
import os
import re
import stat
import sys
from contextlib import ExitStack
from pathlib import Path
from uuid import UUID

PACKAGE = "8380607b71680ca31bb9e78b7923054c2336dfec85f1ec49ad789fc0e7103bad"
SCRIPT = "fd655600a8de56840df9aeb69ee7bcab2ae9b33a88bbe6c26f9935392a8dc062"
ARCHIVE = PACKAGE + ".pyz"
CASES = ("disconnect", "lost-ack", "cancel")


def check(ok):
    if not ok:
        raise ValueError


def encode(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("ascii")


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def decode_request(raw):
    check(len(raw) <= 1024)
    request = json.loads(raw)
    check(encode(request) + b"\n" == raw and set(request) == {"account", "created", "attempts"})
    check(type(request["created"]) is list and len(request["created"]) == 4)
    check(type(request["attempts"]) is list and len(request["attempts"]) == 3)
    hashes = [request["account"], *request["created"]]
    names = set()
    for name, digest in request["attempts"]:
        key = UUID(name)
        check(str(key) == name and key.version == 4)
        names.add(name)
        hashes.append(digest)
    check(len(names) == 3 and all(re.fullmatch("[0-9a-f]{64}", h) for h in hashes))
    return request


def entry(info):
    return [info.st_dev, info.st_ino, info.st_uid, info.st_mode]


def snapshot(info):
    return [*entry(info), info.st_nlink, info.st_size, info.st_ctime_ns, info.st_mtime_ns]


def process(saved):
    pid = saved["pid"]
    check(saved["uid"] == os.getuid() and type(pid) is int and 1 < pid < 2**31)
    check(type(saved["start"]) is int and saved["start"] > 0)
    try:
        folder = Path("/proc") / str(pid)
        if folder.stat().st_uid != saved["uid"]:
            return "different"
        with (folder / "stat").open("rb", buffering=0) as stream:
            raw = stream.read(4097)
        check(len(raw) <= 4096 and int(raw.split(b" ", 1)[0]) == pid)
        start = int(raw.rsplit(b") ", 1)[1].split()[19])
        return "present" if start == saved["start"] else "different"
    except FileNotFoundError:
        return "absent"


def inventory(request, result):
    uid = os.getuid()
    check(sys.platform == "linux" and uid == os.geteuid() != 0)
    path = Path(os.environ["HOME"])
    check(path.is_absolute() and path.resolve(strict=True) == path)
    with open("/proc/sys/kernel/random/boot_id", "rb", buffering=0) as stream:
        boot = stream.read(38).decode("ascii").strip()
    check(str(UUID(boot)) == boot)
    with ExitStack() as stack:
        flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_NOATIME
        home = os.open(path, flags | os.O_DIRECTORY)
        stack.callback(os.close, home)
        base = os.fstat(home)
        check(base.st_uid == uid and not base.st_mode & 0o022)
        device = base.st_dev
        account = [
            uid,
            boot,
            str(path),
            device,
            stat.S_IMODE(base.st_mode),
            sys.version.split()[0],
            sys.executable,
        ]
        check(sha(encode(account)) == request["account"])
        opened = []

        def acquire(parent, name, label, limit=None, known=None):
            result["stage"] = label
            info = os.stat(name, dir_fd=parent, follow_symlinks=False)
            check(info.st_dev == device and info.st_uid == uid)
            check(info.st_mode == (stat.S_IFDIR | 0o700 if limit is None else stat.S_IFREG | 0o600))
            if known is not None:
                check(sha(encode(entry(info))) == request["created"][known])
            if limit is not None:
                check(info.st_nlink == 1 and info.st_size <= limit)
            fd = os.open(name, flags | (os.O_DIRECTORY if limit is None else 0), dir_fd=parent)
            stack.callback(os.close, fd)
            record = snapshot(info)
            check(snapshot(os.fstat(fd)) == record)
            opened.append((parent, name, fd, record))
            result["objects"][label] = record
            if limit is None:
                return fd
            data = os.read(fd, limit + 1)
            check(len(data) == info.st_size)
            result["hashes"][label] = sha(data)
            return data

        def members(fd, label, expected):
            result["stage"] = label
            seen = set()
            with os.scandir(fd) as listing:
                for item in listing:
                    if item.name not in expected:
                        result["unexpected"] = sha(os.fsencode(item.name))
                        raise ValueError
                    check(item.name not in seen)
                    seen.add(item.name)
            result["missing"] = sorted(expected - seen) if label != "runner" else []
            check(seen == expected)

        script = acquire(home, "labmoor-qualification", "directory", known=0)
        members(script, "directory", {"smoke.py"})
        check(sha(acquire(script, "smoke.py", "script", 134, 1)) == SCRIPT)
        runner = acquire(home, ".labmoor-runner-v1", "runner", known=2)
        members(runner, "runner", {ARCHIVE, *(key for key, _ in request["attempts"])})
        check(sha(acquire(runner, ARCHIVE, "archive", 34612, 3)) == PACKAGE)
        for case, (name, digest) in zip(CASES, request["attempts"], strict=True):
            folder = acquire(runner, name, case)
            files = {"receipt.json", "stdout", "stderr"}
            if case == "cancel":
                files.add("cancel")
            members(folder, case, files)
            raw = acquire(folder, "receipt.json", case + "-receipt", 65536)
            rec = json.loads(raw)
            check(encode(rec) == raw and set(rec) == {"claim", "events", "submission"})
            check(re.fullmatch("[0-9a-f]{64}", rec.pop("claim")))
            check(sha(encode(rec)) == digest)
            sub, events = rec["submission"], rec["events"]
            check(sub["attempt_id"] == name and sub["runner"] == PACKAGE)
            check(sub["spec"]["argv"] == [case] and sub["spec"]["uid"] == uid)
            check(events[0]["payload"]["boot"] == boot and events[-1]["kind"] == "exited")
            check(events[-1]["payload"]["code"] == (-15 if case == "cancel" else 0))
            check(events[1]["kind"] == "supervisor" and events[2]["kind"] == "started")
            for event in events[1:3]:
                label = case + "-" + event["kind"]
                result["stage"] = label
                result["processes"][label] = process(event["payload"])
                check(result["processes"][label] != "present")
            stdout = acquire(folder, "stdout", case + "-stdout", 4096)
            check(stdout == ("started " + case + "\n").encode("ascii"))
            stderr = acquire(folder, "stderr", case + "-stderr", 4096)
            check(
                stderr == (b"" if case == "cancel" else ("finished " + case + "\n").encode("ascii"))
            )
            if case == "cancel":
                check(acquire(folder, "cancel", "marker", 0) == b"")
        result["stage"] = "recheck"
        for parent, name, fd, record in opened:
            check(snapshot(os.fstat(fd)) == record)
            check(snapshot(os.stat(name, dir_fd=parent, follow_symlinks=False)) == record)
        check(entry(path.lstat()) == entry(base) and path.resolve(strict=True) == path)
    result["stage"] = "complete"


def main():
    result = dict(ok=False, stage="input", objects={}, hashes={}, processes={})
    try:
        inventory(decode_request(sys.stdin.buffer.read(1025)), result)
        result["ok"] = True
    except Exception as exc:
        result["error"] = type(exc).__name__
    raw = encode(result) + b"\n"
    check(len(raw) <= 8192)
    sys.stdout.buffer.write(raw)


if __name__ == "__main__":
    main()
