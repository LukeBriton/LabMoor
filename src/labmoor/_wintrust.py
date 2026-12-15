"""Windows checks for an already elevated, explicitly approved local controller."""

import ctypes as ct
import hashlib
import stat
from contextlib import ExitStack, contextmanager
from pathlib import Path
from typing import Iterator

from . import _winstate as win
from .inventory import local_path
from .private import Problem, digest, local_file, require


def private_acl(path: Path, operator: str) -> str:
    """Accept only the operator and SYSTEM in a simple, inheritable private DACL."""
    api = win.library("advapi32.dll")
    error = "UNTRUSTED_MANAGED_ACL"
    buf = ct.create_string_buffer(65536)
    size = ct.c_uint32()
    require(api.GetFileSecurityW(str(path), 5, buf, len(buf), ct.byref(size)), error, 3)
    owner = ct.c_void_p()
    defaulted = ct.c_int()
    require(api.GetSecurityDescriptorOwner(buf, ct.byref(owner), ct.byref(defaulted)), error, 3)
    # Children created by an elevated administrator can be owned by Administrators.
    require(win.sid_digest(owner.value or 0) == operator or api.IsWellKnownSid(owner, 26), error, 3)
    present = ct.c_int()
    acl = ct.c_void_p()
    require(
        api.GetSecurityDescriptorDacl(buf, ct.byref(present), ct.byref(acl), ct.byref(defaulted))
        and present.value
        and acl.value
        and api.IsValidAcl(acl),
        error,
        3,
    )
    count = ct.c_uint16.from_address((acl.value or 0) + 4).value
    require(count == 2, error, 3)
    trustees = set()
    for index in range(count):
        ace = ct.c_void_p()
        require(api.GetAce(acl, index, ct.byref(ace)) and ace.value, error, 3)
        # ACCESS_ALLOWED_ACE with a SID immediately after the header and mask.
        address = ace.value or 0
        kind, flags = ct.string_at(address, 2)
        require(kind == 0 and not flags & 8, error, 3)
        require(not path.is_dir() or flags & 3 == 3, error, 3)
        sid = address + 8
        trustees.add("system" if api.IsWellKnownSid(ct.c_void_p(sid), 22) else win.sid_digest(sid))
    require(trustees == {"system", operator}, error, 3)
    return hashlib.sha256(buf.raw[: size.value]).hexdigest()


def file_identity(path: Path, *, directory: bool = False) -> list[int]:
    require(
        local_file(path).is_absolute() and ".." not in path.parts, "PRIVATE_LOCATION_REQUIRED", 3
    )
    for item in (*reversed(path.parents), path):
        info = item.lstat()
        require(
            not stat.S_ISLNK(info.st_mode)
            and not getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT,
            "REPARSE_POINT",
            3,
        )
    if directory:
        require(stat.S_ISDIR(info.st_mode), "PRIVATE_LOCATION_REQUIRED", 3)
        return [info.st_dev, info.st_ino]
    require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1, "UNTRUSTED_MANAGED_FILE", 3)
    return [info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns]


def directory_binding(
    root: Path, components: tuple[Path, ...], identity_file: str, known_hosts: str, operator: str
) -> str:
    base = components[0].parent
    require(
        root.parent == base and all(p.parent == base for p in components),
        "PRIVATE_LOCATION_REQUIRED",
        3,
    )
    facts: list[object] = []
    for path in (base, root, *components):
        facts.append(
            [
                str(path),
                file_identity(path, directory=path in (base, root)),
                private_acl(path, operator),
            ]
        )
    # Bound the application directory's load-time DLL search surface.
    allowed = {*components, root, base / "easytier-windows-x86_64-v2.6.4.zip"}
    require(all(p in allowed for p in base.iterdir()), "UNREVIEWED_RUNTIME_ENTRY", 3)
    for ref in (identity_file, known_hosts):
        path = local_path(ref)
        facts.append([str(path), file_identity(path)])
    return digest(facts)


@contextmanager
def hold(paths: tuple[Path, ...]) -> Iterator[None]:
    """Deny competing file writes/deletes while verifying and using fixed inputs."""
    kernel = win.library("kernel32.dll")
    kernel.CreateFileW.restype = ct.c_void_p
    with ExitStack() as stack:
        for path in paths:
            file_identity(path)
            # FILE_READ_ATTRIBUTES, FILE_SHARE_READ, OPEN_EXISTING, OPEN_REPARSE_POINT.
            handle = ct.c_void_p(kernel.CreateFileW(str(path), 128, 1, None, 3, 0x200000, None))
            if handle.value in (None, ct.c_void_p(-1).value):
                raise Problem("MANAGED_FILE_BUSY", 3)
            stack.callback(kernel.CloseHandle, handle)
        yield
