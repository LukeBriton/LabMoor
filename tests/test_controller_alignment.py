"""Cross-check source positions, exact-step matches and deterministic display sampling."""

import hashlib
import json
import math
import random
import sys

import pytest

from labmoor.controller import alignment, series_codec
from labmoor.private import Problem, digest, encode

MAX = 2**53 - 1


def source(raw, fmt="csv"):
    return raw, fmt, series_codec.parse(raw, fmt)


def case(a, b, metric="loss", split="val", segments=(0, 0)):
    def side(file, segment):
        raw, fmt, points = file
        sha = hashlib.sha256(raw).hexdigest()
        summary = series_codec.summarize(points)
        group = next(
            g for g in summary["groups"] if g["segment"] == segment and g["split"] == split
        )
        item = dict(id=sha[:32], label="本地 ＆ 数值", format=fmt, sha256=sha)
        return dict(
            item,
            receipt=digest(["local-measurements-1", dict(item, size=len(raw)), summary]),
            segment=segment,
            rows=group["rows"],
            n=group["metrics"][metric]["n"],
            first_step=group["first_step"],
            last_step=group["last_step"],
        )

    preview = dict(
        format="local-alignment-1",
        baseline=side(a, segments[0]),
        candidate=side(b, segments[1]),
        split=split,
        metric=metric,
        direction="candidate_minus_baseline",
    )
    return dict(preview, digest=digest(preview)), a[2], b[2]


def check_evidence(preview, comparison, rows):
    expected = dict(
        preview=preview,
        comparison={k: v for k, v in comparison.items() if k != "evidence"},
        rows=rows,
    )
    raw = json.dumps(expected, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
    assert alignment.evidence_bytes(preview, comparison, rows) == raw
    assert hashlib.sha256(raw).hexdigest() == comparison["evidence"]


def test_sparse_rows_distinguish_missing_values_absent_steps_and_overlapping_resets():
    a = source(
        b"step,segment,split,loss,accuracy\r\n"
        b"0,,train,70,\n0,,val,2,\r\n1,,val,,0.25\n2,,val,3,\n4,,val,,0\n5,,val,4,\n"
        b"7,,val,8,\n8,,val,4,\n9,,val,,1\n10,,val,4,\r\n0,1,val,88,"
    )
    b = source(
        b'{"step":0,"split":"val","loss":34}\n'
        b'{"segment":2,"step":0,"split":"val","loss":1}\r\n'
        b'{"segment":2,"step":1,"split":"val","loss":9}\n'
        b'{"segment":2,"step":2,"split":"val","loss":4}\n'
        b'{"segment":2,"step":3,"split":"val","epoch":0}\n'
        b'{"segment":2,"step":4,"split":"val","loss":null,"epoch":1}\n'
        b'{"segment":2,"step":5,"split":"test","loss":3}\n'
        b'{"segment":2,"step":6,"split":"val","loss":1}\n'
        b'{"segment":2,"step":7,"split":"val","loss":7}\n'
        b'{"segment":2,"step":8,"split":"val","loss":5}\n'
        b'{"segment":2,"step":10,"split":"val","epoch":12}',
        "jsonl",
    )
    inputs = case(a, b, segments=(0, 2))
    original = encode(inputs)
    result, rows = alignment.compare(*inputs)
    assert result["sampling"] == "all"
    assert result["total"] == 11 and result["n"] == 4 and result["neither"] == 3
    assert result["baseline_only"] == result["candidate_only"] == 2
    values = [
        (2, 1, -1),
        (None, 9, None),
        (3, 4, 1),
        (None, None, None),
        (None, None, None),
        (4, None, None),
        (None, 1, None),
        (8, 7, -1),
        (4, 5, 1),
        (None, None, None),
        (4, None, None),
    ]
    expected = [
        dict(index=i + 1, step=i, baseline=x, candidate=y, delta=d)
        for i, (x, y, d) in enumerate(values)
    ]
    assert result["samples"] == expected
    assert result["low"] == expected[0] and result["high"] == expected[2]
    assert result["last"] == expected[8]
    for name, raw, line_numbers in (
        ("baseline", a[0], [3, 4, 5, None, 6, 7, None, 8, 9, 10, 11]),
        ("candidate", b[0], [2, 3, 4, 5, 6, None, 8, 9, 10, None, 11]),
    ):
        lines = raw.splitlines(keepends=True)
        for row, point, line in zip(rows, expected, line_numbers, strict=True):
            assert set(row) == set(point)
            for key in ("index", "step", "delta"):
                assert row[key] == point[key]
            if line is None:
                assert row[name] is None
                continue
            offset = sum(map(len, lines[: line - 1]))
            length = len(lines[line - 1])
            assert row[name] == dict(line=line, offset=offset, length=length, value=point[name])
            assert raw[offset : offset + length] == lines[line - 1]
    check_evidence(inputs[0], result, rows)
    assert alignment.compare(*inputs) == (result, rows)
    assert encode(inputs) == original


def test_two_segments_in_one_source_select_only_requested_split_and_direction():
    both = source(
        b"segment,split,step,f1\n0,val,0,0.5\n0,test,0,0.875\n0,test,99,1\n"
        b"63,test,0,0.25\n63,test,100,1\n63,val,102,0.5\n"
    )
    for segments, delta in [((0, 63), -0.625), ((63, 0), 0.625)]:
        result, rows = alignment.compare(*case(both, both, "f1", "test", segments))
        assert [r["step"] for r in rows] == [0, 99, 100]
        assert rows[0]["delta"] == delta and result["n"] == 1
        assert result["last"] == result["low"] == result["high"] == result["samples"][0]
    with pytest.raises(Problem, match="COMPARISON_SAME_SOURCE"):
        alignment.compare(*case(both, both, "f1", "test"))


@pytest.mark.parametrize("metric", ["samples", "epoch"])
def test_integral_measurements_and_high_steps_remain_exact(metric):
    def file(first, last):
        return source(f"step,split,{metric}\n0,val,{first}\n{MAX},val,{last}\n".encode())

    a, b = file(MAX, MAX), file(0, MAX - 1)
    for files, sign in [((a, b), -1), ((b, a), 1)]:
        result, rows = alignment.compare(*case(*files, metric))
        assert [row["step"] for row in rows] == [0, MAX]
        assert [row["delta"] for row in rows] == [sign * MAX, sign]
        for point in result["samples"]:
            assert all(type(value) is int for value in point.values())


@pytest.mark.parametrize(
    "metric,x,y",
    [
        ("loss", sys.float_info.max, 0.0),
        ("lr", 5e-324, sys.float_info.max),
        ("elapsed_s", 0.0, 5e-324),
        ("accuracy", 1.0, 0.0),
        ("f1", 0.0, 0.125),
        ("uar", 5e-324, 0.0),
    ],
)
def test_finite_floating_differences_keep_raw_units(metric, x, y):
    def file(value):
        return source(f"step,split,{metric}\n0,val,{value}".encode())

    inputs = case(file(x), file(y), metric)
    result, rows = alignment.compare(*inputs)
    assert rows[0]["delta"] == y - x and math.isfinite(rows[0]["delta"])
    assert type(rows[0]["delta"]) is float and rows[0]["delta"] != 0
    check_evidence(inputs[0], result, rows)


def curve(values):
    lines = [f"{step},val,{v if v is not None else ''},{step}\n" for step, v in values.items()]
    return source(("step,split,loss,samples\n" + "".join(lines)).encode())


@pytest.mark.parametrize("n", [1, 127, 128, 129, 130, 168])
def test_bucket_floor_boundaries_ties_and_independent_endpoints(n):
    inputs = case(curve(dict.fromkeys(range(n), 1)), curve(dict.fromkeys(range(n), 2)))
    result, rows = alignment.compare(*inputs)
    assert result["low"] == result["high"] == result["samples"][0]
    assert result["last"] == result["samples"][-1]
    if n <= 128:
        assert result["sampling"] == "all"
        assert [p["step"] for p in result["samples"]] == list(range(n))
    else:
        assert result["sampling"] == "bucket_extrema"
        assert [p["step"] for p in result["samples"]] == [i * n // 21 for i in range(21)] + [n - 1]
    assert len(rows) == n


def test_all_six_distinct_extremes_per_bucket_and_unsampled_row_evidence():
    x = [5, 0, 10, 4, 7, 9, 1, 5] * 21
    y = [5, 4, 7, 0, 10, 1, 9, 5] * 21
    inputs = case(curve(dict(enumerate(x))), curve(dict(enumerate(y))))
    result, rows = alignment.compare(*inputs)
    assert len(result["samples"]) == 128
    assert [p["step"] for p in result["samples"]] == [
        i for i in range(168) if i in (0, 167) or i % 8 not in (0, 7)
    ]
    check_evidence(inputs[0], result, rows)
    raw = alignment.evidence_bytes(inputs[0], result, rows)
    assert alignment.evidence_bytes(inputs[0], dict(result, evidence="ignored"), rows) == raw
    rows[7]["baseline"]["offset"] += 1
    assert alignment.evidence_bytes(inputs[0], result, rows) != raw


def oracle(x, y):
    """Assign points to buckets individually. Stable sorts preserve first ties."""
    all_points, matched = [], []
    counts = dict(baseline_only=0, candidate_only=0, neither=0)
    for step in sorted(set(x).union(y)):
        a, b = x.get(step), y.get(step)
        point = dict(index=len(all_points) + 1, step=step, baseline=a, candidate=b, delta=None)
        if a is None or b is None:
            category = {(True, False): "baseline_only", (False, True): "candidate_only"}
            counts[category.get((a is not None, b is not None), "neither")] += 1
        else:
            point["delta"] = b - a
            matched.append(point)
        all_points.append(point)
    n = len(all_points)
    samples = all_points
    if n > 128:
        groups = [[] for _ in range(21)]
        for point in all_points:
            groups[(21 * point["index"] - 1) // n].append(point)
        keep = {1, n}
        for group in groups:
            for field in ("baseline", "candidate", "delta"):
                valid = [p for p in group if p[field] is not None]
                if valid:
                    for reverse in (False, True):
                        ordered = sorted(valid, key=lambda p: p[field], reverse=reverse)
                        keep.add(ordered[0]["index"])
        samples = [p for p in all_points if p["index"] in keep]
    return dict(
        counts,
        total=n,
        n=len(matched),
        low=sorted(matched, key=lambda p: p["delta"])[0] if matched else None,
        high=sorted(matched, key=lambda p: -p["delta"])[0] if matched else None,
        last=matched[-1] if matched else None,
        sampling="all" if n <= 128 else "bucket_extrema",
        samples=samples,
    )


@pytest.mark.parametrize("seed", [19, 237, 941])
def test_deterministic_sparse_random_cases_against_reference(seed):
    rng = random.Random(seed)
    for count in [20, 110, 178, 219, 407, 983, 1587]:
        steps = sorted(rng.sample(range(10**7), count))

        def sparse():
            return {
                step: rng.choice([None, None, 0, 0.5, 1, 1, 3, 12])
                for step in steps
                if rng.random() < 0.66
            }

        x, y = sparse(), sparse()
        inputs = case(curve(x), curve(y))
        result, rows = alignment.compare(*inputs)
        check_evidence(inputs[0], result, rows)
        assert {k: v for k, v in result.items() if k != "evidence"} == oracle(x, y)
        assert len(result["samples"]) <= 128
        assert [row["step"] for row in rows] == sorted(set(x) | set(y))
        for i, row in enumerate(rows, 1):
            step = row["step"]
            assert row["index"] == i
            for name, values in (("baseline", x), ("candidate", y)):
                if step in values:
                    assert row[name]["value"] == values[step]
                else:
                    assert row[name] is None
            if x.get(step) is not None and y.get(step) is not None:
                assert row["delta"] == y[step] - x[step]
            else:
                assert row["delta"] is None


def test_empty_buckets_and_zero_comparable_steps_do_not_manufacture_observations():
    x = dict.fromkeys(range(0, 178, 2))
    y = dict.fromkeys(range(1, 178, 2))
    x[2], y[177] = 0, 4
    inputs = case(curve(x), curve(y))
    result, rows = alignment.compare(*inputs)
    assert result["low"] is result["high"] is result["last"] is None
    assert result["total"] == 178 and result["neither"] == 176 and result["n"] == 0
    assert result["baseline_only"] == result["candidate_only"] == 1
    assert [p["step"] for p in result["samples"]] == [0, 2, 177]
    assert len(rows) == 178 and all(r["delta"] is None for r in rows)
    check_evidence(inputs[0], result, rows)


def maximum(overlap):
    first = MAX - 16383
    left = {first + 2 * i: i % 29 for i in range(8192)}
    right = {first + 2 * i + (0 if overlap else 1): i % 37 for i in range(8192)}
    return case(curve(left), curve(right))


@pytest.mark.parametrize("overlap", [False, True])
def test_two_full_files_and_largest_union(overlap):
    inputs = maximum(overlap)
    assert len(inputs[1]) == len(inputs[2]) == 8192
    result, rows = alignment.compare(*inputs)
    assert result["sampling"] == "bucket_extrema" and len(result["samples"]) <= 128
    assert result["total"] == len(rows) == (8192 if overlap else 16384)
    assert result["n"] == (8192 if overlap else 0)
    assert result["neither"] == 0
    assert result["baseline_only"] == result["candidate_only"] == (0 if overlap else 8192)
    assert result["samples"][0]["step"] == MAX - 16383
    assert result["samples"][-1]["step"] == MAX - int(overlap)
    assert all(r["index"] == i for i, r in enumerate(rows, 1))
    if overlap:
        assert [r["delta"] for r in rows] == [i % 37 - i % 29 for i in range(8192)]
    else:
        assert [r["step"] for r in rows] == list(range(MAX - 16383, MAX + 1))
        assert all(r["delta"] is None for r in rows)
    check_evidence(inputs[0], result, rows)


@pytest.mark.parametrize("side", ["baseline", "candidate"])
@pytest.mark.parametrize(
    "name,value",
    [("rows", 2.0), ("n", True), ("n", 2), ("first_step", 1), ("last_step", 10)],
)
def test_selected_counts_and_step_bounds_must_match_preview(side, name, value):
    inputs = case(curve({0: 1, 7: None}), curve({0: None, 7: 0}))
    inputs[0][side][name] = value
    with pytest.raises(Problem, match="SERIES_CHANGED"):
        alignment.compare(*inputs)


@pytest.mark.parametrize(
    "name,value", [("metric", "other"), ("split", "all"), ("segment", False), ("segment", 64)]
)
def test_invalid_selectors(name, value):
    inputs = case(curve({0: 0}), curve({1: 0}))
    target = inputs[0]["candidate"] if name == "segment" else inputs[0]
    target[name] = value
    with pytest.raises(Problem, match="INVALID_REQUEST"):
        alignment.compare(*inputs)


@pytest.mark.parametrize("side", [1, 2])
def test_no_observations_for_one_selection_or_metric(side):
    inputs = case(curve({0: 1}), curve({0: 2}))
    inputs[side][0]["values"].pop("loss")
    with pytest.raises(Problem, match="SERIES_NO_DATA"):
        alignment.compare(*inputs)
    inputs[side].clear()
    with pytest.raises(Problem, match="SERIES_NO_DATA"):
        alignment.compare(*inputs)


@pytest.mark.parametrize("fault", ["duplicate", "negative", "bool", "infinity", "nan"])
def test_malformed_selected_measures_or_order_cannot_bias_alignment(fault):
    inputs = case(curve({0: 1, 1: 2}), curve({0: 2}))
    row = inputs[1][1]
    if fault == "duplicate":
        row["step"] = 0
    else:
        row["values"]["loss"] = {
            "negative": -0.1,
            "bool": False,
            "infinity": math.inf,
            "nan": math.nan,
        }[fault]
    with pytest.raises(Problem, match="SERIES_CHANGED"):
        alignment.compare(*inputs)
