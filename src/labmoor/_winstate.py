"""Read-only Windows snapshots for the separately authorized Gate B session."""

import ctypes as ct
import ipaddress
import os
import struct
from dataclasses import dataclass
from typing import Any

from .private import require

MAX_TABLE = 4 * 1024 * 1024


@dataclass(frozen=True)
class Listener:
    pid: int
    address: str
    port: int
    tcp: bool


def rows(raw: bytes, tcp: bool, v6: bool) -> list[Listener]:
    # MIB_{TCP,UDP}{,6}ROW_OWNER_PID. Port is network order in a DWORD.
    stride = (56 if v6 else 24) if tcp else (28 if v6 else 12)
    offset = 4 if tcp and not v6 else 0
    port = 20 if v6 else offset + 4
    count = int.from_bytes(raw[:4], "little")
    require(4 + stride * count <= len(raw) <= MAX_TABLE, "INVALID_OWNER_TABLE", 5)
    result = []
    for start in range(4, 4 + stride * count, stride):
        row = raw[start : start + stride]
        addr = ipaddress.ip_address(row[offset : offset + (16 if v6 else 4)])
        result.append(
            Listener(
                int.from_bytes(row[-4:], "little"),
                str(addr),
                struct.unpack_from("!H", row, port)[0],
                tcp,
            )
        )
    return result


def library(name: str) -> Any:
    require(os.name == "nt", "UNQUALIFIED_CORE_PLATFORM", 4)
    return getattr(ct, "WinDLL")(name, use_last_error=True, winmode=0x800)


def listeners() -> list[Listener]:
    api = library("iphlpapi.dll")
    result = []
    for tcp in (True, False):
        query = api.GetExtendedTcpTable if tcp else api.GetExtendedUdpTable
        for family in (2, 23):
            size = ct.c_uint32(MAX_TABLE)
            buf = ct.create_string_buffer(MAX_TABLE)
            status = query(buf, ct.byref(size), False, family, 3 if tcp else 1, 0)
            require(status == 0 and size.value <= MAX_TABLE, "OWNER_TABLE_UNAVAILABLE", 4)
            result.extend(rows(buf.raw[: size.value], tcp, family == 23))
    return result


class Process(ct.Structure):
    _fields_ = [
        ("size", ct.c_uint32),
        ("usage", ct.c_uint32),
        ("pid", ct.c_uint32),
        ("heap", ct.c_size_t),
        ("module", ct.c_uint32),
        ("threads", ct.c_uint32),
        ("parent", ct.c_uint32),
        ("priority", ct.c_int32),
        ("flags", ct.c_uint32),
        ("image", ct.c_wchar * 260),
    ]


def instances() -> set[int]:
    kernel = library("kernel32.dll")
    kernel.CreateToolhelp32Snapshot.restype = ct.c_void_p
    handle = ct.c_void_p(kernel.CreateToolhelp32Snapshot(2, 0))
    error = "PROCESS_SNAPSHOT_UNAVAILABLE"
    require(handle.value not in (None, ct.c_void_p(-1).value), error, 4)
    found = set()
    try:
        p = Process()
        p.size = ct.sizeof(p)
        ok = kernel.Process32FirstW(handle, ct.byref(p))
        require(ok, error, 4)
        while ok:
            if p.image.lower() in {
                "easytier.exe",
                "easytier-gui.exe",
                "easytier-core.exe",
                "easytier-service.exe",
            }:
                found.add(p.pid)
            ok = kernel.Process32NextW(handle, ct.byref(p))
        require(getattr(ct, "get_last_error")() == 18, error, 4)
    finally:
        kernel.CloseHandle(handle)
    return found


def ordinary() -> None:
    require(library("shell32.dll").IsUserAnAdmin() == 0, "ORDINARY_USER_REQUIRED", 3)
