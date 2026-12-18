"""P04 link-only operation. Never use the returned literal as a filesystem path."""

import hashlib
import json
import os
import re
import signal
import stat
import sys
import time
from contextlib import ExitStack

ALIAS = "miniconda3"


def require(ok):
    if not ok:
        raise ValueError


def encode(obj):
    return json.dumps(
        obj, ensure_ascii=True, sort_keys=True, separators=(",", ":"), allow_nan=False
    ).encode("ascii")


def digest(obj):
    return hashlib.sha256(encode(obj)).hexdigest()


def parse(raw):
    req = json.loads(raw)
    require(len(raw) <= 256 and encode(req) == raw and set(req) == {"home", "login"})
    require(all(re.fullmatch("[a-f0-9]{64}", s) for s in req.values()))
    return req


def identity(s):
    return [s.st_dev, s.st_ino, s.st_uid, s.st_gid, s.st_mode]


def stamp(s):
    return identity(s) + [s.st_ctime_ns, s.st_nlink, s.st_size]


def link(fd):
    s = os.stat(ALIAS, dir_fd=fd, follow_symlinks=False)
    require(stat.S_ISLNK(s.st_mode) and s.st_uid == os.getuid() and s.st_nlink == 1)
    require(0 < s.st_size <= 512)
    raw = os.readlink(ALIAS.encode("ascii"), dir_fd=fd)
    require(len(raw) == s.st_size and raw.isascii() and raw.decode("ascii").isprintable())
    require(stamp(s) == stamp(os.stat(ALIAS, dir_fd=fd, follow_symlinks=False)))
    return raw.decode("ascii"), stamp(s)


def homepage(home, req, stack):
    uid = os.getuid()
    require(uid and uid == os.geteuid() and digest([uid, home]) == req["login"])
    parts = home.split("/")
    require(parts[0] == "" and 2 <= len(parts) <= 13)
    flags = os.O_PATH | os.O_DIRECTORY | os.O_NOFOLLOW
    fd = os.open("/", flags)
    stack.callback(os.close, fd)
    watched = []
    for part in parts[1:]:
        require(part not in ("", ".", ".."))
        child = os.open(part, flags, dir_fd=fd)
        stack.callback(os.close, child)
        watched.append((fd, part, identity(os.fstat(child))))
        fd = child
    s = os.fstat(fd)
    require(s.st_uid == uid and not s.st_mode & 0o022)
    require(req["home"] == digest([uid, home, s.st_dev, s.st_ino, stat.S_IMODE(s.st_mode)]))
    return fd, watched


def recheck(watched):
    for parent, name, original in reversed(watched):
        require(identity(os.stat(name, dir_fd=parent, follow_symlinks=False)) == original)


def inspect(req, home):
    with ExitStack() as stack:
        fd, watched = homepage(home, req, stack)
        text, snapshot = link(fd)
        recheck(watched)
    return dict(request=digest(req), text=text, stamp=snapshot, observed=int(time.time()))


def verify(raw, req, uid, utc):
    row = json.loads(raw)
    require(len(raw) <= 2048 and encode(row) + b"\n" == raw)
    require(set(row) == {"text", "stamp", "request", "observed"} and row["request"] == digest(req))
    require(type(row["observed"]) is int and abs(row["observed"] - utc) <= 60)
    s, text = row["stamp"], row["text"]
    require(isinstance(s, list) and len(s) == 8 and all(type(n) is int and n >= 0 for n in s))
    require(s[1] and s[2] == uid and stat.S_ISLNK(s[4]) and s[6] == 1)
    require(
        isinstance(text, str)
        and text.isascii()
        and text.isprintable()
        and 0 < len(text) == s[7] <= 512
    )
    return row


def main():
    import resource

    signal.alarm(12)
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    resource.setrlimit(resource.RLIMIT_AS, (256 << 20, 256 << 20))
    resource.setrlimit(resource.RLIMIT_CPU, (10, 10))
    req = parse(sys.stdin.buffer.read(257))
    raw = encode(inspect(req, os.environ["HOME"])) + b"\n"
    verify(raw, req, os.getuid(), int(time.time()))
    sys.stdout.buffer.write(raw)


if __name__ == "__main__":
    try:
        main()
    except Exception:
        raise SystemExit(2) from None
