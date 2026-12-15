"""Bounded, read-only Windows active-route evidence. Never log the raw rows."""

import ctypes as ct
import ipaddress
import time
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import UTC, datetime

from ._winstate import library
from .private import Record, require

MAX_ROWS = 4096
MAX_CHANGES = 256


@dataclass(frozen=True, repr=False)
class Entry:
    family: int
    interface: int
    index: int
    prefix: str
    hop: str
    metric: int
    protocol: int
    origin: int
    age_s: int
    valid_s: int
    preferred_s: int
    scope: int = 0

    def key(self) -> tuple[object, ...]:
        return self.family, self.prefix, self.interface, self.index, self.hop, self.scope


@dataclass(frozen=True, repr=False)
class Snapshot:
    observed_at: str
    entries: tuple[Entry, ...]


class _Row(ct.Structure):
    # MIB_IPFORWARD_ROW2. SOCKADDR_INET is 28 bytes, IP_ADDRESS_PREFIX is 32.
    _fields_ = [
        ("luid", ct.c_uint64),
        ("index", ct.c_uint32),
        ("prefix", ct.c_uint32 * 8),
        ("hop", ct.c_uint32 * 7),
        ("site", ct.c_ubyte),
        ("valid", ct.c_uint32),
        ("preferred", ct.c_uint32),
        ("metric", ct.c_uint32),
        ("protocol", ct.c_uint32),
        ("flags", ct.c_ubyte * 4),
        ("age", ct.c_uint32),
        ("origin", ct.c_uint32),
    ]


class _Table(ct.Structure):
    _fields_ = [("count", ct.c_uint32), ("first", _Row)]


def parse(row: _Row) -> Entry:
    prefix, hop = bytes(row.prefix), bytes(row.hop)
    family = int.from_bytes(prefix[:2], "little")
    require(family in (2, 23) and hop[:2] == prefix[:2], "INVALID_OS_ROUTE", 5)
    v4 = family == 2
    part = slice(4, 8) if v4 else slice(8, 24)
    require(prefix[28] <= (32 if v4 else 128), "INVALID_OS_ROUTE", 5)
    network = ipaddress.ip_network((prefix[part], prefix[28]), strict=False)
    return Entry(
        network.version,
        row.luid,
        row.index,
        str(network),
        str(ipaddress.ip_address(hop[part])),
        row.metric,
        row.protocol,
        row.origin,
        row.age,
        row.valid,
        row.preferred,
        0 if v4 else int.from_bytes(hop[24:], "little"),
    )


def snapshot() -> Snapshot:
    start = time.monotonic()
    api = library("iphlpapi.dll")
    pointer = ct.c_void_p()
    require(ct.sizeof(_Row) == 104 and _Table.first.offset == 8, "OS_ROUTE_LAYOUT", 5)
    require(
        api.GetIpForwardTable2(0, ct.byref(pointer)) == 0 and pointer.value,
        "OS_ROUTES_UNAVAILABLE",
        5,
    )
    try:
        base = pointer.value or 0
        count = ct.c_uint32.from_address(base).value
        require(0 < count <= MAX_ROWS, "OS_ROUTE_LIMIT", 5)
        rows = (_Row * count).from_address(base + _Table.first.offset)
        result = Snapshot(datetime.now(UTC).isoformat(), tuple(parse(row) for row in rows))
        require(time.monotonic() - start <= 2, "OS_ROUTE_SNAPSHOT_TIMEOUT", 5)
        return result
    finally:
        api.FreeMibTable(pointer)


@dataclass(frozen=True, repr=False)
class Change:
    before: Entry | None
    after: Entry | None

    def labels(self, target: str) -> list[str]:
        a, b = self.before, self.after
        row = b or a
        assert row
        net = ipaddress.ip_network(row.prefix)
        labels = [f"ipv{row.family}", "added" if not a else "removed" if not b else "changed"]
        if not net.prefixlen:
            labels.append("default")
        elif ipaddress.ip_address(target) in net:
            labels.append("target-host" if net.prefixlen == net.max_prefixlen else "target-prefix")
        if net.is_link_local:
            labels.append("link-local")
        if a and b:
            if (a.interface, a.index) != (b.interface, b.index):
                labels.append("interface")
            if (a.hop, a.scope) != (b.hop, b.scope):
                labels.append("next-hop")
            if (a.protocol, a.origin) != (b.protocol, b.origin):
                labels.append("origin-or-protocol")
            if a.metric != b.metric:
                labels.append(
                    "metric-only"
                    if a.key() == b.key() and (a.protocol, a.origin) == (b.protocol, b.origin)
                    else "metric"
                )
        return labels


def compare(before: Snapshot, after: Snapshot) -> list[Change]:
    def index(s: Snapshot) -> dict[tuple[object, ...], Entry]:
        require(len(s.entries) <= MAX_ROWS, "OS_ROUTE_LIMIT", 5)
        rows = {r.key(): r for r in s.entries}
        require(len(rows) == len(s.entries), "AMBIGUOUS_OS_ROUTE", 5)
        return rows

    old, new = index(before), index(after)
    changes = []
    for key in sorted(old.keys() & new.keys()):
        a, b = old.pop(key), new.pop(key)
        # Age and remaining lifetime count down/up without a routing decision change.
        if (a.metric, a.protocol, a.origin) != (b.metric, b.protocol, b.origin):
            changes.append(Change(a, b))
    groups: dict[tuple[int, str], tuple[list[Entry], list[Entry]]] = defaultdict(lambda: ([], []))
    for side, table in enumerate((old, new)):
        for row in table.values():
            groups[(row.family, row.prefix)][side].append(row)
    for key in sorted(groups):
        left, right = groups[key]
        if len(left) == len(right) == 1:
            changes.append(Change(left[0], right[0]))
        else:
            changes.extend(Change(item, None) for item in left)
            changes.extend(Change(None, item) for item in right)
    require(len(changes) <= MAX_CHANGES, "OS_ROUTE_DIFF_LIMIT", 5)
    return changes


def summary(changes: list[Change], target: str) -> Record:
    counts = Counter(label for change in changes for label in change.labels(target))
    return {"count": len(changes), "categories": dict(counts)}
