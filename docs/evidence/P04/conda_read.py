"""P04 field evidence only. One bounded, read-only Linux Conda observation."""

import hashlib
import json
import os
import re
import resource
import signal
import stat
import sys
import time
from contextlib import contextmanager
from email.parser import BytesHeaderParser
from pathlib import Path

MIB = 1024**2
NAMES = frozenset(
    "python pytorch torch torchvision pytorch_cuda numpy scipy transformers packaging pip".split()
)
DIR = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
FILE = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK


def require(ok):
    if not ok:
        raise ValueError


def encode(row):
    return json.dumps(row, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("ascii")


def sha(data):
    return hashlib.sha256(data).hexdigest()


def digest(obj):
    return sha(encode(obj))


def unique(pairs):
    row = dict(pairs)
    require(len(row) == len(pairs))
    return row


def identity(s):
    return [s.st_dev, s.st_ino, s.st_uid, s.st_gid, s.st_mode]


def stamp(s):
    return identity(s) + [s.st_nlink, s.st_size, s.st_mtime_ns, s.st_ctime_ns]


def info(fd, name):
    require(name not in ("", ".", "..") and "/" not in name)
    return os.stat(name, dir_fd=fd, follow_symlinks=False)


@contextmanager
def directory(parent, name, device=None):
    before = info(parent, name)
    require(stat.S_ISDIR(before.st_mode) and (device is None or device == before.st_dev))
    child = os.open(name, DIR, dir_fd=parent)
    try:
        require(stamp(before) == stamp(os.fstat(child)))
        yield child
        require(stamp(before) == stamp(os.fstat(child)) == stamp(info(parent, name)))
    finally:
        os.close(child)


@contextmanager
def home_dir(home):
    require(home.is_absolute() and 1 < len(home.parts) <= 12)
    fd = os.open("/", DIR)
    try:
        for part in home.parts[1:]:
            child = os.open(part, DIR, dir_fd=fd)
            os.close(fd)
            fd = child
        s = os.fstat(fd)
        require(s.st_uid == os.getuid() and not s.st_mode & 0o022)
        yield fd
        require(identity(s) == identity(home.lstat()))
    finally:
        os.close(fd)


def read_file(parent, name, owner, limit, *, capture=False):
    # Read only through the authorized name. Never enumerate or dereference hard-link peers.
    s = info(parent, name)
    require(stat.S_ISREG(s.st_mode) and s.st_uid == owner and not s.st_mode & 0o6002)
    require(s.st_nlink >= 1 and 0 <= s.st_size <= limit)
    require(s.st_dev == os.fstat(parent).st_dev)
    fd = os.open(name, FILE, dir_fd=parent)
    buf = bytearray()
    h = hashlib.sha256()
    try:
        require(stamp(s) == stamp(os.fstat(fd)))
        left = s.st_size
        while left:
            block = os.read(fd, min(left, 65536))
            require(block)
            h.update(block)
            if capture:
                buf.extend(block)
            left -= len(block)
        require(not os.read(fd, 1))
        require(stamp(s) == stamp(os.fstat(fd)) == stamp(info(parent, name)))
    finally:
        os.close(fd)
    return s, h.hexdigest(), bytes(buf)


def names(fd):
    result = []
    with os.scandir(fd) as rows:
        for row in rows:
            require(len(result) < 2048)
            result.append(row.name)
    return sorted(result)


def system_identity(home, fd):
    uid = os.getuid()
    require(uid and uid == os.geteuid() and sys.platform == "linux")
    exe = Path("/usr/bin/python3").resolve(strict=True)
    require(re.fullmatch(r"/usr/bin/python3\.[0-9]{2}", str(exe)))
    require(exe.samefile("/proc/self/exe") and exe.samefile(sys.executable))
    parent = os.open("/usr/bin", DIR)
    try:
        s, binary, _ = read_file(parent, exe.name, 0, 128 * MIB)
        require(s.st_nlink == 1 and not s.st_mode & 0o022)
    finally:
        os.close(parent)
    root = os.fstat(fd)
    return digest(
        [
            uid,
            str(home),
            root.st_dev,
            root.st_ino,
            stat.S_IMODE(root.st_mode),
            sys.version.split()[0],
            str(exe),
            binary,
            s.st_dev,
            s.st_ino,
            s.st_size,
            stat.S_IMODE(s.st_mode),
            os.uname().machine,
        ]
    )


class Observation:
    def __init__(self, root):
        self.uid = os.getuid()
        self.device = os.fstat(root).st_dev
        self.files = []
        self.linked = 0
        self.metadata_bytes = 0
        self.content_bytes = 0
        self.packages = {"conda": {}, "dist": {}}
        self.duplicates = 0

    def read(self, parent, name, label, cap, *, metadata=False):
        if metadata:
            cap = min(cap, 16 * MIB - self.metadata_bytes)
        s, content, raw = read_file(parent, name, self.uid, cap, capture=metadata)
        if metadata:
            self.metadata_bytes += s.st_size
        self.content_bytes += s.st_size
        self.linked += int(s.st_nlink > 1)
        self.files.append([label, stamp(s), content])
        return content, raw

    def add(self, source, name, version):
        require(isinstance(name, str) and re.fullmatch(r"[A-Za-z0-9_.-]{1,128}", name))
        require(isinstance(version, str) and re.fullmatch(r"[A-Za-z0-9_.+!-]{1,128}", version))
        key = re.sub("[-_.]+", "_", name.lower())
        group = self.packages[source]
        if key in group:
            self.duplicates += 1
            group[key] = None
        else:
            group[key] = version

    def conda(self, root):
        with directory(root, "conda-meta", self.device) as meta:
            marker = info(meta, "history")
            require(stat.S_ISREG(marker.st_mode) and marker.st_uid == self.uid)
            self.files.append(["history-stat", stamp(marker)])
            for name in names(meta):
                if name.endswith(".json"):
                    _, raw = self.read(meta, name, ["conda", name], 2 * MIB, metadata=True)
                    obj = json.loads(raw, object_pairs_hook=unique)
                    self.add("conda", obj["name"], obj["version"])
        version = self.packages["conda"].get("python")
        require(isinstance(version, str) and re.fullmatch(r"3\.[0-9]{1,2}\.[0-9]{1,3}", version))
        return "python" + version.rsplit(".", 1)[0]

    def interpreter(self, root, version):
        with directory(root, "bin", self.device) as folder:
            name = "python"
            chain = []
            for _ in range(3):
                s = info(folder, name)
                if not stat.S_ISLNK(s.st_mode):
                    require(s.st_mode & 0o100)
                    h, _ = self.read(folder, name, ["exe", name], 128 * MIB)
                    for link, original, target in chain:
                        require(stamp(info(folder, link)) == original)
                        require(os.readlink(link, dir_fd=folder) == target)
                    self.files.append(["links", chain])
                    return dict(sha256=h, hops=len(chain), hardlinked=s.st_nlink > 1)
                require(s.st_uid == self.uid and len(chain) < 2)
                target = os.readlink(name, dir_fd=folder)
                require(target in ("python3", version) and target != name)
                chain.append((name, stamp(s), target))
                name = target
        raise ValueError

    def distributions(self, site):
        for folder in names(site):
            if not folder.endswith(".dist-info"):
                continue
            with directory(site, folder, self.device) as meta:
                _, raw = self.read(meta, "METADATA", ["dist", folder], 2 * MIB, metadata=True)
            headers = BytesHeaderParser().parsebytes(raw)
            require(len(headers.get_all("Name", [])) == len(headers.get_all("Version", [])) == 1)
            self.add("dist", headers["Name"], headers["Version"])

    def marker(self, parent, name):
        try:
            s = info(parent, name)
        except FileNotFoundError:
            return "absent"
        self.files.append(["stat-only", name, stamp(s)])
        if stat.S_ISLNK(s.st_mode):
            return "link-not-followed"
        require(stat.S_ISREG(s.st_mode))
        return "regular"

    def inspect(self, root):
        with phase("conda"):
            version = self.conda(root)
        with phase("interpreter"):
            exe = self.interpreter(root, version)
        modules = {}
        with directory(root, "lib", self.device) as lib:
            native = self.marker(lib, "lib" + version + ".so")
            with directory(lib, version, self.device) as py:
                with directory(py, "site-packages", self.device) as site:
                    with phase("dist"):
                        self.distributions(site)
                    for module in ("torch", "numpy", "packaging"):
                        try:
                            info(site, module)
                        except FileNotFoundError:
                            continue
                        with directory(site, module, self.device) as pkg:
                            modules[module], _ = self.read(pkg, "__init__.py", module, 4 * MIB)
        a, b = self.packages.values()
        conflicts = sum(a[k] != b[k] for k in a.keys() & b.keys())
        return dict(
            executable=exe,
            modules=modules,
            libpython=native,
            hardlinked_files=self.linked,
            metadata_bytes=self.metadata_bytes,
            content_bytes=self.content_bytes,
            files_digest=digest(self.files),
            records_digest=digest(self.packages),
            counts={k: len(v) for k, v in self.packages.items()},
            selected={
                k: {n: v[n] for n in sorted(v.keys() & NAMES)} for k, v in self.packages.items()
            },
            duplicates=self.duplicates,
            conflicts=conflicts,
        )


class Unsupported(ValueError):
    pass


@contextmanager
def phase(label):
    try:
        yield
    except Unsupported:
        raise
    except (ValueError, KeyError, OSError, TypeError) as exc:
        raise Unsupported(label) from exc


def observe(fd, relative):
    parts = relative.split("/")
    require(len(parts) == 3 and parts[:2] == ["miniconda3", "envs"])
    require(re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.-]{0,63}", parts[2]))
    with directory(fd, parts[0]) as base, directory(base, parts[1]) as envs:
        with directory(envs, parts[2]) as root:
            chain = [identity(os.fstat(x)) for x in (base, envs, root)]
            require(all(s[2] == os.getuid() and not s[4] & 0o002 for s in chain))
            with phase("layout"):
                facts = Observation(root).inspect(root)
            require(identity(os.fstat(root)) == chain[-1])
            return dict(prefix=digest([relative, chain]), **facts)


def main():
    signal.alarm(12)
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    resource.setrlimit(resource.RLIMIT_AS, (256 * MIB, 256 * MIB))
    resource.setrlimit(resource.RLIMIT_CPU, (10, 10))
    raw = sys.stdin.buffer.read(1025)
    req = json.loads(raw, object_pairs_hook=unique)
    require(len(raw) <= 1024 and encode(req) == raw and set(req) == {"system", "prefix"})
    home = Path(os.environ["HOME"])
    with home_dir(home) as fd:
        system = system_identity(home, fd)
        require(system == req["system"])
        result = observe(fd, req["prefix"])
    facts = dict(system=system, **result)
    usage = resource.getrusage(resource.RUSAGE_SELF)
    out = encode(
        dict(
            request=sha(raw),
            observed=int(time.time()),
            fingerprint=digest(["p04-field-v1", facts]),
            facts=facts,
            cpu_us=int((usage.ru_utime + usage.ru_stime) * 1000000),
            peak_kib=usage.ru_maxrss,
        )
    )
    require(len(out) <= 8191)
    sys.stdout.buffer.write(out + b"\n")


if __name__ == "__main__":
    try:
        main()
    except Unsupported as exc:
        sys.stdout.buffer.write(encode(dict(unsupported=exc.args[0])) + b"\n")
        raise SystemExit(2) from None
    except Exception:
        raise SystemExit(2) from None
