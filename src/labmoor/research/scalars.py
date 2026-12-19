"""Write the scalar subset of TensorBoard Event and Summary using bounded TFRecord frames."""

from __future__ import annotations

import struct
from collections.abc import Iterable

from ..private import Record, require
from . import measurement, telemetry

AXES = ("step", "epoch", "iteration")
FIELDS = telemetry.NUMERIC - measurement.INDICES
MASK = 0xFFFFFFFF


def _entry(n: int) -> int:
    for _ in range(8):
        n = (n >> 1) ^ (0x82F63B78 if n & 1 else 0)
    return n


_TABLE = tuple(_entry(i) for i in range(256))


def crc32c(data: bytes) -> int:
    value = MASK
    for byte in data:
        value = _TABLE[(value ^ byte) & 255] ^ (value >> 8)
    return value ^ MASK


def _checksum(data: bytes) -> bytes:
    crc = crc32c(data)
    masked = (((crc >> 15) | (crc << 17)) + 0xA282EAD8) & MASK
    return struct.pack("<I", masked)


def frame(payload: bytes) -> bytes:
    length = struct.pack("<Q", len(payload))
    return length + _checksum(length) + payload + _checksum(payload)


def _varint(value: int) -> bytes:
    require(0 <= value < 2**63, "INVALID_EVENT", 3)
    data = bytearray()
    while value >= 128:
        data.append(128 | (value & 127))
        value >>= 7
    data.append(value)
    return bytes(data)


def _message(field: int, data: bytes) -> bytes:
    return _varint((field << 3) | 2) + _varint(len(data)) + data


def _value(tag: str, value: float) -> bytes:
    scalar = struct.pack("<f", value)
    require(value == 0 or struct.unpack("<f", scalar)[0] != 0, "SCALAR_UNDERFLOW", 3)
    return _message(1, _message(1, tag.encode("ascii")) + b"\x15" + scalar)


def axis(rows: list[Record]) -> str | None:
    """Never invent or renumber a training step from the row position."""
    for key in AXES:
        previous = -1
        for row in rows:
            step = row.get(key)
            if (
                step is None
                or not measurement.finite(step)
                or int(step) != step
                or step <= previous
            ):
                break
            previous = int(step)
        else:
            if previous >= 0:
                return key
    return None


def _prefix(row: Record, axis: str) -> str:
    scope = [axis]
    for name in ("stage", "split", "part"):
        value = row.get(name)
        if type(value) is str and value in telemetry.CATEGORIES[name]:
            scope.append(name + "_" + value)
    return "/".join(scope) + "/"


def points(row: Record, key: str) -> Iterable[tuple[str, float]]:
    prefix = _prefix(row, key)
    for field in sorted(FIELDS.intersection(row)):
        value = row[field]
        if measurement.finite(value):
            yield prefix + field, float(value)


def file(rows: list[Record], finished: float) -> tuple[Record, bytes]:
    require(len(rows) <= measurement.HISTORY, "REPORT_LIMIT", 3)
    key = axis(rows)
    meta: Record = dict(axis=key, rows=len(rows), events=0, scalars=0, tags=[], skipped=None)
    if not key:
        meta["skipped"] = "AXIS_UNAVAILABLE" if rows else "NO_HISTORY"
        return meta, b""
    clock = b"\x09" + struct.pack("<d", finished)
    output = bytearray(frame(clock + _message(3, b"brain.Event:2")))
    names: set[str] = set()
    for row in rows:
        values = list(points(row, key))
        if values:
            summary = b"".join(_value(name, value) for name, value in values)
            output.extend(frame(clock + b"\x10" + _varint(int(row[key])) + _message(5, summary)))
            names.update(name for name, _ in values)
            meta["scalars"] += len(values)
            meta["events"] += 1
    if not names:
        meta["skipped"] = "NO_SCALARS"
        return meta, b""
    meta["tags"] = sorted(names)
    return meta, bytes(output)
