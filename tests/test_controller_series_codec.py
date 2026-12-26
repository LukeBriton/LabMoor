"""Public numeric file contract, independent of controllers, IPC and filesystem state."""

import hashlib
import math
import sys

import pytest

from labmoor.controller import series_codec as codec
from labmoor.private import Problem, digest, encode

CSV = b"step,split,loss\n"
JSON = b'{"step":0,"split":"train","loss":1}'


def reject(data, fmt, code):
    with pytest.raises(Problem) as caught:
        codec.parse(data, fmt)
    error = caught.value
    assert str(error) == error.code == code
    assert error.__context__ is None and error.__cause__ is None


def _observations(data, fmt):
    points = codec.parse(data, fmt)
    lines = data.splitlines(keepends=True)
    offset = len(lines[0]) if fmt == "csv" else 0
    for i, point in enumerate(points, 1):
        number = i + (fmt == "csv")
        raw = lines[number - 1]
        assert point == dict(
            index=i,
            line=number,
            offset=offset,
            length=len(raw),
            sha256=hashlib.sha256(raw).hexdigest(),
            segment=point["segment"],
            split=point["split"],
            step=point["step"],
            values=point["values"],
        )
        assert data[offset : offset + len(raw)] == raw
        offset += len(raw)
    assert offset == len(data)
    return points


def test_sparse_columns_escaped_json_keys_and_exact_line_attribution():
    csv = (
        b"split,step,segment,epoch,samples,loss,lr,elapsed_s,accuracy,f1,uar\r\n"
        b"val,1,,0,0,3.5,1e-3,0.0,0.25,0,1\n"
        b"train,0,0,0,4,0,1E+0,0e-999,,,\r\n"
        b"val,4,0,,8,,,2,0.5,,"
    )
    jsonl = (
        b'{"accuracy":0.25,"f1":0,"uar":1,"\\u0073tep":1,"split":"\\u0076al","segment":null,'
        b'"epoch":0,"samples":0,"loss":3.50,"lr":0.001,"elapsed_s":0}\r\n'
        b'{"split":"train","step":0,"epoch":0,"samples":4,"loss":0,"lr":1,"elapsed_s":0}\n'
        b'{"split":"val","step":4,"segment":0,"samples":8,"elapsed_s":2,"loss":null,"accuracy":0.5}'
    )
    first = _observations(csv, "csv")
    second = _observations(jsonl, "jsonl")
    assert len(first) == len(second) == 3
    for a, b in zip(first, second, strict=True):
        for field in ("index", "segment", "split", "step", "values"):
            assert encode(a[field]) == encode(b[field])
    assert list(first[0]["values"]) == list(codec.METRICS)
    assert all(type(first[0]["values"][name]) is int for name in ("epoch", "samples"))
    assert type(first[0]["values"]["uar"]) is float
    assert first[2]["values"] == {"samples": 8, "elapsed_s": 2.0, "accuracy": 0.5}
    assert codec.summarize(first) == codec.summarize(second)
    assert codec.curve(first, 0, "val", "loss") == dict(
        segment=0,
        split="val",
        metric="loss",
        n=1,
        missing=1,
        min=3.5,
        max=3.5,
        method="all",
        samples=[dict(index=1, line=2, step=1, value=3.5)],
    )


def test_grouping_is_lexical_sparse_and_restart_aware():
    points = codec.parse(
        b"step,split,segment,loss,epoch\n"
        b"10,val,,1,9\n11,train,0,,2\n7,test,,8,\n18,val,0,0,9\n19,val,0,,10\n"
        b"0,val,63,4,0\n",
        "csv",
    )
    before = encode(points)
    result = codec.summarize(points)
    assert result["rows"] == 6
    assert [(g["segment"], g["split"]) for g in result["groups"]] == [
        (0, "test"),
        (0, "train"),
        (0, "val"),
        (63, "val"),
    ]
    assert result["groups"][2] == dict(
        segment=0,
        split="val",
        rows=3,
        first_step=10,
        last_step=19,
        metrics={
            "loss": dict(n=2, missing=1, min=0.0, max=1.0),
            "epoch": dict(n=3, missing=0, min=9, max=10),
        },
    )
    assert codec.curve(points, 0, "val", "loss")["samples"] == [
        dict(index=1, line=2, step=10, value=1.0),
        dict(index=4, line=5, step=18, value=0.0),
    ]
    for group in (
        (0, "train", "loss"),
        (1, "val", "epoch"),
        (0, "VAL", "loss"),
        (True, "val", "loss"),
        (False, "val", "loss"),
        (0, "val", "step"),
    ):
        with pytest.raises(Problem, match="^SERIES_NO_DATA$"):
            codec.curve(points, *group)
    assert encode(points) == before


@pytest.mark.parametrize(
    "data,fmt,code",
    [
        (b"", "csv", "SERIES_EMPTY"),
        (CSV, "csv", "SERIES_EMPTY"),
        (b"", "jsonl", "SERIES_EMPTY"),
        (b"abc", "json", "SERIES_FORMAT"),
        ("step,split,loss", "csv", "SERIES_FORMAT"),
        (b"\xef\xbb\xbf" + CSV, "csv", "SERIES_FORMAT"),
        (b"\xef\xbb\xbf" + JSON, "jsonl", "SERIES_FORMAT"),
        (CSV + b"0,train,\xff", "csv", "SERIES_FORMAT"),
        (b'{"step":1,"split":"val","loss":"\xff"}', "jsonl", "SERIES_FORMAT"),
        (CSV + b"1,val,3\r", "csv", "SERIES_LINE"),
        (JSON + b"\r" + JSON, "jsonl", "SERIES_LINE"),
        (JSON + b"\n \t\r\n", "jsonl", "SERIES_LINE"),
        (CSV + b"\n", "csv", "SERIES_LINE"),
        (CSV + b'1,val,"3"', "csv", "SERIES_FORMAT"),
        (b'"step",split,loss\n1,val,3', "csv", "SERIES_FORMAT"),
        (b"step,split,loss,loss\n1,val,2,3", "csv", "SERIES_FIELDS"),
        (b"step,split,loss,\n1,val,2,", "csv", "SERIES_FIELDS"),
        (b"step,split,loss,path\n1,val,2,private", "csv", "SERIES_FIELDS"),
        (b"step,split\n1,val", "csv", "SERIES_FIELDS"),
        (CSV + b"1,val", "csv", "SERIES_FIELDS"),
        (CSV + b"1,val,1,", "csv", "SERIES_FIELDS"),
        (CSV + b"1,val,", "csv", "SERIES_FIELDS"),
        (CSV + b"1,validation,1", "csv", "SERIES_FIELDS"),
        (CSV + b"1,,1", "csv", "SERIES_FIELDS"),
        (CSV + b",val,1", "csv", "SERIES_NUMBER"),
        (b'{"step":0,"split":"val","loss":null}', "jsonl", "SERIES_FIELDS"),
        (b'{"step":0,"split":"val","loss":1,"other":null}', "jsonl", "SERIES_FIELDS"),
        (b'{"step":0,"split":"val","loss":1,"loss":2}', "jsonl", "SERIES_FIELDS"),
        (b'{"step":0,"split":"val","loss":1,"l\\u006fss":1}', "jsonl", "SERIES_FIELDS"),
        (b'{"step":0,"split":"val","\\uff4coss":1}', "jsonl", "SERIES_FIELDS"),
        (b'{"step":0,"split":"val","loss":true}', "jsonl", "SERIES_NUMBER"),
        (b'{"step":0,"split":"val","loss":"0.5"}', "jsonl", "SERIES_NUMBER"),
        (b'{"step":0,"split":null,"loss":1}', "jsonl", "SERIES_FIELDS"),
        (b'{"split":"val","loss":1}', "jsonl", "SERIES_FIELDS"),
        (b'{"step":null,"split":"val","loss":1}', "jsonl", "SERIES_NUMBER"),
        (b'{"step":0,"split":"val","loss":{}}', "jsonl", "SERIES_FORMAT"),
        (b'{"x":' + b"[" * 509 + b"]" * 509 + b"}", "jsonl", "SERIES_FORMAT"),
        (b"[" + JSON + b"]", "jsonl", "SERIES_FORMAT"),
        (JSON + JSON, "jsonl", "SERIES_FORMAT"),
        (JSON[:-1], "jsonl", "SERIES_FORMAT"),
        (b'{"step":0,"split":"val","loss":1,}', "jsonl", "SERIES_FORMAT"),
    ],
)
def test_exact_fields_physical_records_and_sanitized_errors(data, fmt, code):
    reject(data, fmt, code)


@pytest.mark.parametrize(
    "fmt,data,valid",
    [
        ("csv", CSV + b"0,val,0.25\n", 49),
        ("jsonl", b'{"step":0,"split":"val","loss":0.25}\n', 42),
    ],
)
def test_every_single_byte_replacement_stays_in_schema_or_fails_privately(fmt, data, valid):
    accepted = 0
    for i, old in enumerate(data):
        for byte in range(256):
            if byte == old:
                continue
            changed = data[:i] + bytes([byte]) + data[i + 1 :]
            try:
                points = codec.parse(changed, fmt)
            except Problem as exc:
                assert exc.__cause__ is None and exc.__context__ is None
                assert str(exc) == exc.code and exc.code.startswith("SERIES_")
            else:
                assert len(points) == 1 and set(points[0]["values"]) == {"loss"}
                assert codec.curve(points, 0, "val", "loss")["n"] == 1
                accepted += 1
    assert accepted == valid


@pytest.mark.parametrize("field", ["step", "segment", "epoch", "samples"])
@pytest.mark.parametrize("token", ["-0", "-1", "0.0", "1e0", "9007199254740992"])
def test_exact_unsigned_integers(field, token):
    fields = dict(step="0", split="val", segment="0", epoch="0", samples="1")
    fields[field] = token
    reject((",".join(fields) + "\n" + ",".join(fields.values())).encode(), "csv", "SERIES_NUMBER")
    fields["split"] = '"val"'
    data = "{" + ",".join(f'"{k}":{v}' for k, v in fields.items()) + "}"
    reject(data.encode(), "jsonl", "SERIES_NUMBER")


def test_numeric_boundaries_sign_normalization_and_precision():
    largest = 2**53 - 1
    data = (
        "step,split,segment,epoch,samples,loss,lr,elapsed_s,accuracy,f1,uar\n"
        f"{largest},test,63,{largest},{largest},1.7976931348623157e308,5e-324,-0.0,1,0,1.0"
    )
    point = codec.parse(data.encode(), "csv")[0]
    assert point["step"] == point["values"]["epoch"] == point["values"]["samples"] == largest
    assert point["values"]["loss"] == sys.float_info.max
    assert point["values"]["lr"] == math.ulp(0.0)
    assert math.copysign(1, point["values"]["elapsed_s"]) == 1
    assert codec.parse(CSV + b"1,val,1." + b"0" * 62, "csv")[0]["values"]["loss"] == 1
    reject(b"step,split,segment,loss\n0,val,64,1", "csv", "SERIES_NUMBER")


@pytest.mark.parametrize(
    "token",
    [
        b"+1",
        b"1.",
        b" 1",
        b"1 ",
        b"1_2",
        b".2",
        b"01",
        b"1e",
        b"1;2",
        b"=1+1",
        b"0x10",
        "\u0661".encode(),
    ],
)
def test_csv_decimal_grammar(token):
    reject(CSV + b"0,test," + token, "csv", "SERIES_NUMBER")


@pytest.mark.parametrize(
    "field,token",
    [
        ("loss", "1." + "0" * 63),
        ("loss", "-1"),
        ("loss", "1e-324"),
        ("loss", "-1e-999"),
        ("loss", "1.8e308"),
        ("loss", "1e" + "9" * 60),
        ("loss", "-Infinity"),
        ("lr", "Infinity"),
        ("lr", "0"),
        ("lr", "-0.0"),
        ("lr", "1e-999"),
        ("lr", "-0.01"),
        ("elapsed_s", "-0.1"),
        ("f1", "-1e-6"),
        ("accuracy", "1.000000000000000000001"),
        ("uar", "1.2"),
        ("uar", "NaN"),
    ],
)
def test_numeric_range_and_underflow_in_both_formats(field, token):
    csv = f"step,split,{field}\n1,val,{token}"
    jsonl = f'{{"step":1,"split":"val","{field}":{token}}}'
    reject(csv.encode(), "csv", "SERIES_NUMBER")
    reject(jsonl.encode(), "jsonl", "SERIES_NUMBER")


@pytest.mark.parametrize("metric", ["epoch", "samples", "elapsed_s"])
def test_order_does_not_reset_at_missing_values_or_split_switches(metric):
    data = f"step,split,{metric},loss\n1,val,10,1\n1,train,1,2\n3,val,,0\n"
    assert len(codec.parse((data + "6,val,10,1").encode(), "csv")) == 4
    reject((data + "6,val,9,1").encode(), "csv", "SERIES_ORDER")


@pytest.mark.parametrize("tail", ["2,val,1,0", "1,val,1,0", "3,test,0,1", "3,train,,1"])
def test_steps_strict_per_split_segments_global(tail):
    data = b"step,split,segment,loss\n2,val,1,1\n1,train,1,1\n"
    reject(data + tail.encode(), "csv", "SERIES_ORDER")


def test_exact_line_group_and_row_bounds():
    full = JSON.ljust(1022) + b"\r\n"
    assert codec.parse(full, "jsonl")[0]["length"] == 1024
    reject(b" " + full, "jsonl", "SERIES_LIMIT")
    reject(JSON.ljust(1025), "jsonl", "SERIES_LIMIT")
    groups = b"step,split,segment,loss\n" + b"".join(f"0,val,{i},1\n".encode() for i in range(32))
    assert len(codec.summarize(codec.parse(groups, "csv"))["groups"]) == 32
    reject(groups + b"0,train,31,1", "csv", "SERIES_LIMIT")
    reject(CSV + b"".join(f"{i},val,1\n".encode() for i in range(8193)), "csv", "SERIES_LIMIT")


@pytest.mark.parametrize("count,expected", [(200, 200), (201, 200), (8192, 200)])
def test_exact_file_boundary_and_curve_cutover(count, expected):
    rows = [
        f'{{"step":{i},"split":"train","loss":{i}}}'.encode().ljust(127) + b"\n"
        for i in range(count)
    ]
    data = b"".join(rows)
    if count == 8192:
        assert len(data) == 1024 * 1024
        reject(data + b" ", "jsonl", "SERIES_LIMIT")
    points = codec.parse(data, "jsonl")
    curve = codec.curve(points, 0, "train", "loss")
    samples = curve["samples"]
    assert len(points) == curve["n"] == count
    assert curve["method"] == ("all" if count == 200 else "minmax")
    assert len(samples) == expected and samples[0]["step"] == 0
    assert samples[-1]["step"] == count - 1 and curve["missing"] == 0
    assert all(s["index"] == s["line"] == s["value"] + 1 for s in samples)


def test_all_buckets_preserve_interior_extremes_with_stable_ties_and_missing_rows():
    # Exactly three observations in each bucket. Missing rows must never shift boundaries.
    values = ["1"]
    positions = [0]
    for i in range(99):
        base = len(values)
        if i == 50:
            values += ["0.1", "1e280", "5e-324"]
            positions.extend([base + 1, base + 2])
        elif i % 2:
            values += ["3", "3", "3"]
            positions.append(base)
        else:
            values += ["6", "6", "2"]
            positions.extend([base, base + 2])
    positions.append(len(values))
    values.append("4")
    data = b"step,split,epoch,loss\n" + b"".join(
        f"{2 * i},val,{i},\n{2 * i + 1},val,{i},{value}\n".encode()
        for i, value in enumerate(values)
    )
    points = codec.parse(data, "csv")
    curve = codec.curve(points, 0, "val", "loss")
    assert curve["missing"] == curve["n"] == 299
    assert curve["min"] == math.ulp(0.0) and curve["max"] == 1e280
    assert curve["samples"] == [
        dict(index=2 * i + 2, line=2 * i + 3, step=2 * i + 1, value=float(values[i]))
        for i in positions
    ]


def _dense(fmt):
    if fmt == "csv":
        yield b"step,split,epoch,samples,loss,lr,elapsed_s,accuracy,f1,uar\n"
    for i in range(8192):
        row = dict(
            step=i,
            split="val",
            epoch=i // 100,
            samples=i,
            loss=i % 97,
            lr=0.1,
            elapsed_s=i,
            accuracy=0.5,
            f1=0.25,
            uar=1,
        )
        if fmt == "csv":
            yield (",".join(map(str, row.values())) + "\n").encode()
        else:
            yield encode(row).ljust(127) + b"\n"


@pytest.mark.parametrize("fmt,size", [("csv", 322559), ("jsonl", 1048576)])
def test_full_density_formats_and_complete_prefixes_agree(fmt, size):
    data = b"".join(_dense(fmt))
    assert len(data) == size
    points = codec.parse(data, fmt)
    boundary = data.rfind(b"\n", 0, 49152) + 1
    prefix = codec.parse(data[:boundary], fmt)
    assert prefix == points[: len(prefix)] and points[len(prefix)]["offset"] == boundary
    summary = codec.summarize(points)
    curve = codec.curve(points, 0, "val", "loss")
    assert curve["min"] == 0 and curve["max"] == 96 and len(curve["samples"]) == 200
    # File-specific positions and original bytes differ. Compare the complete numeric projection.
    for sample in curve["samples"]:
        sample.pop("line")
    observed = [(p["index"], p["segment"], p["split"], p["step"], p["values"]) for p in points]
    assert digest([observed, summary, curve]) == (
        "907884739c0d6671aaf4a97da62a911357c462a537039a20684b8ebe79e4a0cf"
    )
