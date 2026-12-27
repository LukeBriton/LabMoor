"""Synthetic TFRecord streams and byte-level checks of the local scalar reader."""

import hashlib
import math
import struct
from typing import Any

import pytest

from labmoor.controller import tensorboard_wire as wire
from labmoor.private import Problem
from labmoor.research import scalars
from labmoor.research.scalars import frame

_VERSION = b"\x1a\x0dbrain.Event:2"
_HEADER = frame(_VERSION)
_SIMPLE = b"\x15\x00\x00\x80\x3f"
_TAG = b"\x0a\x01m"
_FLOAT = b"\x08\x01"
_DOUBLE = b"\x08\x02"
_LIMIT = "TENSORBOARD_LIMIT"
_UNSUPPORTED = "TENSORBOARD_UNSUPPORTED"


def _varint(n: int) -> bytes:
    assert n >= 0
    return bytes([n]) if n < 128 else bytes([128 | (n & 127)]) + _varint(n >> 7)


def _integer(field: int, n: int) -> bytes:
    return _varint(8 * field) + _varint(n)


def _blob(field: int, data: bytes) -> bytes:
    return _varint(8 * field + 2) + _varint(len(data)) + data


def _value(fields: bytes = _SIMPLE, tag: bytes = b"m") -> bytes:
    return _blob(1, _blob(1, tag) + fields)


def _summary(values: bytes, step: int = 0) -> bytes:
    return frame(_integer(2, step) + _blob(5, values))


def _rejected(data: Any, code: str = "TENSORBOARD_FORMAT") -> None:
    with pytest.raises(Problem) as error:
        list(wire.read(data))
    assert error.value.code == str(error.value) == code
    assert error.value.__context__ is error.value.__cause__ is None


def test_pytorch_summary_and_tensorboard_recordwriter_fixture() -> None:
    # PyTorch 2.9.1 scalar(...), Event and TensorBoard 2.20.0 RecordWriter with no wall clock.
    data = bytes.fromhex(
        "1a00000000000000129bd82d1a0d627261696e2e4576656e743a3252090a0766697874757265073d0f29"
        "1500000000000000d6ab6b2b2a130a110a0a747261696e2f6c6f7373150000c03e1959f3f3"
        "2700000000000000bbe1b14610ff012a220a200a0776616c2f616363420808012a040000203f"
        "4a0b0a090a077363616c6172736205c9bc"
        "2e00000000000000c5cb57fa10fe032a290a270a0a76616c2fe7b2bee5baa6420c08023208"
        "cdccccccccccec3f4a0b0a090a077363616c617273699de0dc"
    )
    frames = list(wire.read(data))
    assert [(f.number, f.step, f.offset, f.length) for f in frames] == [
        (1, 0, 0, 42),
        (2, 0, 42, 37),
        (3, 255, 79, 55),
        (4, 510, 134, 62),
    ]
    assert [f.values for f in frames] == [
        (),
        (wire.Scalar(1, b"train/loss", 0.375, "simple32"),),
        (wire.Scalar(1, b"val/acc", 0.625, "tensor32"),),
        (wire.Scalar(1, "val/精度".encode(), 0.9, "tensor64"),),
    ]
    for f in frames:
        assert hashlib.sha256(data[f.offset : f.offset + f.length]).hexdigest() == f.sha256
        assert f.summary == (f.number > 1) and f.ignored == 0
    assert frames[-1].offset + frames[-1].length == len(data)
    assert list(wire.read(data)) == frames


def test_existing_labmoor_export_preserves_order_steps_and_precision() -> None:
    meta, data = scalars.file(
        [dict(step=0, loss=0.1), dict(step=128, split="train", loss=0.25)], 123.0
    )
    header, first, second = wire.read(data)
    assert not header.summary and header.values == ()
    assert meta["events"] == 2 and (first.step, second.step) == (0, 128)
    assert first.values == (wire.Scalar(1, b"step/loss", 0.10000000149011612, "simple32"),)
    assert second.values == (wire.Scalar(1, b"step/split_train/loss", 0.25, "simple32"),)


@pytest.mark.parametrize("dtype", [1, 2])
@pytest.mark.parametrize("store", ["content", "packed", "fixed"])
def test_rank_zero_trace_with_each_dtype_and_store(dtype: int, store: str) -> None:
    raw = bytes([1]) + bytes(3 if dtype == 1 else 7)
    if store == "fixed":
        field = (b"\x2d" if dtype == 1 else b"\x31") + raw
    else:
        field = _blob(4 if store == "content" else 4 + dtype, raw)
    tensor = field + _blob(2, b"") + _integer(1, dtype)
    metadata = (
        _blob(1, _blob(1, b"scalars") + _blob(2, b"\xff")) + _blob(2, b"name") + _integer(4, 1)
    )
    value = _value(_blob(9, metadata) + _blob(8, tensor))
    _, event = wire.read(_HEADER + _summary(value))
    number = 2.0 ** (-149 if dtype == 1 else -1074)
    assert event.values == (wire.Scalar(1, b"m", number, "tensor32" if dtype == 1 else "tensor64"),)


def test_only_scalar_values_receive_original_indices_among_media_and_plugins() -> None:
    other_plugin = _blob(9, _blob(1, _blob(1, b"text"))) + _SIMPLE
    vector = _FLOAT + _blob(2, _blob(2, _integer(1, 1))) + _blob(5, bytes(4))
    unknown = _DOUBLE + _blob(2, _integer(3, 1)) + _blob(6, bytes(8))
    string = _integer(1, 7) + _blob(8, b"private")
    integer = _integer(1, 3) + _blob(7, _varint(300))
    media = b"".join(_value(_blob(n, b"\xffprivate")) for n in (3, 4, 5, 6))
    skipped = b"".join(_value(_blob(8, t)) for t in (vector, unknown, string, integer))
    duplicate = _value(_SIMPLE + _blob(7, b"node"))
    values = media + duplicate + _value(other_plugin) + skipped + duplicate
    non_summary = b"".join(frame(_blob(n, b"private")) for n in (4, 6, 8, 9))
    frames = list(wire.read(_HEADER + non_summary + _summary(b"") + _summary(values)))
    assert len(frames) == 7
    assert all(not f.summary and not f.values and f.ignored == 0 for f in frames[:5])
    assert frames[5].summary and frames[5].values == () and frames[5].ignored == 0
    assert frames[-1].ignored == 9 and frames[-1].values == (
        wire.Scalar(5, b"m", 1.0, "simple32"),
        wire.Scalar(11, b"m", 1.0, "simple32"),
    )
    assert "private" not in repr(frames)


@pytest.mark.parametrize("data_class", [0, 1, 2, 3, 999])
@pytest.mark.parametrize("plugin", [b"", b"scalars", b"other"])
def test_data_class_and_plugin_must_both_allow_scalars(data_class: int, plugin: bytes) -> None:
    declaration = _blob(1, _blob(1, plugin)) if plugin else b""
    metadata = _blob(9, declaration + _integer(4, data_class))
    tensor = _FLOAT + _blob(5, bytes(4)) + _integer(3, 0)
    values = _value(_SIMPLE + metadata) + _value(metadata + _blob(8, tensor))
    _, event = wire.read(_HEADER + _summary(values))
    if data_class <= 1 and plugin != b"other":
        assert event.ignored == 0 and event.values == (
            wire.Scalar(1, b"m", 1.0, "simple32"),
            wire.Scalar(2, b"m", 0.0, "tensor32"),
        )
    else:
        assert event.ignored == 2 and event.values == ()
    _rejected(_HEADER + _summary(_value(metadata + _blob(8, tensor + _FLOAT))))


def test_tensor_version_and_class_are_singular_and_unknown_versions_are_skipped() -> None:
    data = _DOUBLE + _integer(3, 1) + _blob(2, b"") + _blob(4, bytes(8))
    _, event = wire.read(_HEADER + _summary(_value(_blob(8, data))))
    assert event.ignored == 1 and not event.values
    _rejected(_HEADER + _summary(_value(_blob(8, data + _integer(3, 0)))))
    _rejected(_HEADER + _summary(_value(_SIMPLE + _blob(9, _integer(4, 1) * 2))))


def test_signed_zero_and_exact_utf8_tags() -> None:
    values = _value(b"\x15" + struct.pack("<f", -0.0), "é".encode()) + _value(
        _SIMPLE, "e\u0301".encode()
    )
    _, event = wire.read(_HEADER + _summary(values))
    first, second = event.values
    assert math.copysign(1, first.value) == -1
    assert first.tag == "é".encode() and second.tag == "e\u0301".encode()


def test_frames_must_validate_both_checksums_and_the_complete_tail() -> None:
    record = _summary(_value())
    for part in range(1, len(record)):
        _rejected(_HEADER + record[:part])
    _rejected(_HEADER + record + b"\x00")
    for index in (8, 11, 12, -5, -4, -1):
        damaged = bytearray(record)
        damaged[index] ^= 1
        _rejected(_HEADER + damaged, "TENSORBOARD_CRC")
    _rejected(_HEADER[:-1] + b"\x00", "TENSORBOARD_CRC")
    _rejected(_HEADER + struct.pack("<Q", 2**64 - 1) + bytes(8), _LIMIT)


@pytest.mark.parametrize("data", [None, False, 1, "private", bytearray(_HEADER), b"", b"\x1f\x8b"])
def test_requires_nonempty_uncompressed_immutable_bytes(data: Any) -> None:
    _rejected(data)


def test_version_session_and_event_kind() -> None:
    for payload in (b"", _blob(3, b"brain.Event:1"), _blob(5, b""), _blob(7, b"")):
        _rejected(frame(payload), _UNSUPPORTED)
    for payload in (_VERSION, _blob(3, b"private"), _blob(7, _integer(1, 1)), _blob(11, b""), b""):
        _rejected(_HEADER + _summary(_value()) + frame(payload), _UNSUPPORTED)
    _rejected(frame(_VERSION + _VERSION))
    _rejected(_HEADER + frame(_blob(5, b"") + _blob(4, b"")))
    _rejected(_HEADER + frame(_blob(10, _TAG + _TAG)))
    _rejected(frame(_VERSION + _blob(5, b"")))


def test_maximum_exact_step_is_inclusive() -> None:
    _, event = wire.read(_HEADER + _summary(_value(), 2**53 - 1))
    assert event.step == 2**53 - 1


@pytest.mark.parametrize("step", [2**53, 2**63 - 1, 2**63, 2**64 - 1])
def test_step_bound_includes_ignored_events(step: int) -> None:
    _rejected(_HEADER + _summary(_value(), step))
    _rejected(_HEADER + frame(_integer(2, step) + _blob(4, b"graph")))


@pytest.mark.parametrize("value", [math.nan, math.inf, -math.inf])
def test_nonfinite_wire_numbers_are_rejected_prior_to_selection(value: float) -> None:
    f32, f64 = struct.pack("<f", value), struct.pack("<d", value)
    _rejected(frame(b"\x09" + f64 + _VERSION))
    for field in (
        b"\x15" + f32,
        _blob(8, _FLOAT + _blob(5, f32)),
        _blob(8, _DOUBLE + _blob(4, f64)),
    ):
        _rejected(_HEADER + _summary(_value(field, b"private")))


def test_malformed_protobuf_boundaries_and_ambiguous_encodings() -> None:
    for raw in (
        b"\x00",
        _integer(2**29, 0),
        b"\x89\x00" + bytes(8),
        b"\xff" * 10,
        b"\x80",
        b"\x10\x80\x00",
        b"\x10" + b"\xff" * 9 + b"\x02",
        b"\x10\x01" * 2,
        b"\x09" + bytes(7),
        b"\x09" + bytes(8) + b"\x09" + bytes(8),
        b"\x2a\x02\x0a",
        b"\x2a" + _varint(2**64 - 1),
        b"\x2a\x00" * 2,
        b"\x28\x01",
    ):
        _rejected(_HEADER + frame(raw))
    for kind in (3, 4, 6, 7):
        _rejected(_HEADER + frame(bytes([8 + kind])))
    _rejected(_HEADER + _summary(b"\x0a\xff"))
    _rejected(_HEADER + _summary(b"\x0a\x04" + _TAG))
    _rejected(_HEADER + _summary(_blob(1, _SIMPLE)))
    _rejected(_HEADER + _summary(_value(_blob(12, b""))), _UNSUPPORTED)
    _rejected(_HEADER + _summary(_blob(2, b"")), _UNSUPPORTED)


@pytest.mark.parametrize("tag", [b"", b"private\xff", b"\xc0\x80", b"\xed\xa0\x80"])
def test_all_tags_must_be_valid_and_nonempty_even_for_ignored_media(tag: bytes) -> None:
    for field in (_SIMPLE, _blob(4, b"image")):
        _rejected(_HEADER + _summary(_value(field, tag)))


def test_singular_fields_and_oneof_constraints_are_checked_inside_values() -> None:
    for fields in (
        _TAG + _SIMPLE,
        _SIMPLE * 2,
        _SIMPLE[:-1],
        _SIMPLE + _blob(4, b""),
        _SIMPLE + _blob(8, b""),
        _blob(9, b"") * 2,
        _blob(9, _TAG * 2),
        _blob(9, _blob(1, _TAG * 2)),
        _blob(9, b"\x0a\x7f"),
        _blob(9, _blob(1, _blob(2, b"content") * 2)),
        _blob(8, b"\x10\x01"),
    ):
        _rejected(_HEADER + _summary(_value(fields)))


def test_invalid_tensor_fields_and_packed_lengths() -> None:
    for tensor in (
        _FLOAT * 2,
        _FLOAT + _blob(4, bytes(4)) * 2,
        _blob(2, b"") * 2,
        _blob(2, b"\x18\x02"),
        _blob(2, b"\x18\x00" * 2),
        _blob(2, _blob(2, b"\x08\x01" * 2)),
        _FLOAT + _blob(5, bytes(3)),
        _DOUBLE + _blob(6, bytes(4)),
        _integer(1, 3) + _blob(7, b"\x80"),
        _integer(1, 8) + _blob(9, bytes(7)),
        _FLOAT + b"\x2d" + bytes(3),
        _DOUBLE + b"\x31" + bytes(7),
        _FLOAT + _integer(5, 1),
    ):
        _rejected(_HEADER + _summary(_value(_blob(8, tensor))))


def test_scalar_tensor_must_not_mix_stores_or_guess_missing_values() -> None:
    single = _blob(5, bytes(4))
    for store in (
        b"",
        _blob(4, b""),
        _blob(4, bytes(8)),
        _blob(5, b""),
        _blob(5, bytes(8)),
        single * 2,
        single + b"\x2d" + bytes(4),
        single + _blob(4, bytes(4)),
        single + _blob(8, b"private"),
        _blob(6, bytes(8)),
        _integer(7, 1),
    ):
        _rejected(_HEADER + _summary(_value(_blob(8, _FLOAT + store))), _UNSUPPORTED)


def test_tag_limit_counts_utf8_bytes_and_only_distinct_supported_scalar_tags() -> None:
    tag = "界".encode() * 85 + b"x"
    assert len(tag) == wire.MAX_TAG == 256
    values = b"".join(_value(_SIMPLE, str(i).encode()) for i in range(127))
    media = _value(_blob(4, b""), b"another")
    stream = _HEADER + _summary(values + media) + _summary(_value(_SIMPLE, tag) * 2)
    assert wire.MAX_TAGS == 128 and len(list(wire.read(stream))[-1].values) == 2
    _rejected(stream + _summary(_value(_SIMPLE, b"another")), _LIMIT)
    _rejected(_HEADER + _summary(_value(_blob(4, b""), tag + b"y")), _LIMIT)


def test_value_and_record_bounds_are_per_file_including_skipped_content() -> None:
    skipped = _value(_blob(4, b""))
    data = _HEADER + _summary(skipped * 16384) + _summary(skipped * 16384)
    assert sum(f.ignored for f in wire.read(data)) == wire.MAX_VALUES == 32768
    _rejected(data + _summary(skipped), _LIMIT)
    graph = frame(_blob(4, b""))
    data = _HEADER + graph * 16383
    assert sum(1 for _ in wire.read(data)) == wire.MAX_RECORDS == 16384
    _rejected(data + graph, _LIMIT)


def test_source_and_frame_payload_sizes_have_separate_inclusive_byte_limits() -> None:
    assert (wire.MAX_SOURCE, wire.MAX_FRAME) == (4 * 1024**2, 1024**2)
    graph = _blob(4, bytes(wire.MAX_FRAME - 4))
    assert len(graph) == wire.MAX_FRAME
    prefix = _HEADER + frame(graph) * 3
    tail = _blob(4, bytes(wire.MAX_SOURCE - len(prefix) - 16 - 4))
    data = prefix + frame(tail)
    assert len(data) == wire.MAX_SOURCE and len(list(wire.read(data))) == 5
    _rejected(data + b"x", _LIMIT)
    _rejected(_HEADER + frame(graph + b"x"), _LIMIT)
