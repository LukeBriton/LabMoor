"""P04 Batch III: one named Linux prefix, metadata only, no directory enumeration."""

import errno
import hashlib
import json
import os
import re
import signal
import stat
import sys
import time
from contextlib import ExitStack


def require(condition):
    if not condition:
        raise ValueError


def encode(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("ascii")


def digest(obj):
    return hashlib.sha256(encode(obj)).hexdigest()


def request(raw):
    obj = json.loads(raw)
    require(len(raw) <= 1024 and encode(obj) == raw)
    require(set(obj) == {"login", "home", "prefix"})
    for k in ("login", "home"):
        require(re.fullmatch(r"[0-9a-f]{64}", obj[k]))
    require(re.fullmatch(r"miniconda3/envs/[A-Za-z0-9_][A-Za-z0-9_.-]{0,63}", obj["prefix"]))
    return obj


def identity(s):
    return [s.st_dev, s.st_ino, s.st_uid, s.st_gid, s.st_mode]


def stamp(s):
    return identity(s) + [s.st_ctime_ns, s.st_nlink, s.st_size]


def mount_id(fd):
    # Only this process's descriptor metadata, never mount sources or a directory listing.
    path = f"/proc/{os.getpid()}/fdinfo/{fd}"
    handle = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    with os.fdopen(handle, "rb") as stream:
        data = stream.read(4097)
    match = re.findall(rb"^mnt_id:\s*([0-9]{1,20})$", data, re.MULTILINE)
    if len(data) > 4096 or len(match) != 1:
        raise OSError(errno.ENOTSUP, "mount")
    return int(match[0])


def lookup(parent, name):
    return os.stat(name, dir_fd=parent, follow_symlinks=False)


def pin(stack, parent, name, directory):
    flags = os.O_PATH | os.O_NOFOLLOW
    fd = os.open(name, flags | (os.O_DIRECTORY if directory else 0), dir_fd=parent)
    stack.callback(os.close, fd)
    return fd


def permissions(parent, name, fd):
    # O_PATH alone proves neither list nor search permission on the named directory.
    try:
        if not os.path.samestat(lookup(fd, "."), os.fstat(fd)):
            raise OSError(errno.ESTALE, "changed")
        search = os.access(".", os.X_OK, dir_fd=fd, effective_ids=True)
    except PermissionError:
        search = False
    try:
        original = os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=parent)
    except PermissionError:
        return search, False
    try:
        if stamp(os.fstat(original)) != stamp(os.fstat(fd)):
            raise OSError(errno.ESTALE, "changed")
        return search, True
    finally:
        os.close(original)


class Stop(Exception):
    def __init__(self, reason, number=0):
        self.reason = reason
        self.number = number


def stable(parent, name, fd, before, mount):
    try:
        if stamp(os.fstat(fd)) != before or stamp(lookup(parent, name)) != before:
            raise Stop("IDENTITY_CHANGED")
        if mount is not None:
            with ExitStack() as check:
                again = pin(check, parent, name, stat.S_ISDIR(before[4]))
                if stamp(os.fstat(again)) != before:
                    raise Stop("IDENTITY_CHANGED")
                if mount_id(again) != mount:
                    raise Stop("MOUNT_CHANGED")
    except OSError as exc:
        raise Stop("RECHECK_FAILED", exc.errno) from exc


def inspect(req, home):
    uid = os.getuid()
    table = []
    chain = []
    watched = []
    stage = "home"
    index = 0
    reason = "NORMAL"
    number = 0
    current = None
    with ExitStack() as stack:
        try:
            if (
                uid == 0
                or uid != os.geteuid()
                or not home.startswith("/")
                or digest([uid, home]) != req["login"]
            ):
                raise Stop("HOME_MISMATCH")
            base = home.split("/")[1:]
            require(1 <= len(base) <= 12 and all(p not in ("", ".", "..") for p in base))
            parts = req["prefix"].split("/")
            parent = pin(stack, None, "/", True)
            for pos, name in enumerate(base + parts + ["conda-meta", "history"]):
                index = pos + 1 - len(base)
                stage = (
                    "ancestor"
                    if index < 0
                    else (
                        "home"
                        if index == 0
                        else "prefix"
                        if index <= 3
                        else "metadata"
                        if index == 4
                        else "history"
                    )
                )
                current = dict(stage=stage, index=index, path=None, search=None, read=None)
                table.append(current)
                try:
                    s = lookup(parent, name)
                except FileNotFoundError:
                    raise Stop("MISSING_" + stage.upper(), errno.ENOENT) from None
                except PermissionError as exc:
                    raise Stop("LOOKUP_DENIED", exc.errno) from exc
                if stat.S_ISLNK(s.st_mode):
                    raise Stop("SYMLINK")
                if index < 5 and not stat.S_ISDIR(s.st_mode):
                    raise Stop("NOT_DIRECTORY")
                if index == 5 and not stat.S_ISREG(s.st_mode):
                    raise Stop("HISTORY_NOT_REGULAR")
                if index == 0:
                    actual = digest([uid, home, s.st_dev, s.st_ino, stat.S_IMODE(s.st_mode)])
                    if actual != req["home"] or s.st_uid != uid or s.st_mode & 0o022:
                        raise Stop("HOME_MISMATCH")
                try:
                    fd = pin(stack, parent, name, index < 5)
                except PermissionError as exc:
                    current["path"] = False
                    raise Stop("PATH_DENIED", exc.errno) from exc
                except (FileNotFoundError, NotADirectoryError) as exc:
                    raise Stop("IDENTITY_CHANGED", exc.errno) from exc
                current["path"] = True
                if stamp(os.fstat(fd)) != stamp(s):
                    raise Stop("IDENTITY_CHANGED")
                mount = None
                if index >= 0:
                    try:
                        mount = mount_id(fd)
                    except OSError as exc:
                        raise Stop("MOUNT_UNKNOWN", exc.errno) from exc
                    if index == 0:
                        anchor = s.st_dev, mount
                    elif (s.st_dev, mount) != anchor:
                        raise Stop("MOUNT_BOUNDARY")
                watched.append((current, (parent, name, fd, stamp(s), mount)))
                if index < 5:
                    search, read = permissions(parent, name, fd)
                    current.update(search=search, read=read)
                    if not search:
                        raise Stop("SEARCH_DENIED")
                    if not read:
                        raise Stop("READ_DENIED")
                if index > 0 and (s.st_uid != uid or s.st_mode & 0o002):
                    raise Stop("UNSUPPORTED_OWNER_OR_MODE")
                if 1 <= index <= 3:
                    chain.append(identity(s))
                parent = fd
        except Stop as stop:
            reason, number = stop.reason, stop.number
        except OSError as exc:
            reason = "IDENTITY_CHANGED" if exc.errno == errno.ESTALE else "OS_ERROR"
            number = exc.errno
        for item, args in reversed(watched):
            try:
                stable(*args)
            except Stop as stop:
                index, stage = item["index"], item["stage"]
                reason, number = stop.reason, stop.number
                break
    return dict(
        stage=stage,
        index=index,
        reason=reason,
        error=number,
        checks=table,
        prefix=digest([req["prefix"], chain]) if reason == "NORMAL" else None,
    )


def main():
    import resource

    require(sys.platform == "linux" and hasattr(os, "O_PATH"))
    signal.alarm(12)
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    resource.setrlimit(resource.RLIMIT_AS, (256 << 20, 256 << 20))
    resource.setrlimit(resource.RLIMIT_CPU, (10, 10))
    req = request(sys.stdin.buffer.read(1025))
    result = inspect(req, os.environ.get("HOME", ""))
    usage = resource.getrusage(resource.RUSAGE_SELF)
    result.update(
        request=digest(req),
        observed=int(time.time()),
        cpu_us=int(1000000 * (usage.ru_utime + usage.ru_stime)),
        peak_kib=usage.ru_maxrss,
    )
    raw = encode(result)
    require(len(raw) < 4096)
    sys.stdout.buffer.write(raw + b"\n")


if __name__ == "__main__":
    try:
        main()
    except Exception:
        raise SystemExit(2) from None
