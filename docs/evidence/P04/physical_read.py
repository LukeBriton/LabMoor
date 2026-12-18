"""P04 IV. Single approved alias and independent physical traversal. Linux only."""

import hashlib
import json
import os
import re
import signal
import stat
import sys
import time
from contextlib import ExitStack, contextmanager
from email.parser import BytesHeaderParser
from pathlib import Path

MIB = 1 << 20
NAMES = frozenset(
    "python pytorch torch torchvision pytorch_cuda numpy scipy transformers packaging pip".split()
)
ZERO = "0" * 64
PATH = getattr(os, "O_PATH", 0)
STEPS = ("chain", "observe", "compare")


def require(condition):
    if not condition:
        raise ValueError


def encode(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("ascii")


def digest(value):
    return hashlib.sha256(encode(value)).hexdigest()


def unique(pairs):
    row = dict(pairs)
    require(len(row) == len(pairs))
    return row


def parse(raw):
    require(0 < len(raw) <= 2048 and raw.isascii())
    req = json.loads(raw, object_pairs_hook=unique)
    require(encode(req) == raw and set(req) == {"scope", "step", "chain"})
    scope = req["scope"]
    require(set(scope) == {"home", "login", "alias", "base", "logical", "system", "boundary"})
    require(scope["boundary"] == "optional-first-only")
    require(re.fullmatch(r"(/[A-Za-z0-9_][A-Za-z0-9_.-]{0,63}){2}", scope["base"]))
    require(re.fullmatch(r"miniconda3/envs/[A-Za-z0-9_][A-Za-z0-9_.-]{0,63}", scope["logical"]))
    for val in (req["chain"], *(scope[k] for k in ("login", "home", "alias", "system"))):
        require(re.fullmatch("[0-9a-f]{64}", val))
    require(req["step"] in STEPS and (req["step"] == "chain") == (req["chain"] == ZERO))
    return req


def stamp(s):
    return [s.st_dev, s.st_ino, s.st_uid, s.st_gid, s.st_mode, s.st_ctime_ns, s.st_nlink, s.st_size]


def mount(fd):
    handle = os.open(f"/proc/{os.getpid()}/fdinfo/{fd}", os.O_RDONLY | os.O_NOFOLLOW)
    with os.fdopen(handle, "rb") as f:
        data = f.read(4097)
    values = re.findall(rb"^mnt_id:\s*([0-9]{1,20})$", data, re.MULTILINE)
    require(len(data) <= 4096 and len(values) == 1 and int(values[0]) > 0)
    return int(values[0])


def status(parent, name):
    return os.stat(name, dir_fd=parent, follow_symlinks=False)


def snapshot(fd):
    s = os.fstat(fd)
    return stamp(s) + [s.st_mtime_ns, mount(fd)]


@contextmanager
def pin(parent, name, flags=PATH, expected=None):
    require(
        (name != "." or flags == (os.O_RDONLY | os.O_DIRECTORY))
        and (
            (parent is None and name == "/")
            or (parent is not None and name not in ("", "..") and "/" not in name)
        )
    )
    before = status(parent, name)
    if expected is not None:
        require(stamp(before) + [before.st_mtime_ns] == expected[:-1])
    fd = os.open(name, flags | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=parent)
    try:
        state = snapshot(fd)
        require(state[:-1] == stamp(before) + [before.st_mtime_ns])
        require(expected is None or state == expected)
        yield fd, state
        after = status(parent, name)
        require(snapshot(fd) == state and state[:-1] == stamp(after) + [after.st_mtime_ns])
    finally:
        os.close(fd)


class Tree:
    """Track every name by its parent. Reopen relative to verified descriptors at the end."""

    def __init__(self):
        self.children = {}
        self.entries = []
        self.paths = {}
        self.boundary = False
        self.uid = os.getuid()
        require(self.uid and self.uid == os.geteuid())

    @contextmanager
    def node(self, parent, name, *, first=False, home=False, optional=False):
        key = self.paths[parent] if parent is not None else ()
        path = key + (name,)
        try:
            status(parent, name)
        except FileNotFoundError:
            if not optional:
                raise
            state = None
        else:
            with pin(parent, name) as (fd, state):
                if parent is not None:
                    old = snapshot(parent)
                    changed = old[-1] != state[-1]
                    require(changed or old[0] == state[0])
                    require(first or home or not changed)
                    if first:
                        self.boundary = changed
                if stat.S_ISDIR(state[4]):
                    require(os.access(".", os.X_OK, dir_fd=fd, effective_ids=True))
                self.paths[fd] = path
                self.children.setdefault(key, []).append((name, state))
                self.entries.append([path, state])
                yield fd, state
                del self.paths[fd]
                return
        self.children.setdefault(key, []).append((name, None))
        self.entries.append([path, None])
        yield None, None

    def recheck(self, parent=None, key=()):
        for name, state in self.children.get(key, ()):
            if state is None:
                try:
                    status(parent, name)
                except FileNotFoundError:
                    continue
                raise ValueError
            with pin(parent, name, expected=state) as (fd, _):
                self.recheck(fd, key + (name,))

    def directory(self, stack, parent, name, *, owned=True, **options):
        fd, state = stack.enter_context(self.node(parent, name, **options))
        if state is None:
            return None
        require(stat.S_ISDIR(state[4]))
        if owned:
            require(state[2] == self.uid and not state[4] & 0o002)
        return fd

    def names(self, fd):
        # Only the two explicitly enumerable metadata directories need read permission.
        names = []
        with pin(fd, ".", os.O_RDONLY | os.O_DIRECTORY, snapshot(fd)) as (scan, _):
            with os.scandir(scan) as rows:
                for entry in rows:
                    require(len(names) < 2048)
                    names.append(entry.name)
        return sorted(names)


def content(parent, name, state, cap, capture=False):
    require(stat.S_ISREG(state[4]) and not state[4] & 0o6002)
    require(state[6] >= 1 and 0 < state[7] <= cap)
    sha = hashlib.sha256()
    raw = bytearray()
    with pin(parent, name, os.O_RDONLY, state) as (fd, _):
        left = state[7]
        while left:
            part = os.read(fd, min(left, 65536))
            require(part)
            left -= len(part)
            sha.update(part)
            if capture:
                raw.extend(part)
        require(not os.read(fd, 1))
    return sha.hexdigest(), bytes(raw)


def system_identity(home, fd):
    exe = Path("/usr/bin/python3").resolve(strict=True)
    require(re.fullmatch(r"/usr/bin/python3\.[0-9]{2}", str(exe)))
    require(exe.samefile("/proc/self/exe") and exe.samefile(sys.executable))
    parent = os.open("/usr/bin", PATH | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        with pin(parent, exe.name) as (_, s):
            require(s[2] == 0 and not s[4] & 0o022 and s[6] == 1)
            binary, _ = content(parent, exe.name, s, 128 * MIB)
    finally:
        os.close(parent)
    root = os.fstat(fd)
    return digest(
        [
            os.getuid(),
            home,
            root.st_dev,
            root.st_ino,
            stat.S_IMODE(root.st_mode),
            sys.version.split()[0],
            str(exe),
            binary,
            s[0],
            s[1],
            s[7],
            stat.S_IMODE(s[4]),
            os.uname().machine,
        ]
    )


def verify_alias(home, scope):
    s = status(home, "miniconda3")
    require(stat.S_ISLNK(s.st_mode) and s.st_uid == os.getuid() and s.st_nlink == 1)
    require(s.st_size == len(scope["base"]) and digest(stamp(s)) == scope["alias"])
    require(os.readlink("miniconda3", dir_fd=home) == scope["base"])
    require(stamp(status(home, "miniconda3")) == stamp(s))


def login(tree, stack, root, home, scope):
    uid = tree.uid
    require(digest([uid, home]) == scope["login"])
    parts = home.split("/")
    require(parts[0] == "" and 2 <= len(parts) <= 13)
    fd = root
    for name in parts[1:]:
        require(name not in ("", ".", ".."))
        fd = tree.directory(stack, fd, name, owned=False, home=True)
    s = os.fstat(fd)
    require(s.st_uid == uid and not s.st_mode & 0o022)
    require(digest([uid, home, s.st_dev, s.st_ino, stat.S_IMODE(s.st_mode)]) == scope["home"])
    require(system_identity(home, fd) == scope["system"])
    with tree.node(fd, "miniconda3"):
        verify_alias(fd, scope)
    return fd


class Observation:
    def __init__(self, tree):
        self.tree = tree
        self.files = []
        self.packages = {"conda": {}, "dist": {}}
        self.metadata = self.total = self.links = 0

    def read(self, parent, name, s, limit, metadata=False):
        require(s[2] == self.tree.uid)
        if metadata:
            limit = min(limit, 16 * MIB - self.metadata)
        h, raw = content(parent, name, s, limit, metadata)
        self.metadata += len(raw)
        self.total += s[7]
        self.links += int(s[6] > 1)
        self.files.append([self.tree.paths[parent], name, h])
        return h, raw

    def package(self, parent, name, source):
        with self.tree.node(parent, name) as (_, s):
            _, raw = self.read(parent, name, s, 2 * MIB, True)
        if source == "conda":
            data = json.loads(raw, object_pairs_hook=unique)
            key, version = data["name"], data["version"]
        else:
            headers = BytesHeaderParser().parsebytes(raw)
            require(len(headers.get_all("Name", [])) == len(headers.get_all("Version", [])) == 1)
            key, version = headers["Name"], headers["Version"]
        require(re.fullmatch(r"[A-Za-z0-9_.-]{1,128}", key))
        require(re.fullmatch(r"[A-Za-z0-9_.+!-]{1,128}", version))
        key = re.sub("[-_.]+", "_", key.lower())
        if key in self.packages[source]:
            raise Refusal("duplicate")
        if source == "dist" and self.packages["conda"].get(key, version) != version:
            raise Refusal("conflict")
        self.packages[source][key] = version

    def interpreter(self, root, version):
        with ExitStack() as stack:
            folder = self.tree.directory(stack, root, "bin")
            name = "python"
            for hops in range(3):
                with self.tree.node(folder, name) as (_, s):
                    if not stat.S_ISLNK(s[4]):
                        require(s[4] & 0o100)
                        h, _ = self.read(folder, name, s, 128 * MIB)
                        return dict(sha256=h, hops=hops, hardlinked=s[6] > 1)
                    require(hops < 2 and s[2] == self.tree.uid and s[6] == 1)
                    target = os.readlink(name, dir_fd=folder)
                    require(target in ("python3", version) and target != name)
                    self.files.append(["link", name, target])
                    name = target
        raise ValueError

    def inspect(self, root, meta):
        with stage("conda"):
            for name in self.tree.names(meta):
                if name.endswith(".json"):
                    self.package(meta, name, "conda")
            version = self.packages["conda"]["python"]
            require(re.fullmatch(r"3\.[0-9]{1,2}\.[0-9]{1,3}", version))
            version = "python" + version.rsplit(".", 1)[0]
        with stage("interpreter"):
            exe = self.interpreter(root, version)
        modules = {}
        with ExitStack() as stack:
            lib = self.tree.directory(stack, root, "lib")
            native = "absent"
            with self.tree.node(lib, "lib" + version + ".so", optional=True) as (_, s):
                if s is not None:
                    require(s[2] == self.tree.uid and (stat.S_ISREG(s[4]) or stat.S_ISLNK(s[4])))
                    native = "link-not-followed" if stat.S_ISLNK(s[4]) else "regular"
            py = self.tree.directory(stack, lib, version)
            site = self.tree.directory(stack, py, "site-packages")
            with stage("dist"):
                for folder in self.tree.names(site):
                    if folder.endswith(".dist-info"):
                        with ExitStack() as one:
                            dist = self.tree.directory(one, site, folder)
                            self.package(dist, "METADATA", "dist")
            with stage("module"):
                for key in ("torch", "numpy", "packaging"):
                    pkg = self.tree.directory(stack, site, key, optional=True)
                    if pkg is not None:
                        with self.tree.node(pkg, "__init__.py") as (_, s):
                            modules[key], _ = self.read(pkg, "__init__.py", s, 4 * MIB)
        return dict(
            executable=exe,
            modules=modules,
            libpython=native,
            hardlinked_files=self.links,
            metadata_bytes=self.metadata,
            content_bytes=self.total,
            files_digest=digest([self.tree.entries, self.files]),
            records_digest=digest(self.packages),
            counts={k: len(v) for k, v in self.packages.items()},
            selected={
                k: {n: v[n] for n in sorted(v.keys() & NAMES)} for k, v in self.packages.items()
            },
        )


class Refusal(ValueError):
    pass


@contextmanager
def stage(label):
    try:
        yield
    except Refusal:
        raise
    except Exception as exc:
        raise Refusal(label) from exc


def inspect(req, home):
    scope = req["scope"]
    tree = Tree()
    facts = None
    with ExitStack() as stack:
        with stage("login"):
            start = tree.directory(stack, None, "/", owned=False)
            account = login(tree, stack, start, home, scope)
        with stage("physical"):
            root = start
            parts = scope["base"][1:].split("/") + scope["logical"].split("/")[1:]
            for i, name in enumerate(parts):
                root = tree.directory(stack, root, name, first=i == 0, owned=i != 0)
        with stage("marker"):
            meta = tree.directory(stack, root, "conda-meta")
            with tree.node(meta, "history") as (_, s):
                require(stat.S_ISREG(s[4]) and s[2] == tree.uid and not s[4] & 0o6002)
            chain = digest(["p04-chain-v1", scope, tree.entries])
        if req["step"] != "chain":
            with stage("chain"):
                require(chain == req["chain"])
            with stage("layout"):
                facts = Observation(tree).inspect(root, meta)
        with stage("recheck"):
            tree.recheck()
            verify_alias(account, scope)
    return dict(
        chain=chain,
        boundary=tree.boundary,
        facts=facts,
        fingerprint=digest(["p04-static-v1", chain, facts]) if facts else None,
    )


def main():
    import resource

    signal.alarm(12)
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    resource.setrlimit(resource.RLIMIT_AS, (256 * MIB, 256 * MIB))
    resource.setrlimit(resource.RLIMIT_CPU, (10, 10))
    with stage("input"):
        req = parse(sys.stdin.buffer.read(2049))
    result = inspect(req, os.environ["HOME"])
    usage = resource.getrusage(resource.RUSAGE_SELF)
    raw = (
        encode(
            dict(
                request=digest(req),
                observed=int(time.time()),
                **result,
                cpu_us=int((usage.ru_utime + usage.ru_stime) * 1000000),
                peak_kib=usage.ru_maxrss,
            )
        )
        + b"\n"
    )
    require(len(raw) <= 8192)
    sys.stdout.buffer.write(raw)


if __name__ == "__main__":
    try:
        main()
    except Refusal as exc:
        sys.stdout.buffer.write(encode(dict(refused=exc.args[0])) + b"\n")
        raise SystemExit(2) from None
    except Exception:
        raise SystemExit(2) from None
