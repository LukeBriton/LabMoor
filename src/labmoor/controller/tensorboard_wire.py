"""Read the bounded scalar subset of TensorBoard events without loading any plugins."""

from __future__ import annotations

import math
import struct
from collections.abc import Container, Iterator, Mapping
from dataclasses import dataclass

from ..private import Problem, require
from ..research import scalars
from ..snapshot.policy import hash_bytes

MAX_SOURCE = 4 * 1024**2
MAX_RECORDS = 16384
MAX_FRAME = 1024**2
MAX_VALUES = 32768
MAX_TAGS = 128
MAX_TAG = 256

_FORMAT = "TENSORBOARD_FORMAT"
_LIMIT = "TENSORBOARD_LIMIT"
_UNSUPPORTED = "TENSORBOARD_UNSUPPORTED"


@dataclass(frozen=True, slots=True)
class Scalar:
    index: int
    tag: bytes
    value: float
    encoding: str


@dataclass(frozen=True, slots=True)
class Frame:
    number: int
    offset: int
    length: int
    sha256: str
    step: int
    values: tuple[Scalar, ...]
    ignored: int
    summary: bool


# Allowed wire types by protobuf field number. Only the supported envelopes are traversed.
_EVENT = {1: (1,), 2: (0,), **dict.fromkeys(range(3, 11), (2,))}
_VALUE = {**dict.fromkeys(range(1, 10), (2,)), 2: (5,)}
_TENSOR = {
    1: (0,),
    2: (2,),
    3: (0,),
    4: (2,),
    5: (2, 5),
    6: (2, 1),
    7: (0, 2),
    8: (2,),
    9: (2, 5),
    10: (0, 2),
    11: (0, 2),
    12: (1, 2),
    13: (0, 2),
    14: (2,),
    15: (2,),
    16: (0, 2),
    17: (0, 2),
    18: (2,),
}


def _varint(data: bytes, pos: int = 0) -> tuple[int, int]:
    """Return a canonical uint64 and the first unconsumed position."""
    value = 0
    for shift in range(0, 64, 7):
        require(pos < len(data), _FORMAT)
        part = data[pos]
        pos += 1
        require(shift < 63 or part <= 1, _FORMAT)
        value |= (part & 0x7F) << shift
        if part < 128:
            require(not shift or part, _FORMAT)
            return value, pos
    raise Problem(_FORMAT)


def _fields(
    data: bytes,
    layout: Mapping[int, tuple[int, ...]],
    repeated: Container[int] = (),
) -> Iterator[tuple[int, bytes]]:
    """Consume complete fields in order and reject duplicate singular fields."""
    pos = 0
    seen: set[int] = set()
    while pos < len(data):
        key, pos = _varint(data, pos)
        field, kind = divmod(key, 8)
        require(0 < field < 2**29 and kind in (0, 1, 2, 5), _FORMAT)
        require(field in layout, _UNSUPPORTED)
        require(kind in layout[field] and (field not in seen or field in repeated), _FORMAT)
        seen.add(field)
        if kind == 0:
            _, end = _varint(data, pos)
        elif kind == 2:
            size, pos = _varint(data, pos)
            end = pos + size
        else:
            end = pos + (8 if kind == 1 else 4)
        require(end <= len(data), _FORMAT)
        yield field, data[pos:end]
        pos = end


def _float(raw: bytes) -> float:
    require(len(raw) in (4, 8), _FORMAT)
    value: float = struct.unpack("<f" if len(raw) == 4 else "<d", raw)[0]
    require(math.isfinite(value), _FORMAT)
    return value


def _scalar_shape(data: bytes) -> bool:
    scalar = True
    for field, raw in _fields(data, {2: (2,), 3: (0,)}, (2,)):
        if field == 2:
            # Even a single size-one dimension is a vector, not a scalar.
            dict(_fields(raw, {1: (0,), 2: (2,)}))
            scalar = False
        else:
            require(raw in (b"\x00", b"\x01"), _FORMAT)
            scalar = scalar and raw == b"\x00"
    return scalar


def _tensor(data: bytes, *, allowed: bool) -> tuple[float, str] | None:
    dtype = 0
    version = 0
    scalar = True
    stores = 0
    storage = 0
    token = b""
    for field, raw in _fields(data, _TENSOR, range(5, 18)):
        if field == 1:
            dtype, _ = _varint(raw)
        elif field == 2:
            scalar = _scalar_shape(raw)
        elif field == 3:
            version, _ = _varint(raw)
        else:
            if field in (5, 6, 9, 12):
                require(len(raw) % (4 if field in (5, 9) else 8) == 0, _FORMAT)
            elif field in (7, 10, 11, 13, 16, 17):
                pos = 0
                while pos < len(raw):
                    _, pos = _varint(raw, pos)
            stores += 1
            storage, token = field, raw
    if not allowed or version != 0 or not scalar or dtype not in (1, 2):
        return None
    # DT_FLOAT/DT_DOUBLE each carry exactly one raw little-endian or typed value.
    width = 4 if dtype == 1 else 8
    require(stores == 1 and storage in (4, 4 + dtype), _UNSUPPORTED)
    require(len(token) == width, _UNSUPPORTED)
    return _float(token), "tensor32" if dtype == 1 else "tensor64"


def _value(data: bytes, index: int) -> Scalar | None:
    fields = dict(_fields(data, _VALUE))
    tag = fields.get(1, b"")
    require(tag, _FORMAT)
    require(len(tag) <= MAX_TAG, _LIMIT)
    try:
        tag.decode("utf-8")
    except UnicodeDecodeError:
        # Avoid retaining the original tag in an exception chain.
        tag = b""
    require(tag, _FORMAT)
    require(len(fields.keys() & {2, 3, 4, 5, 6, 8}) <= 1, _FORMAT)
    allowed = True
    if 9 in fields:
        metadata = dict(_fields(fields[9], {1: (2,), 2: (2,), 3: (2,), 4: (0,)}))
        plugin = dict(_fields(metadata.get(1, b""), {1: (2,), 2: (2,)}))
        # Only DATA_CLASS_UNKNOWN and DATA_CLASS_SCALAR can represent scalars.
        allowed = metadata.get(4, b"\x00") in (b"\x00", b"\x01") and plugin.get(1, b"") in (
            b"",
            b"scalars",
        )
    if allowed and 2 in fields:
        return Scalar(index, tag, _float(fields[2]), "simple32")
    if 8 in fields:
        pair = _tensor(fields[8], allowed=allowed)
        if pair is not None:
            return Scalar(index, tag, *pair)
    return None


def _event(payload: bytes, first: bool) -> tuple[int, bytes | None]:
    event = dict(_fields(payload, _EVENT))
    if 1 in event:
        _float(event[1])
    step = _varint(event[2])[0] if 2 in event else 0
    require(step <= 2**53 - 1, _FORMAT)
    kinds = event.keys() & {3, 4, 5, 6, 7, 8, 9}
    require(len(kinds) <= 1, _FORMAT)
    require(kinds or 10 in event, _UNSUPPORTED)
    if first:
        require(event.get(3) == b"brain.Event:2", _UNSUPPORTED)
    else:
        require(3 not in event and 7 not in event, _UNSUPPORTED)
    if 10 in event:
        dict(_fields(event[10], {1: (2,)}))
    return step, event.get(5)


def read(data: bytes) -> Iterator[Frame]:
    """Yield checked frames in physical order. Consumers must exhaust the entire stream."""
    require(type(data) is bytes and data, _FORMAT)
    require(len(data) <= MAX_SOURCE, _LIMIT)
    tags: set[bytes] = set()
    offset = number = total = 0
    while offset < len(data):
        number += 1
        require(number <= MAX_RECORDS, _LIMIT)
        require(len(data) - offset >= 16, _FORMAT)
        size = struct.unpack_from("<Q", data, offset)[0]
        require(size <= MAX_FRAME, _LIMIT)
        end = offset + 16 + size
        require(end <= len(data), _FORMAT)
        raw = data[offset:end]
        payload = raw[12:-4]
        require(raw == scalars.frame(payload), "TENSORBOARD_CRC")
        step, summary = _event(payload, number == 1)
        values = []
        ignored = 0
        if summary is not None:
            for index, (_, value) in enumerate(_fields(summary, {1: (2,)}, (1,)), 1):
                total += 1
                require(total <= MAX_VALUES, _LIMIT)
                scalar = _value(value, index)
                if scalar is None:
                    ignored += 1
                else:
                    tags.add(scalar.tag)
                    require(len(tags) <= MAX_TAGS, _LIMIT)
                    values.append(scalar)
        yield Frame(
            number,
            offset,
            len(raw),
            hash_bytes(raw),
            step,
            tuple(values),
            ignored,
            summary is not None,
        )
        offset = end
