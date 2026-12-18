"""Read-only P03 A/B inventory. The reviewed command pins the complete private request."""

import hashlib
import json
import os
import re
import stat
import sys
from contextlib import ExitStack
from pathlib import Path
from uuid import UUID

RUNNER = ".labmoor-runner-v1"
PACKAGE = "aa97ea674d6d898e044fb789c057af5ea2e72a1e680a3b431fdf416abfc82604"
SNAPSHOT = "e51e41326cfa9c0500aba9f4979f6a12a0558ca7196dde63a448b81ca1bab4be"
ARCHIVE = PACKAGE + ".pyz"
SOURCE = "source-" + SNAPSHOT
FILES = ["helper.py", "main.py", "message.txt"]
LIMIT = 4 * 1024 * 1024


def check(ok):
    if not ok:
        raise ValueError


def encode(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("ascii")


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def fingerprint(kind, value):
    return sha(encode(["labmoor", 1, kind, value]))


def parse(raw, digest):
    check(len(raw) <= 2048 and sha(raw) == digest)
    request = json.loads(raw)
    check(encode(request) + b"\n" == raw)
    check(set(request) == {"account", "created", "cases", "directory_links"})
    links = request["directory_links"]
    check(type(links) is list and len(links) == 5)
    check(all(type(n) is int and 1 <= n <= 6 for n in links))
    check(type(request["created"]) is list and len(request["created"]) == 2)
    cases = request["cases"]
    check(type(cases) is list and len(cases) == 2)
    names = set()
    hashes = [request["account"], *request["created"]]
    for case in cases:
        check(type(case) is list and len(case) == 5)
        key = UUID(case[0])
        check(str(key) == case[0] and key.version == 4)
        names.add(case[0])
        hashes.extend(case[1:])
    check(len(names) == 2 and all(re.fullmatch("[0-9a-f]{64}", h) for h in hashes))
    return request


def identity(path, home):
    uid = os.getuid()
    check(sys.platform == "linux" and uid == os.geteuid() != 0)
    check(home.st_uid == uid and not home.st_mode & 0o022)
    with open("/proc/sys/kernel/random/boot_id", "rb", buffering=0) as stream:
        boot = stream.read(38).decode("ascii").strip()
    check(str(UUID(boot)) == boot)
    check(sys.version_info >= (3, 11))
    exe = Path(f"/usr/bin/python{sys.version_info.major}.{sys.version_info.minor}")
    check(Path("/usr/bin/python3").resolve(strict=True) == exe)
    check(
        Path(sys.executable).resolve(strict=True) == exe
        and exe.samefile("/proc/self/exe")
        and exe.resolve(strict=True) == exe
    )
    with os.fdopen(os.open(exe, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as stream:
        info = os.fstat(stream.fileno())
        check(os.path.samestat(info, exe.lstat()) and stat.S_ISREG(info.st_mode))
        check(info.st_uid == 0 and info.st_nlink == 1 and info.st_size <= 128 * 1024 * 1024)
        check(os.access(exe, os.X_OK) and not info.st_mode & 0o6022)
        data = stream.read(info.st_size + 1)
        check(len(data) == info.st_size)
        digest = sha(data)
        check(os.fstat(stream.fileno()).st_ctime_ns == info.st_ctime_ns)
    fields = [
        uid,
        boot,
        str(path),
        home.st_dev,
        home.st_ino,
        stat.S_IMODE(home.st_mode),
        sys.version.split()[0],
        str(exe),
        digest,
        info.st_dev,
        info.st_ino,
        info.st_size,
        stat.S_IMODE(info.st_mode),
    ]
    return sha(encode(fields)), boot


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
    path = Path(os.environ["HOME"])
    check(path.is_absolute() and path.resolve(strict=True) == path)
    opened = []
    seen = set()
    saved = {}
    with ExitStack() as stack:
        flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_NOATIME
        home = os.open(path, flags | os.O_DIRECTORY)
        stack.callback(os.close, home)
        base = os.fstat(home)
        account, boot = identity(path, base)
        check(account == request["account"] and entry(base) == entry(path.lstat()))
        seen.add(base.st_ino)

        def acquire(parent, name, label, limit=None, links=1, known=None):
            result["stage"] = label
            info = os.stat(name, dir_fd=parent, follow_symlinks=False)
            check(info.st_dev == base.st_dev and info.st_uid == uid and info.st_ino not in seen)
            seen.add(info.st_ino)
            mode = stat.S_IFDIR | 0o700 if limit is None else stat.S_IFREG | 0o600
            check(info.st_mode == mode and info.st_nlink == links)
            if known is not None:
                check(sha(encode(entry(info))) == request["created"][known])
            if limit is not None:
                check(info.st_size <= limit)
            fd = os.open(name, flags | (os.O_DIRECTORY if limit is None else 0), dir_fd=parent)
            stack.callback(os.close, fd)
            record = snapshot(info)
            check(snapshot(os.fstat(fd)) == record)
            opened.append((parent, name, fd, record))
            result["objects"][label] = record
            result["allocated"] += info.st_blocks * 512
            result["logical"] += info.st_size
            check(max(result["allocated"], result["logical"]) <= LIMIT)
            if limit is None:
                return fd
            data = os.read(fd, limit + 1)
            check(len(data) == info.st_size)
            result["hashes"][label] = sha(data)
            return data

        def directory(parent, name, label, members, links, known=None):
            fd = acquire(parent, name, label, links=links, known=known)
            missing = set(members)
            with os.scandir(fd) as items:
                for item in items:
                    check(item.name in missing)
                    missing.remove(item.name)
            check(not missing)
            return fd

        def document(parent, name, label, digest):
            raw = acquire(parent, name, label, 65536)
            item = json.loads(raw)
            check(raw == encode(item))
            if name == "receipt.json":
                check(set(item) == {"claim", "submission", "events"})
                check(re.fullmatch("[0-9a-f]{64}", item.pop("claim")))
            check(sha(encode(item)) == digest)
            return item

        def inode(label):
            return fingerprint("inode", result["objects"][label][:2])

        members = {ARCHIVE, SOURCE}
        for key, *_ in request["cases"]:
            members.update((key, "job-" + key))
        nr, nj, nw, no, na = request["directory_links"]
        root = directory(home, RUNNER, "root", members, nr, 0)
        check(sha(acquire(root, ARCHIVE, "archive", 57461, known=1)) == PACKAGE)
        source = acquire(root, SOURCE, "source", 532)
        check(len(source) == 532)
        for tag, case, steps in zip(("A", "B"), request["cases"], (420, 10), strict=True):
            name, context_hash, receipt_hash, proof_hash, generation = case
            job = directory(
                root,
                "job-" + name,
                tag + "-job",
                {"context.json", "incoming", "launch.py", "work"},
                nj,
            )
            ctx = document(job, "context.json", tag + "-context", context_hash)
            sub, desc = ctx["submission"], ctx["descriptor"]
            spec = sub["spec"]
            check(sub["runner"] == PACKAGE and sub["attempt_id"] == name)
            check(spec["uid"] == uid and spec["argv"] == [str(steps)])
            check(desc["snapshot"] == fingerprint("source-v1", desc["manifest"]) == SNAPSHOT)
            check(acquire(job, "incoming", tag + "-incoming", 532) == source)
            launch = acquire(job, "launch.py", tag + "-launch", 4096)
            check(sha(launch) == spec["entry_sha256"])
            work = directory(job, "work", tag + "-work", {*FILES, "out"}, nw)
            out = directory(work, "out", tag + "-out", {"report.txt"}, no)
            content = bytearray()
            message = "\u5b9e\u9a8c\u4e00\n".encode()
            for file, item in zip(FILES, desc["manifest"]["files"], strict=True):
                check(item["path"] == file)
                raw = acquire(work, file, tag + "-" + file, 532)
                check(len(raw) == item["bytes"] and sha(raw) == item["sha256"])
                if file == "message.txt":
                    check(raw == message)
                content.extend(raw)
            check(content == source)
            label = tag + "-report"
            check(acquire(out, "report.txt", label, 10) == message)
            dev, ino, _, _, _, size, ct, mt = result["objects"][label]
            check(fingerprint("artifact", [[dev, ino, size, mt, ct], sha(message)]) == generation)

            attempt = directory(
                root,
                name,
                tag + "-attempt",
                {"receipt.json", "verified.json", "stdout", "stderr"},
                na,
            )
            rec = document(attempt, "receipt.json", tag + "-receipt", receipt_hash)
            proof = document(attempt, "verified.json", tag + "-verified", proof_hash)
            check(rec["submission"] == sub and proof["snapshot"] == SNAPSHOT)
            for field in ("run_id", "attempt_id", "submission_digest", "input_digest"):
                check(proof[field] == sub[field])
            events = rec["events"]
            kinds = [event["kind"] for event in events]
            check(kinds == ["accepted", "supervisor", "started", "exited"])
            check(events[0]["payload"]["boot"] == boot and events[-1]["payload"]["code"] == 0)
            for event in events[1:3]:
                saved[tag + "-" + event["kind"]] = event["payload"]
            expected = b"".join(str(i).encode() + b" " + message for i in range(steps))
            check(acquire(attempt, "stdout", tag + "-stdout", len(expected)) == expected)
            check(acquire(attempt, "stderr", tag + "-stderr", 9) == b"finished\n")
            for field in ("work", "out", "stdout", "stderr"):
                check(inode(tag + "-" + field) == proof[field])

        result["stage"] = "processes"
        for label, info in saved.items():
            result["processes"][label] = process(info)
            check(result["processes"][label] != "present")
        result["stage"] = "recheck"
        check(len(opened) == 33 and len(result["hashes"]) == 24 and len(saved) == 4)
        check(identity(path, os.fstat(home)) == (account, boot))
        for parent, name, fd, record in opened:
            check(snapshot(os.fstat(fd)) == record)
            check(snapshot(os.stat(name, dir_fd=parent, follow_symlinks=False)) == record)
        check(entry(path.lstat()) == entry(base) and path.resolve(strict=True) == path)
    result["stage"] = "complete"


def main():
    result = dict(
        ok=False, stage="input", objects={}, hashes={}, processes={}, logical=0, allocated=0
    )
    try:
        check(len(sys.argv) == 2)
        inventory(parse(sys.stdin.buffer.read(2049), sys.argv[1]), result)
        result["ok"] = True
    except Exception as exc:
        result["error"] = type(exc).__name__
    raw = encode(result) + b"\n"
    check(len(raw) <= 8192)
    sys.stdout.buffer.write(raw)


if __name__ == "__main__":
    main()
