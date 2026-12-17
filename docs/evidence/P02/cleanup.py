"""Build the proposed G2 command locally. Its remote entry receives the pinned G1 probe."""

import hashlib
import os
import shlex
import sys
from contextlib import ExitStack
from pathlib import Path


def command(probe_bytes, helper_bytes, input_sha):
    if len(input_sha) != 64 or any(c not in "0123456789abcdef" for c in input_sha):
        raise ValueError("Invalid input digest")
    if hashlib.sha256(probe_bytes).hexdigest() != (
        "388c4b4f2cf254f613c7e2351c3f74dee7b47e376d104cb7764abaa380486730"
    ):
        raise ValueError("G1 source changed")
    source = (
        "probe = {'__name__': 'residual'}\n"
        + "exec("
        + repr(probe_bytes.decode("ascii"))
        + ", probe)\n"
        + helper_bytes.decode("ascii")
        + "\nmain(probe, '"
        + input_sha
        + "')\n"
    )
    return "exec /usr/bin/python3.12 -I -S -B -c " + shlex.quote(source)


def require(ok):
    if not ok:
        raise ValueError("Cleanup evidence mismatch")


def layout(probe, request):
    # Parents precede children. Reversing this order removes children first.
    items = [
        ("directory", "home", "labmoor-qualification"),
        ("script", "directory", "smoke.py"),
        ("runner", "home", ".labmoor-runner-v1"),
        ("archive", "runner", probe["ARCHIVE"]),
    ]
    for case, (key, _) in zip(probe["CASES"], request["attempts"], strict=True):
        items.append((case, "runner", key))
        for field, name in (
            ("receipt", "receipt.json"),
            ("stdout", "stdout"),
            ("stderr", "stderr"),
        ):
            items.append((case + "-" + field, case, name))
        if case == "cancel":
            items.append(("marker", case, "cancel"))
    return items


def clean(probe, data, result):
    require(set(data) == {"request", "report", "paths"})
    encode = probe["encode"]
    request = probe["decode_request"](encode(data["request"]) + b"\n")
    report = data["report"]
    paths = {"home": Path(".")}
    items = layout(probe, request)
    for label, parent, name in items:
        paths[label] = paths[parent] / name
    require(data["paths"] == {k: p.as_posix() for k, p in paths.items() if k != "home"})

    dirs = {"directory", "runner", *probe["CASES"]}
    flags = os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW | os.O_NOATIME
    path = Path(os.environ["HOME"])
    require(path.is_absolute() and path.resolve(strict=True) == path)
    with ExitStack() as stack:

        def hold(name, mode, parent=None):
            fd = os.open(name, mode, dir_fd=parent)
            stack.callback(os.close, fd)
            return fd

        fds = {"home": hold(path, flags | os.O_DIRECTORY)}
        home = probe["entry"](os.fstat(fds["home"]))

        def same_home():
            require(path.resolve(strict=True) == path and probe["entry"](path.lstat()) == home)

        result["stage"] = "inventory"
        current = dict(ok=False, stage="input", objects={}, hashes={}, processes={})
        probe["inventory"](request, current)
        current["ok"] = True
        require(current == report and current["stage"] == "complete")
        require(set(report["processes"].values()) == {"absent"})
        require(len(report["processes"]) == 6 and len(report["hashes"]) == 12)
        expected = dict(report["objects"])
        snap = probe["snapshot"]
        require(len(expected) == len({r[1] for r in expected.values()}) == 17)
        children = {label: set() for label in dirs}
        for label, parent, name in items:
            result["stage"] = "open-" + label
            fds[label] = hold(name, flags | (os.O_DIRECTORY if label in dirs else 0), fds[parent])
            require(snap(os.fstat(fds[label])) == expected[label])
            if parent in dirs:
                children[parent].add(name)

        removed = set()

        def observe():
            # Child observations from a detached/replaced parent cannot establish a pathname.
            seen = {}
            for label, parent, name in items:
                if parent != "home" and seen[parent] != "matched":
                    seen[label] = "absent" if seen[parent] == "absent" else "unconfirmed"
                    continue
                try:
                    record = snap(os.stat(name, dir_fd=fds[parent], follow_symlinks=False))
                    seen[label] = "matched" if record == expected[label] else "changed"
                except FileNotFoundError:
                    seen[label] = "absent"
                except OSError:
                    seen[label] = "unconfirmed"
            return seen

        def verify():
            same_home()
            seen = observe()
            for label, _, _ in items:
                require(seen[label] == ("absent" if label in removed else "matched"))
                if label in removed:
                    continue
                require(snap(os.fstat(fds[label])) == expected[label])
                if label in dirs:
                    # Fail at the first unapproved entry without reading it.
                    pending = children[label].copy()
                    with os.scandir(fds[label]) as entries:
                        for item in entries:
                            require(item.name in pending)
                            pending.remove(item.name)
                    require(not pending)
            same_home()

        result["stage"] = "pre-mutation"
        verify()
        # Check the six saved identities again from the exact opened receipt bytes.
        for case in probe["CASES"]:
            label = case + "-receipt"
            raw = os.read(fds[label], 65537)
            require(len(raw) <= 65536 and probe["sha"](raw) == report["hashes"][label])
            events = probe["json"].loads(raw)["events"]
            for event in events[1:3]:
                require(probe["process"](event["payload"]) == "absent")

        try:
            for label, parent, name in reversed(items):
                result["stage"] = "verify-" + label
                verify()
                result["stage"] = "remove-" + label
                if label in dirs:
                    require(not children[label])
                    os.rmdir(name, dir_fd=fds[parent])
                else:
                    os.unlink(name, dir_fd=fds[parent])
                removed.add(label)
                result["removed"].append(label)
                result["stage"] = "sync-" + label
                os.fsync(fds[parent])
                if parent in dirs:
                    children[parent].remove(name)
                    updated = snap(os.fstat(fds[parent]))
                    require(updated[:4] == expected[parent][:4])
                    expected[parent] = updated
            result["stage"] = "final-verification"
            verify()
        finally:
            # Preserve completed syscalls even when later fsync or verification fails.
            result["observed"] = dict.fromkeys(expected, "unconfirmed")
            same_home()
            result["observed"] = observe()
        require(set(result["observed"].values()) == {"absent"})
    result.update(ok=True, stage="complete")


def main(probe, pin):
    result = dict(ok=False, stage="input", removed=[], observed={})
    try:
        raw = sys.stdin.buffer.read(8193)
        require(len(raw) <= 8192 and probe["sha"](raw) == pin)
        data = probe["json"].loads(raw)
        require(probe["encode"](data) + b"\n" == raw)
        clean(probe, data, result)
    except Exception as exc:
        result["error"] = type(exc).__name__
        if isinstance(exc, OSError):
            result["errno"] = exc.errno
    sys.stdout.buffer.write(probe["encode"](result) + b"\n")
