"""Batch V. Fixed external Conda read on Linux. No directory or link discovery."""

import errno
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
ZERO = "0" * 64
STEPS = ("chain", "observe", "compare")
NAMES = frozenset(
    "python pytorch torch torchvision pytorch_cuda numpy scipy transformers packaging pip".split()
)
PATH = getattr(os, "O_PATH", 0)
REQUEST = ("input", 0)
OS_ERRORS = frozenset(
    "EACCES EPERM ELOOP ENOENT ENOTDIR EIO ESTALE EOVERFLOW EINVAL ENAMETOOLONG ENOSYS "
    "ENODEV EXDEV EBADF EBUSY ENOMEM EMFILE ENFILE EINTR EISDIR ETIMEDOUT EOPNOTSUPP".split()
)


def encode(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("ascii")


def digest(value):
    return hashlib.sha256(encode(value)).hexdigest()


class Failure(ValueError):
    def __init__(self, at, predicate, error="NONE"):
        self.detail = dict(
            stage=at[0], index=at[1], predicate=predicate, error=error, recheck=len(at) == 3
        )
        super().__init__(predicate)


def check(ok, at, predicate):
    if not ok:
        raise Failure(at, predicate)


def call(at, predicate, func, *args, **kwargs):
    try:
        return func(*args, **kwargs)
    except Failure:
        raise
    except OSError as exc:
        code = errno.errorcode.get(exc.errno)
        raise Failure(at, predicate, code if code in OS_ERRORS else "OTHER") from None
    except MemoryError:
        raise Failure(at, predicate, "ENOMEM") from None
    except (ValueError, TypeError, RuntimeError, OverflowError, KeyError, IndexError):
        raise Failure(at, predicate, "INVALID") from None


def document(at, raw):
    def unique(items):
        obj = dict(items)
        check(len(obj) == len(items), at, "json_duplicate")
        return obj

    def invalid(_):
        raise Failure(at, "json_number")

    obj = call(at, "json_decode", json.loads, raw, object_pairs_hook=unique, parse_constant=invalid)
    check(type(obj) is dict, at, "json_object")
    return obj


def parse(raw):
    at = REQUEST
    check(0 < len(raw) <= 2048 and raw.isascii(), at, "input_bytes")
    req = document(at, raw)
    check(call(at, "canonical", encode, req) == raw, at, "canonical")
    check(set(req) == {"step", "scope", "chain", "parts"}, at, "keys")
    s = req["scope"]
    check(
        type(s) is dict
        and set(s) == set("login home alias system logical base boundary policy depth".split()),
        at,
        "scope",
    )
    check(s["boundary"] == "optional-first-only", at, "boundary")
    check(s["policy"] in ("owner", "owner-or-site-ro"), at, "policy")
    for k, pattern in (
        ("logical", r"miniconda3/envs/[A-Za-z0-9_][A-Za-z0-9_.-]{0,63}"),
        ("base", r"(/[A-Za-z0-9_][A-Za-z0-9_.-]{0,63}){2}"),
    ):
        check(type(s[k]) is str and re.fullmatch(pattern, s[k]), at, "prefix")
    check(type(s["depth"]) is int and 1 <= s["depth"] <= 12, at, "home_depth")
    parts = req["parts"]
    check(
        type(parts) is list and len(parts) == (0 if req["step"] == "chain" else s["depth"] + 8),
        at,
        "part_count",
    )
    for v in (req["chain"], *parts, *(s[k] for k in ("login", "home", "alias", "system"))):
        check(type(v) is str and re.fullmatch("[0-9a-f]{64}", v), at, "identity_form")
    check(req["step"] in STEPS and (req["step"] == "chain") == (req["chain"] == ZERO), at, "step")
    if parts:
        check(req["chain"] == digest(["p04-path-v2", s, parts]), at, "chain_input")
    return req


def mount(fd, at):
    f = call(
        at, "fdinfo_open", os.open, f"/proc/{os.getpid()}/fdinfo/{fd}", os.O_RDONLY | os.O_NOFOLLOW
    )
    try:
        with call(at, "fdinfo_stream", os.fdopen, f, "rb", closefd=False) as stream:
            data = call(at, "fdinfo_read", stream.read, 4097)
    finally:
        call(at, "close", os.close, f)
    ids = re.findall(rb"^mnt_id:\s*([0-9]{1,20})$", data, re.MULTILINE)
    check(len(data) <= 4096 and len(ids) == 1 and int(ids[0]) > 0, at, "mount_id")
    return int(ids[0])


def stamp(s, listing=False):
    identity = [s.st_dev, s.st_ino, s.st_uid, s.st_gid, s.st_mode]
    if stat.S_ISDIR(s.st_mode) and not listing:
        return identity
    return identity + [s.st_ctime_ns, s.st_nlink, s.st_size, s.st_mtime_ns]


def lookup(parent, name, at, optional=False):
    try:
        return call(at, "lstat", os.stat, name, dir_fd=parent, follow_symlinks=False)
    except Failure as exc:
        if optional and exc.detail["error"] == "ENOENT":
            return None
        raise


def compare(at, expected, actual):
    for i, code in enumerate(
        (
            "device_changed",
            "inode_changed",
            "owner_changed",
            "group_changed",
            "mode_changed",
            "ctime_changed",
            "links_changed",
            "size_changed",
            "mtime_changed",
        )
    ):
        if i < len(expected):
            check(len(actual) > i and expected[i] == actual[i], at, code)


def verify(fd, at, state, listing):
    compare(at, state[0], stamp(call(at, "fstat", os.fstat, fd), listing))
    check(mount(fd, at) == state[1], at, "mount_changed")


@contextmanager
def pin(parent, name, at, state, flags=PATH, listing=False):
    before = lookup(parent, name, at)
    compare(at, state[0], stamp(before, listing))
    fd = call(
        at,
        "open_read" if flags != PATH else "open_path",
        os.open,
        name,
        flags | os.O_NOFOLLOW | os.O_NONBLOCK,
        dir_fd=parent,
    )
    try:
        verify(fd, at, state, listing)
        yield fd
        verify(fd, at, state, listing)
        compare(at, state[0], stamp(lookup(parent, name, at), listing))
    finally:
        call(at, "close", os.close, fd)


def policy(at, s, uid, selected, writable):
    check(not s[4] & 0o002, at, "other_write")
    if s[2] == uid:
        return "owner"
    check(selected == "owner-or-site-ro", at, "owner_required")
    check(not s[4] & 0o020, at, "shared_group_write")
    check(not writable, at, "shared_effective_write")
    return "admin" if s[2] == 0 else "site"


class Tree:
    def __init__(self, req, stack):
        self.scope = req["scope"]
        self.expected = req["parts"]
        self.stack = stack
        self.entries = []
        self.nodes = {}
        self.roles = set()
        self.uid = os.getuid()
        self.boundary = False

    @contextmanager
    def node(
        self, parent, name, at, *, kind="directory", external=True, optional=False, listing=False
    ):
        check(
            (parent is None and name == "/")
            or (parent is not None and name not in ("", ".", "..") and "/" not in name),
            at,
            "component",
        )
        before = lookup(parent, name, at, optional)
        parent_path = () if parent is None else self.nodes[parent][0]
        path = parent_path + (name,)
        if before is None:
            self.entries.append((path, at, None, False))
            yield None, None
            return
        s = stamp(before, listing)
        mode = s[4]
        if kind == "directory":
            check(not stat.S_ISLNK(mode), at, "directory_link")
            check(stat.S_ISDIR(mode), at, "not_directory")
        elif kind == "file":
            check(not stat.S_ISLNK(mode), at, "file_link")
            check(stat.S_ISREG(mode), at, "not_regular")
        elif kind == "alias":
            check(stat.S_ISLNK(mode), at, "not_alias")
        else:
            check(stat.S_ISLNK(mode) or stat.S_ISREG(mode), at, "not_file_or_link")
        fd = call(at, "open_path", os.open, name, PATH | os.O_NOFOLLOW, dir_fd=parent)
        try:
            state = (s, mount(fd, at))
            verify(fd, at, state, listing)
            if parent is not None:
                _, old, _, _ = self.nodes[parent]
                changed = state[1] != old[1]
                if at == ("physical", 1):
                    self.boundary = changed
                elif at[0] != "home":
                    check(not changed, at, "mount_boundary")
                check(changed or s[0] == old[0][0], at, "device_boundary")
            if kind == "directory":
                check(
                    call(
                        at, "search_check", os.access, ".", os.X_OK, dir_fd=fd, effective_ids=True
                    ),
                    at,
                    "search",
                )
            if external and not stat.S_ISLNK(mode):
                writable = s[2] != self.uid and call(
                    at,
                    "write_check",
                    os.access,
                    name,
                    os.W_OK,
                    dir_fd=parent,
                    follow_symlinks=False,
                    effective_ids=True,
                )
                self.roles.add(policy(at, s, self.uid, self.scope["policy"], writable))
            if external and stat.S_ISLNK(mode):
                check(
                    s[2] == self.uid or (self.scope["policy"] == "owner-or-site-ro" and s[2] == 0),
                    at,
                    "link_owner",
                )
                check(s[6] == 1, at, "link_count")
            self.nodes[fd] = (path, state, at, listing)
            self.entries.append((path, at, state, listing))
            if len(self.entries) <= len(self.expected):
                check(
                    digest(self.entries[-1]) == self.expected[len(self.entries) - 1],
                    at,
                    "component_binding",
                )
            yield fd, state
            verify(fd, at, state, listing)
            compare(at, s, stamp(lookup(parent, name, at), listing))
        finally:
            self.nodes.pop(fd, None)
            call(at, "close", os.close, fd)

    def directory(self, parent, name, at, **kw):
        return self.stack.enter_context(self.node(parent, name, at, **kw))[0]

    def names(self, fd):
        _, state, at, listing = self.nodes[fd]
        if at == ("marker", 1):
            at = ("conda", 0)
        check(listing, at, "enumeration_scope")
        with pin(fd, ".", at, state, os.O_RDONLY | os.O_DIRECTORY, True) as handle:
            rows = []
            with call(at, "scandir", os.scandir, handle) as scan:
                while True:
                    entry = call(at, "readdir", next, scan, None)
                    if entry is None:
                        break
                    check(len(rows) < 2048, at, "entry_limit")
                    rows.append(entry.name)
            return sorted(rows)

    def recheck(self):
        children = {}
        for path, at, state, listing in self.entries:
            children.setdefault(path[:-1], []).append((path, (*at, True), state, listing))

        def walk(parent, key):
            for path, at, state, listing in children.get(key, ()):
                if state is None:
                    check(lookup(parent, path[-1], at, True) is None, at, "appeared")
                else:
                    with pin(parent, path[-1], at, state, listing=listing) as fd:
                        walk(fd, path)

        walk(None, ())


def read(parent, name, state, at, cap, capture=False):
    s = state[0]
    check(stat.S_ISREG(s[4]), at, "not_regular")
    check(not s[4] & 0o6000, at, "setid")
    check(s[6] > 0, at, "links")
    check(s[7] > 0, at, "empty_file")
    check(s[7] <= cap, at, "file_limit")
    sha = hashlib.sha256()
    raw = bytearray()
    with pin(parent, name, at, state, os.O_RDONLY) as fd:
        left = s[7]
        while left:
            block = call(at, "read", os.read, fd, min(65536, left))
            check(block, at, "short_read")
            left -= len(block)
            sha.update(block)
            if capture:
                raw.extend(block)
        check(not call(at, "eof", os.read, fd, 1), at, "grew")
    return sha.hexdigest(), bytes(raw)


def system(home, fd):
    at = ("system", 0)
    exe = call(at, "resolve", Path("/usr/bin/python3").resolve, strict=True)
    check(re.fullmatch(r"/usr/bin/python3\.[0-9]{2}", str(exe)), at, "system_path")
    check(call(at, "proc_compare", exe.samefile, "/proc/self/exe"), at, "process_exe")
    check(call(at, "sys_compare", exe.samefile, sys.executable), at, "sys_exe")
    parent = call(at, "bin_open", os.open, "/usr/bin", PATH | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        s = stamp(lookup(parent, exe.name, at))
        check(stat.S_ISREG(s[4]), at, "not_regular")
        check(s[2] == 0, at, "system_owner")
        check(not s[4] & 0o022, at, "system_write")
        check(s[6] == 1, at, "system_links")
        binary, _ = read(parent, exe.name, (s, mount(parent, at)), at, 128 * MIB)
    finally:
        call(at, "close", os.close, parent)
    st = call(at, "fstat", os.fstat, fd)
    return digest(
        [
            os.getuid(),
            home,
            st.st_dev,
            st.st_ino,
            stat.S_IMODE(st.st_mode),
            sys.version.split()[0],
            str(exe),
            binary,
            s[0],
            s[1],
            s[7],
            stat.S_IMODE(s[4]),
            call(at, "uname", os.uname).machine,
        ]
    )


def alias(fd, scope, at):
    s = stamp(lookup(fd, "miniconda3", at))
    check(stat.S_ISLNK(s[4]), at, "not_alias")
    check(s[2] == os.getuid(), at, "alias_owner")
    check(s[6] == 1, at, "link_count")
    check(digest(s[:8]) == scope["alias"], at, "alias_identity")
    literal = call(at, "readlink", os.readlink, "miniconda3", dir_fd=fd)
    check(literal == scope["base"], at, "alias_literal")
    compare(at, s, stamp(lookup(fd, "miniconda3", at)))


def login(t, home):
    at = ("login", 0)
    uid = t.uid
    scope = t.scope
    check(uid and uid == os.geteuid(), at, "real_uid")
    check(isinstance(home, str) and digest([uid, home]) == scope["login"], at, "login_binding")
    parts = home.split("/")
    check(parts[0] == "" and len(parts) == scope["depth"] + 1, at, "home_form")
    root = t.directory(None, "/", at, external=False)
    fd = root
    for i, name in enumerate(parts[1:], 1):
        fd = t.directory(fd, name, ("home", i), external=False)
    s = call(at, "fstat", os.fstat, fd)
    check(s.st_uid == uid, at, "home_owner")
    check(not s.st_mode & 0o022, at, "home_write")
    check(
        digest([uid, home, s.st_dev, s.st_ino, stat.S_IMODE(s.st_mode)]) == scope["home"],
        at,
        "home_binding",
    )
    check(system(home, fd) == scope["system"], ("system", 0), "system_binding")
    at = ("alias", 1)
    with t.node(fd, "miniconda3", at, kind="alias", external=False):
        alias(fd, scope, at)
    return root, fd


class Sample:
    def __init__(self, t):
        self.t = t
        self.files = []
        self.groups = {"conda": {}, "dist": {}}
        self.total = self.metadata = self.linked = 0

    def file(self, parent, name, state, at, cap, meta=False):
        size = state[0][7]
        if meta:
            check(self.metadata + size <= 16 * MIB, at, "metadata_limit")
        sha, raw = read(parent, name, state, at, cap, meta)
        self.total += size
        self.metadata += len(raw)
        self.linked += int(state[0][6] > 1)
        self.files.append([at, sha])
        return sha, raw

    def package(self, fd, name, at):
        with self.t.node(fd, name, at, kind="file") as (_, state):
            _, raw = self.file(fd, name, state, at, 2 * MIB, True)
        source = at[0]
        if source == "conda":
            row = document(at, raw)
            key, version = row.get("name"), row.get("version")
        else:
            headers = call(at, "headers", BytesHeaderParser().parsebytes, raw)
            for label in ("Name", "Version"):
                check(
                    len(headers.get_all(label, [])) == 1,
                    at,
                    "name_header" if label == "Name" else "version_header",
                )
            key, version = headers["Name"], headers["Version"]
        check(
            isinstance(key, str) and re.fullmatch(r"[A-Za-z0-9_.-]{1,128}", key), at, "package_name"
        )
        check(
            isinstance(version, str) and re.fullmatch(r"[A-Za-z0-9_.+!-]{1,128}", version),
            at,
            "package_version",
        )
        key = re.sub("[-_.]+", "_", key.lower())
        check(key not in self.groups[source], at, "package_duplicate")
        check(self.groups["conda"].get(key, version) == version, at, "version_conflict")
        self.groups[source][key] = version

    def interpreter(self, root, version):
        folder = self.t.directory(root, "bin", ("interpreter", 0))
        name = "python"
        for i in range(1, 4):
            at = ("interpreter", i)
            with self.t.node(folder, name, at, kind="either") as (_, state):
                s = state[0]
                if not stat.S_ISLNK(s[4]):
                    check(s[4] & 0o100, at, "executable_bit")
                    sha, _ = self.file(folder, name, state, at, 128 * MIB)
                    return dict(sha256=sha, hops=i - 1, hardlinked=s[6] > 1)
                check(i < 3, at, "link_depth")
                target = call(at, "readlink", os.readlink, name, dir_fd=folder)
                check(target in ("python3", version), at, "link_target")
                check(name != target, at, "link_loop")
                self.files.append([at, target])
                name = target

    def inspect(self, root, meta):
        for i, name in enumerate(self.t.names(meta), 1):
            if name.endswith(".json"):
                self.package(meta, name, ("conda", i))
        version = self.groups["conda"].get("python")
        check(version is not None, ("conda", 0), "python_record")
        check(re.fullmatch(r"3\.[0-9]{1,2}\.[0-9]{1,3}", version), ("conda", 0), "python_version")
        version = "python" + version.rsplit(".", 1)[0]
        exe = self.interpreter(root, version)
        lib = self.t.directory(root, "lib", ("library", 1))
        native = "absent"
        with self.t.node(
            lib, "lib" + version + ".so", ("library", 2), kind="either", optional=True
        ) as (_, state):
            if state:
                native = "link-not-followed" if stat.S_ISLNK(state[0][4]) else "regular"
        py = self.t.directory(lib, version, ("library", 3))
        site = self.t.directory(py, "site-packages", ("dist", 0), listing=True)
        for i, name in enumerate(self.t.names(site), 1):
            if name.endswith(".dist-info"):
                with self.t.node(site, name, ("dist_dir", i)) as (folder, _):
                    self.package(folder, "METADATA", ("dist", i))
        modules = {}
        for i, name in enumerate(("torch", "numpy", "packaging"), 1):
            folder = self.t.directory(site, name, ("module_dir", i), optional=True)
            if folder is not None:
                at = ("module", i)
                with self.t.node(folder, "__init__.py", at, kind="file") as (_, state):
                    modules[name], _ = self.file(folder, "__init__.py", state, at, 4 * MIB)
        return dict(
            executable=exe,
            modules=modules,
            libpython=native,
            hardlinked_files=self.linked,
            metadata_bytes=self.metadata,
            content_bytes=self.total,
            files_digest=call(
                ("fingerprint", 1), "files_hash", digest, [self.t.entries, self.files]
            ),
            records_digest=call(("fingerprint", 2), "records_hash", digest, self.groups),
            counts={k: len(v) for k, v in self.groups.items()},
            selected={
                k: {n: v[n] for n in sorted(v.keys() & NAMES)} for k, v in self.groups.items()
            },
        )


def inspect(req, home):
    scope = req["scope"]
    with ExitStack() as stack:
        t = Tree(req, stack)
        root, fd = login(t, home)
        for i, name in enumerate(scope["base"][1:].split("/") + scope["logical"].split("/")[1:], 1):
            root = t.directory(root, name, ("physical", i), external=i != 1)
        meta = t.directory(root, "conda-meta", ("marker", 1), listing=True)
        with t.node(meta, "history", ("marker", 2), kind="file") as (_, state):
            check(not state[0][4] & 0o6000, ("marker", 2), "setid")
        parts = [call(item[1], "part_hash", digest, item) for item in t.entries]
        chain = call(("chain", 0), "chain_hash", digest, ["p04-path-v2", scope, parts])
        facts = fp = None
        if req["step"] != "chain":
            check(req["chain"] == chain, ("chain", 0), "binding_changed")
            facts = Sample(t).inspect(root, meta)
            fp = call(("fingerprint", 3), "static_hash", digest, ["p04-site-v1", chain, facts])
        t.recheck()
        alias(fd, scope, ("alias", 1, True))
    return dict(
        chain=chain,
        parts=parts,
        boundary=t.boundary,
        roles=sorted(t.roles),
        facts=facts,
        fingerprint=fp,
    )


def response(raw, home):
    import resource

    identity = hashlib.sha256(raw).hexdigest()
    try:
        value = inspect(parse(raw), home)
        usage = call(("output", 0), "usage", resource.getrusage, resource.RUSAGE_SELF)
        obj = dict(
            request=identity,
            observed=int(time.time()),
            **value,
            cpu_us=int((usage.ru_utime + usage.ru_stime) * 1000000),
            peak_kib=usage.ru_maxrss,
        )
        data = call(("output", 0), "encode", encode, obj) + b"\n"
        check(len(data) <= 8192, ("output", 0), "output_limit")
        return 0, data
    except Failure as exc:
        failure = exc.detail
    except Exception as exc:
        # Keep a fault site for an unexpected tool defect, never an exception string.
        tb = exc.__traceback__
        line = 0
        while tb:
            if tb.tb_frame.f_globals is globals():
                line = tb.tb_lineno
            tb = tb.tb_next
        failure = Failure(("internal", line), "unexpected_exception").detail
    return 2, encode(dict(request=identity, observed=int(time.time()), failure=failure)) + b"\n"


def main():
    import resource

    signal.alarm(12)
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    resource.setrlimit(resource.RLIMIT_AS, (256 * MIB, 256 * MIB))
    resource.setrlimit(resource.RLIMIT_CPU, (10, 10))
    code, data = response(sys.stdin.buffer.read(2049), os.environ.get("HOME"))
    sys.stdout.buffer.write(data)
    return code


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception:
        sys.exit(3)
