"""Offline command builder and exact, one-shot P03 cleanup. No action on import."""

import hashlib
import os
import shlex
import sys
from contextlib import ExitStack
from pathlib import Path, PurePosixPath

PROBE = "0127e13b9657cfcb0fd72f94dd96ba657c5811b9ba30c56bcc26a611631dd517"


def require(test):
    if not test:
        raise ValueError


def command(probe_bytes, helper_bytes, pin):
    require(hashlib.sha256(probe_bytes).hexdigest() == PROBE)
    require(len(pin) == 64 and all(c in "0123456789abcdef" for c in pin))
    code = (
        'probe = {"__name__": "residual"}\n'
        + "exec("
        + repr(probe_bytes.decode("ascii"))
        + ", probe)\n"
        + helper_bytes.decode("ascii")
        + '\nmain(probe, "'
        + pin
        + '")\n'
    )
    return "exec /usr/bin/python3 -I -S -B -c " + shlex.quote(code)


def layout(probe, request):
    # Labels, parents and single components, never paths supplied by the caller.
    dirs = [("root", "home", probe["RUNNER"])]
    files = []
    for tag, case in zip(("A", "B"), request["cases"], strict=True):
        job, work, out, attempt = (tag + "-" + s for s in ("job", "work", "out", "attempt"))
        dirs.extend(
            [
                (job, "root", "job-" + case[0]),
                (work, job, "work"),
                (out, work, "out"),
                (attempt, "root", case[0]),
            ]
        )
        files.extend((tag + "-" + name, work, name) for name in probe["FILES"])
        files.extend(
            [
                (tag + "-report", out, "report.txt"),
                (tag + "-incoming", job, "incoming"),
                (tag + "-launch", job, "launch.py"),
                (tag + "-context", job, "context.json"),
                (tag + "-stdout", attempt, "stdout"),
                (tag + "-stderr", attempt, "stderr"),
                (tag + "-verified", attempt, "verified.json"),
                (tag + "-receipt", attempt, "receipt.json"),
            ]
        )
    files.extend([("source", "root", probe["SOURCE"]), ("archive", "root", probe["ARCHIVE"])])
    paths = {"root": PurePosixPath(".")}
    for label, parent, name in dirs[1:] + files:
        require(label not in paths and "/" not in name and name not in ("", ".", ".."))
        paths[label] = paths[parent] / name
    require(len(dirs) == 9 and len(files) == 24 and len(set(paths.values())) == 33)
    return dirs, files, {k: v.as_posix() for k, v in paths.items()}


def clean(probe, data, result):
    encode, sha = probe["encode"], probe["sha"]
    require(set(data) == {"request", "report", "paths"})
    raw = encode(data["request"]) + b"\n"
    request = probe["parse"](raw, sha(raw))
    dirs, files, paths = layout(probe, request)
    require(paths == data["paths"])
    report = data["report"]
    result["stage"] = "inventory"
    current = dict(
        ok=False, stage="input", objects={}, hashes={}, processes={}, logical=0, allocated=0
    )
    probe["inventory"](request, current)
    current["ok"] = True
    require(current["stage"] == "complete" and encode(current) == encode(report))
    require(len(current["processes"]) == 4 and set(current["processes"].values()) == {"absent"})
    expected = current["objects"].copy()
    hashes = current["hashes"]
    require(set(paths) == set(expected) and len({r[1] for r in expected.values()}) == 33)
    require(set(hashes) == {name for name, _, _ in files})
    snap = probe["snapshot"]
    path = Path(os.environ["HOME"])
    flags = os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW | os.O_NOATIME
    children = {label: set() for label, _, _ in dirs}
    gone = set()
    with ExitStack() as stack:
        fds = {}

        def hold(label, name, parent=None):
            mode = flags | (0 if label in hashes else os.O_DIRECTORY)
            fd = os.open(name, mode, dir_fd=parent)
            stack.callback(os.close, fd)
            fds[label] = fd

        hold("home", path)
        home = os.fstat(fds["home"])
        require(probe["identity"](path, home)[0] == request["account"])

        def same_home():
            require(path.resolve(strict=True) == path)
            require(probe["entry"](path.lstat()) == probe["entry"](home))
            require(probe["entry"](os.fstat(fds["home"])) == probe["entry"](home))

        def status(label, parent, name):
            try:
                info = os.stat(name, dir_fd=fds[parent], follow_symlinks=False)
            except FileNotFoundError:
                return "absent"
            return "matched" if snap(info) == expected[label] else "changed"

        def check_file(label):
            size = expected[label][5]
            require(0 <= size <= 65536)
            raw = os.pread(fds[label], size + 1, 0)
            require(len(raw) == size and sha(raw) == hashes[label])
            require(snap(os.fstat(fds[label])) == expected[label])
            return raw

        def verify():
            same_home()
            for label, parent, name in dirs + files:
                if label in gone:
                    require(status(label, parent, name) == "absent")
                    continue
                require(status(label, parent, name) == "matched")
                require(snap(os.fstat(fds[label])) == expected[label])
                if label in children:
                    pending = children[label].copy()
                    with os.scandir(fds[label]) as listing:
                        for item in listing:
                            pending.remove(item.name)
                    require(not pending)
            same_home()

        result["stage"] = "reopen"
        for label, parent, name in dirs + files:
            require(status(label, parent, name) == "matched")
            hold(label, name, fds[parent])
            require(snap(os.fstat(fds[label])) == expected[label])
            if parent in children:
                children[parent].add(name)
        result["stage"] = "preflight"
        verify()
        for label, _, _ in files:
            check_file(label)
        for tag in ("A", "B"):
            events = probe["json"].loads(check_file(tag + "-receipt"))["events"]
            for event in events[1:3]:
                require(probe["process"](event["payload"]) == "absent")
        verify()
        result["verified"] = sha(encode(report) + b"\n")
        try:
            for label, parent, name in files + dirs[::-1]:
                result["stage"] = "check-" + label
                verify()
                is_dir = label in children
                if is_dir:
                    require(not children[label])
                else:
                    check_file(label)
                require(status(label, parent, name) == "matched")
                result["stage"] = "remove-" + label
                if is_dir:
                    os.rmdir(name, dir_fd=fds[parent])
                else:
                    os.unlink(name, dir_fd=fds[parent])
                gone.add(label)
                result["removed"].append(label)
                result["stage"] = "observe-" + label
                require(status(label, parent, name) == "absent")
                # Preserve the changed parent identity even if the next fsync fails.
                if parent in children:
                    children[parent].remove(name)
                    before = expected[parent]
                    after = snap(os.fstat(fds[parent]))
                    require(after[:4] == before[:4])
                    require(after[4] == before[4] - int(is_dir and before[4] > 1))
                    expected[parent] = after
                result["stage"] = "sync-" + label
                os.fsync(fds[parent])
                result["synced"].append(label)
            result["stage"] = "final"
            verify()
            require(
                len(gone) == 33
                and probe["identity"](path, os.fstat(fds["home"]))[0] == request["account"]
            )
        finally:
            result["observed"] = dict.fromkeys(expected, "unconfirmed")
            same_home()
            for label, parent, name in dirs + files:
                if parent == "home" or result["observed"][parent] in ("absent", "matched"):
                    result["observed"][label] = status(label, parent, name)
            same_home()
        require(set(result["observed"].values()) == {"absent"})
    result.update(ok=True, stage="complete")


def main(probe, pin):
    result = dict(ok=False, stage="input", removed=[], synced=[], observed={})
    try:
        raw = sys.stdin.buffer.read(16385)
        require(len(raw) <= 16384 and probe["sha"](raw) == pin)
        data = probe["json"].loads(raw)
        require(probe["encode"](data) + b"\n" == raw)
        clean(probe, data, result)
    except Exception as exc:
        result["error"] = type(exc).__name__
        if isinstance(exc, OSError):
            result["errno"] = exc.errno
    line = probe["encode"](result) + b"\n"
    require(len(line) <= 8192)
    sys.stdout.buffer.write(line)
