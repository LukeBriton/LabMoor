"""Fixed Linux metadata reader shared by discovery and launch. No project imports."""

from __future__ import annotations

import errno
import hashlib
import json
import os
import re
import stat
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

Row = dict[str, Any]
LOCAL = ("ext4", "xfs", "btrfs")
COMPONENT = re.compile(r"[\w.-][\w .+-]{0,127}")
FLAGS = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_DIRECTORY", 0)


class Refused(Exception):
    def __init__(self, code: str, **detail: Any):
        self.code = code
        self.detail = detail
        super().__init__(code)


def need(ok: object, code: str) -> None:
    if not ok:
        raise Refused(code)


def hash_record(item: object) -> str:
    raw = json.dumps(item, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
    return hashlib.sha256(raw).hexdigest()


def split(path: str) -> list[str]:
    need(isinstance(path, str) and path.startswith("/") and 1 < len(path) <= 512, "INVALID_PATH")
    parts = path[1:].split("/")
    need(
        len(parts) <= 24 and all(COMPONENT.fullmatch(p) and p not in (".", "..") for p in parts),
        "INVALID_PATH",
    )
    return parts


def identity(info: os.stat_result) -> list[int]:
    return [info.st_dev, info.st_ino, info.st_uid, info.st_gid, info.st_mode]


def acl(fd: int) -> Row:
    result: Row = {}
    for key in ("access", "default"):
        try:
            value = getattr(os, "getxattr")(fd, "system.posix_acl_" + key)
        except OSError as exc:
            if exc.errno == errno.ENOTSUP and wsl_volume(fd):
                # WSL1 VolFs has no POSIX ACL namespace. Never an eligible deployment.
                result[key] = None
                continue
            if exc.errno != errno.ENODATA:
                raise Refused("ACL_UNKNOWN") from exc
            result[key] = None
        else:
            need(4 <= len(value) <= 8192, "ACL_UNKNOWN")
            result[key] = hashlib.sha256(value).hexdigest()
    return result


def wsl_volume(fd: int) -> bool:
    if not getattr(os, "uname")().release.endswith("-Microsoft"):
        return False
    if os.fstat(fd).st_dev != os.stat("/").st_dev:
        return False
    with open("/proc/self/mountinfo", "rb") as stream:
        return any(b" - wslfs " in line and line.split()[4] == b"/" for line in stream)


def mount(fd: int) -> Row:
    if wsl_volume(fd):
        return dict(id=None, fs="wslfs", source=None, readonly=None, noexec=None)
    with open(f"/proc/self/fdinfo/{fd}", "rb") as handle:
        match = re.search(rb"(?m)^mnt_id:\s*([0-9]+)$", handle.read(4096))
    if not match:
        raise Refused("MOUNT_UNKNOWN")
    with open("/proc/self/mountinfo", "rb") as handle:
        for i, line in enumerate(handle):
            need(i < 8192 and len(line) < 65536, "MOUNT_UNKNOWN")
            if line.startswith(match[1] + b" "):
                fields = line.split()
                sep = fields.index(b"-")
                return dict(
                    id=int(match[1]),
                    fs=fields[sep + 1].decode("ascii"),
                    source=hashlib.sha256(fields[sep + 2]).hexdigest(),
                    readonly=b"ro" in fields[5].split(b","),
                    noexec=b"noexec" in fields[5].split(b","),
                )
    raise Refused("MOUNT_UNKNOWN")


def component(fd: int) -> Row:
    info = os.fstat(fd)
    return dict(
        identity=identity(info),
        acl=acl(fd),
        mount=mount(fd),
        writable=bool(info.st_mode & 0o022),
        sticky=bool(info.st_mode & stat.S_ISVTX),
    )


@contextmanager
def directory(path: str, aliases: dict[str, str] | None = None) -> Iterator[tuple[int, Row]]:
    """Restart at / for an individually pinned directory alias. Never follow arbitrary links."""
    parts = split(path)
    fd = os.open("/", FLAGS)
    chain: list[Row] = []
    used: dict[str, str] = {}
    current = ""
    try:
        chain.append(component(fd))
        while parts:
            name = parts.pop(0)
            current += "/" + name
            before = os.stat(name, dir_fd=fd, follow_symlinks=False)
            if stat.S_ISLNK(before.st_mode):
                target = os.readlink(name, dir_fd=fd)
                after = os.stat(name, dir_fd=fd, follow_symlinks=False)
                need(
                    identity(before) == identity(after) and before.st_ctime_ns == after.st_ctime_ns,
                    "PATH_CHANGED",
                )
                if not aliases or current not in aliases:
                    raise Refused("ALIAS_UNBOUND", alias=current, target=target)
                need(
                    target == aliases[current]
                    and current not in used
                    and len(used) < 3
                    and before.st_uid in (0, uid())
                    and before.st_nlink == 1,
                    "ALIAS_CHANGED",
                )
                used[current] = target
                chain.append(dict(link=identity(before), target=target, changed=before.st_ctime_ns))
                parts = split(target) + parts
                need(len(parts) <= 24, "INVALID_PATH")
                current = ""
                new = os.open("/", FLAGS)
            else:
                need(stat.S_ISDIR(before.st_mode), "NOT_DIRECTORY")
                new = os.open(name, FLAGS, dir_fd=fd)
                if identity(os.fstat(new)) != identity(before):
                    os.close(new)
                    raise Refused("PATH_CHANGED")
            os.close(fd)
            fd = new
            chain.append(component(fd))
        need(os.readlink(f"/proc/self/fd/{fd}") == current, "PATH_CHANGED")
        yield fd, dict(physical=current, chain=chain, aliases=used)
        need(os.readlink(f"/proc/self/fd/{fd}") == current, "PATH_CHANGED")
    finally:
        os.close(fd)


def assessed(desc: Row, cooperative: bool, *, owner: int | None = None) -> list[int]:
    """Record every shared ancestor. Approval for one prefix cannot bless another."""
    account = uid() if owner is None else owner
    shared = []
    for i, item in enumerate(desc["chain"]):
        if "link" in item:
            continue
        owner = item["identity"][2]
        need(owner in (0, account), "UNTRUSTED_OWNER")
        need(not any(item["acl"].values()), "ACL_REVIEW_REQUIRED")
        if item["writable"]:
            shared.append(i)
            need(cooperative, "SHARED_WRITABLE")
    return shared


def fingerprint_file(parent: int, name: str, budget: int) -> Row:
    before = os.stat(name, dir_fd=parent, follow_symlinks=False)
    need(stat.S_ISREG(before.st_mode) and 0 < before.st_size <= budget, "INVALID_FILE")
    flags = os.O_RDONLY | getattr(os, "O_NONBLOCK") | getattr(os, "O_NOFOLLOW", 0)
    fd = os.open(name, flags, dir_fd=parent)
    try:
        meta = os.fstat(fd)
        need(identity(meta) == identity(before) and meta.st_uid in (0, uid()), "FILE_CHANGED")
        need(not meta.st_mode & 0o002 and not acl(fd)["access"], "UNSAFE_FILE")
        sha = hashlib.sha256()
        count = 0
        while True:
            raw = os.read(fd, 1024 * 1024)
            if not raw:
                break
            count += len(raw)
            need(count <= budget, "INVALID_FILE")
            sha.update(raw)
        after = os.fstat(fd)
        need(meta.st_ctime_ns == after.st_ctime_ns and meta.st_size == count, "FILE_CHANGED")
        return dict(
            identity=identity(meta),
            bytes=count,
            sha256=sha.hexdigest(),
            links=meta.st_nlink,
            changed=meta.st_ctime_ns,
        )
    finally:
        os.close(fd)


def interpreter(fd: int, name: str = "python") -> Row:
    links: list[Row] = []
    for _ in range(5):
        need(re.fullmatch(r"python(?:3(?:\.[0-9]{1,2})?)?", name), "INVALID_INTERPRETER")
        info = os.stat(name, dir_fd=fd, follow_symlinks=False)
        if not stat.S_ISLNK(info.st_mode):
            need(info.st_mode & 0o111, "NOT_EXECUTABLE")
            return dict(name=name, links=links, file=fingerprint_file(fd, name, 128 * 1024**2))
        need(info.st_uid in (0, uid()) and info.st_nlink == 1, "UNTRUSTED_OWNER")
        target = os.readlink(name, dir_fd=fd)
        links.append(
            dict(name=name, target=target, identity=identity(info), changed=info.st_ctime_ns)
        )
        name = target
    raise Refused("LINK_LIMIT")


def entries(fd: int, limit: int) -> list[str]:
    names: list[str] = []
    with os.scandir(fd) as listing:
        for item in listing:
            need(len(names) < limit and len(item.name) <= 255, "METADATA_LIMIT")
            names.append(item.name)
    return sorted(names)


def environment(
    prefix: str, aliases: dict[str, str], cooperative: bool, exe: str = "python"
) -> Row:
    """Conda/Python metadata fingerprint, without importing packages or running hooks."""
    with directory(prefix, aliases) as (fd, desc):
        shared = assessed(desc, cooperative)
        physical = desc["physical"]
        with directory(physical + "/bin") as (folder, binaries):
            assessed(binaries, cooperative)
            need(not binaries["chain"][-1]["mount"]["noexec"], "NO_EXEC")
            python = interpreter(folder, exe)
        conda = None
        if "conda-meta" in entries(fd, 4096):
            with directory(physical + "/conda-meta") as (meta, metadata):
                assessed(metadata, cooperative)
                names = entries(meta, 4096)
                history = fingerprint_file(meta, "history", 16 * 1024**2)
                conda = dict(
                    history=history,
                    packages=hash_record(names),
                    count=len(names),
                    core=[
                        n
                        for n in names
                        if re.fullmatch(
                            r"(?:pytorch|python|torch|cuda-cudart)-[0-9][\w.+-]{1,130}\.json", n
                        )
                    ][:12],
                )
        with directory(physical + "/lib") as (lib, libs):
            assessed(libs, cooperative)
            versions = [n for n in entries(lib, 8192) if re.fullmatch(r"python3\.[0-9]{1,2}", n)]
        binary = python["name"]
        if re.fullmatch(r"python3\.[0-9]{1,2}", binary):
            need(binary in versions, "PYTHON_ABI_MISMATCH")
            selected = binary
        elif len(versions) == 1:
            selected = versions[0]
        else:
            raise Refused("AMBIGUOUS_PYTHON", candidates=versions[:8])
        site = physical + "/lib/" + selected + "/site-packages"
        with directory(site) as (packages, site_desc):
            assessed(site_desc, cooperative)
            names = entries(packages, 8192)
            versions_found = [
                n
                for n in names
                if re.fullmatch(
                    r"(?:torch|numpy|transformers|nvidia_cuda_runtime_cu[0-9]+)-[0-9][\w.+-]{1,96}\.dist-info",
                    n,
                )
            ]
            hooks = [n for n in names if n.endswith(".pth")]
            torch = None
            if "torch" in names:
                with directory(site + "/torch") as (framework, torch_dir):
                    assessed(torch_dir, cooperative)
                    torch = fingerprint_file(framework, "__init__.py", 2 * 1024**2)
        evidence = dict(
            prefix=desc,
            shared=shared,
            cooperative=cooperative,
            conda=conda,
            executable=physical + "/bin/" + python["name"],
            python=python,
            binary=hash_record(binaries),
            lib=hash_record(libs),
            version=selected,
            library_versions=versions,
            site=site,
            packages=hash_record([site_desc, names]),
            core=versions_found,
            ignored_hooks=len(hooks),
            torch=torch,
        )
        return dict(evidence=evidence, fingerprint=hash_record(evidence))


def storage(path: str, aliases: dict[str, str]) -> Row:
    with directory(path, aliases) as (fd, desc):
        info = os.fstat(fd)
        fs = getattr(os, "fstatvfs")(fd)
        return dict(
            path=desc,
            owner=info.st_uid == uid(),
            writable=os.access(".", os.W_OK | os.X_OK, dir_fd=fd),
            free_bytes=fs.f_frsize * fs.f_bavail,
            local=desc["chain"][-1]["mount"]["fs"] in LOCAL,
        )


def system_identity(expected_user: str) -> Row:
    import pwd
    import sys

    account = uid()
    need(
        sys.platform == "linux"
        and account != 0
        and account == os.geteuid()
        and pwd.getpwuid(account).pw_name == expected_user,
        "ACCOUNT_MISMATCH",
    )
    with open("/proc/sys/kernel/random/boot_id", encoding="ascii") as stream:
        boot = stream.read(64).strip()
    return dict(
        uid=account,
        boot=boot,
        system=list(sys.version_info[:3]),
        arch=getattr(os, "uname")().machine,
        machine=hash_record([boot, getattr(os, "uname")().nodename]),
        python=identity(os.stat(sys.executable)),
        pidfd=hasattr(os, "pidfd_open"),
    )


def uid() -> int:
    return int(getattr(os, "getuid")())


def catalog(root: str, aliases: dict[str, str]) -> Row:
    """One bounded level of directory metadata, no nested listings or file reads."""
    with directory(root, aliases) as (fd, desc):
        directories: list[str] = []
        files: list[str] = []
        counts = dict(links=0, sources=0, audio=0, archives=0, other=0)
        truncated = False
        with os.scandir(fd) as listing:
            for i, entry in enumerate(listing):
                if i >= 128 or len(directories) + len(files) >= 40:
                    truncated = True
                    break
                name = entry.name
                if entry.is_symlink():
                    counts["links"] += 1
                    continue
                if entry.is_file(follow_symlinks=False):
                    if name.lower().endswith((".wav", ".flac", ".mp3", ".ogg")):
                        counts["audio"] += 1
                    elif name.lower().endswith((".zip", ".tar", ".tar.gz", ".tgz", ".7z")):
                        counts["archives"] += 1
                    elif name.lower().endswith((".py", ".toml", ".yaml", ".json", ".txt", ".md")):
                        counts["sources"] += 1
                    else:
                        counts["other"] += 1
                if (
                    name.startswith(".")
                    or not COMPONENT.fullmatch(name)
                    or len(name) > 64
                    or re.search(r"(?i)(credential|secret|key|token|ssh|auth|passwd)", name)
                ):
                    continue
                if entry.is_dir(follow_symlinks=False):
                    directories.append(name)
                elif entry.is_file(follow_symlinks=False) and name.endswith(
                    (".py", ".toml", ".yaml", ".yml", ".json", ".md", ".txt")
                ):
                    files.append(name)
        return dict(
            physical=desc["physical"],
            directories=sorted(directories),
            files=sorted(files),
            counts=counts,
            truncated=truncated,
        )


def survey(request: Row) -> Row:
    import time
    from collections.abc import Callable

    def probe(call: Callable[..., Row], *args: Any) -> Row:
        try:
            return dict(ok=True, result=call(*args))
        except Refused as exc:
            return dict(ok=False, error=exc.code, detail=exc.detail)
        except OSError as exc:
            return dict(
                ok=False, error=errno.errorcode.get(exc.errno or 0, "UNAVAILABLE"), detail={}
            )

    node = system_identity(request["account"])
    target = request["target"]
    aliases = target["aliases"]
    root = target["root"]
    datasets = {key: probe(storage, value, aliases) for key, value in target["resources"].items()}
    envs = {
        key: probe(environment, value["prefix"], aliases, value["cooperative"], value["python"])
        for key, value in target["environments"].items()
    }
    for key, item in envs.items():
        if not item["ok"] and item["error"] in (
            "UNTRUSTED_OWNER",
            "ACL_REVIEW_REQUIRED",
            "UNSAFE_FILE",
            "SHARED_WRITABLE",
        ):
            item["detail"]["prefix"] = probe(
                storage, target["environments"][key]["prefix"], aliases
            )
    items = {key: probe(catalog, value, aliases) for key, value in target["catalog"].items()}
    return dict(
        node=node,
        storage=probe(storage, root, aliases),
        resources=datasets,
        environments=envs,
        catalog=items,
        at=int(time.time()),
    )


def survey_main() -> None:
    import signal
    import sys

    getattr(signal, "alarm")(25)
    request = json.loads(sys.stdin.buffer.read(16385))
    try:
        response = dict(request=hash_record(request), data=survey(request), error=None)
    except Refused as exc:
        response = dict(request=hash_record(request), data={}, error=exc.code)
    raw = json.dumps(response, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
    if len(raw) < 65536:
        sys.stdout.buffer.write(raw + b"\n")
    else:
        sys.exit(3)
