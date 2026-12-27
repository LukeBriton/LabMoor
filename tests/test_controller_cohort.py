"""Paired comparisons from synthetic parsed measurements. No file or service access."""

from __future__ import annotations

import hashlib
import math
import statistics
import sys
from copy import deepcopy
from fractions import Fraction

import pytest

from labmoor.controller import cohort, series, series_codec
from labmoor.private import Problem, digest, encode

MAX_STEP = 2**53 - 1
LARGEST = sys.float_info.max
SMALLEST = math.ulp(0.0)
MATRIX = [
    {42: 0.75, 6: 1, 2: 0.25, 9: 0, 7: 0.5, 10: 0.25, 11: 0.5},
    {7: 0.5, 42: 0.5, 2: 0.5, 6: 1, 9: "NO_STEP", 10: "NO_VALUE", 11: "NO_SPLIT"},
    {2: 0.75, 7: 0.75, 42: 0.75, 9: 0.25, 10: 1, 11: 0},
]


def declaration(matrix, *, metric="accuracy", step=2, split="val", axis="seed"):
    groups = []
    count = 0
    for i, values in enumerate(matrix):
        members = []
        for unit in values:
            count += 1
            members.append(
                dict(id=f"{1000 - count:032x}", unit=unit, segment=63 if count % 2 else 0)
            )
        groups.append(dict(label=f"实验 M{i}", members=members))
    return dict(axis=axis, step=step, metric=metric, split=split, groups=groups)


def parse(spec, member, value, serial):
    """Include tempting extra rows in other splits and earlier restart segments."""
    step, split, metric = spec["step"], spec["split"], spec["metric"]
    segment = member["segment"]
    rows = []
    if segment:
        rows.append(dict(step=step, segment=0, split=split, samples=11, **{metric: 1}))
    rows.append(dict(step=step, segment=segment, split="train", samples=serial, **{metric: 0}))
    samples = serial**5  # Deliberately vary counts by orders of magnitude.
    points = []
    if value == "NO_STEP":
        points = [(step - 1, 0.5), (step + 1, 0.75)]
    elif value != "NO_SPLIT":
        points = [(step, None if value == "NO_VALUE" else value)]
    for number, sample in points:
        rows.append(
            dict(step=number, segment=segment, split=split, samples=samples, **{metric: sample})
        )
    if serial % 3:
        fmt = "csv"
        columns = ("step", "segment", "split", "samples", metric)
        lines = [",".join(columns)]
        for row in rows:
            lines.append(",".join("" if row[k] is None else str(row[k]) for k in columns))
        raw = "\r\n".join(lines).encode()
    else:
        fmt = "jsonl"
        raw = b"\n".join(map(encode, rows)) + b"\n"
    parsed = series_codec.parse(raw, fmt)
    overview = series_codec.summarize(parsed)
    item = dict(
        id=member["id"],
        label=f"合成 {serial}",
        format=fmt,
        size=len(raw),
        sha256=hashlib.sha256(raw).hexdigest(),
    )
    relevant = [r for r in parsed if r["segment"] == segment and r["split"] == split]
    source = dict(
        id=item["id"],
        label=item["label"],
        format=item["format"],
        sha256=item["sha256"],
        receipt=series.receipt(item, overview),
        segment=segment,
        rows=len(relevant),
        n=sum(metric in r["values"] for r in relevant),
        first_step=relevant[0]["step"] if relevant else None,
        last_step=relevant[-1]["step"] if relevant else None,
    )
    selected = next((r for r in relevant if r["step"] == step), None)
    if selected:
        at = selected["offset"]
        assert raw[at : at + selected["length"]] == raw.splitlines(True)[selected["line"] - 1]
    return source, selected


def prepare(matrix, **options):
    spec = declaration(matrix, **options)
    units = sorted(set().union(*matrix))
    sources, selected = [], {}
    for group, values in zip(spec["groups"], matrix, strict=True):
        for member in group["members"]:
            source, point = parse(spec, member, values[member["unit"]], len(sources) + 1)
            sources.append(source)
            selected[member["id"]] = point
    preview = dict(format="local-cohort-1", design=spec, units=units, sources=sources)
    return dict(preview, digest=digest(preview)), selected


def compute(matrix, **options):
    preview, selected = prepare(matrix, **options)
    original = encode([preview, selected])
    result = cohort.compute(preview, selected)
    assert encode([preview, selected]) == original
    assert set(result) == {
        "direction",
        "verdict",
        "common",
        "excluded",
        "cells",
        "groups",
        "evidence",
    }
    body = {k: v for k, v in result.items() if k != "evidence"}
    assert result["evidence"] == digest({"preview": preview, "result": body})
    assert len(encode(dict(preview=preview, result=result))) <= 120 * 1024
    return result


def test_design_preserves_the_original_file_order_and_exact_labels():
    spec = declaration(MATRIX, axis="fold", step=MAX_STEP)
    raw = encode(spec)
    assert cohort.FORMAT == "local-cohort-1"
    assert cohort.design(spec) == [f"{i:032x}" for i in range(999, 979, -1)]
    assert encode(spec) == raw


@pytest.mark.parametrize("value", [None, True, 1, 0.1, "x", [], {}, (), b""])
def test_non_declarations_raise_a_closed_error(value):
    with pytest.raises(Problem, match="^INVALID_REQUEST$"):
        cohort.design(value)


@pytest.mark.parametrize(
    "key,bad",
    [
        ("axis", "Seed"),
        ("axis", "run"),
        ("axis", None),
        ("axis", []),
        ("metric", "lr"),
        ("metric", "val_loss"),
        ("metric", []),
        ("metric", None),
        ("split", "train"),
        ("split", "VAL"),
        ("split", True),
        ("split", {}),
        ("step", -1),
        ("step", MAX_STEP + 1),
        ("step", True),
        ("step", False),
        ("step", 0.0),
        ("step", "0"),
        ("step", math.inf),
        ("step", math.nan),
        ("groups", []),
        ("groups", None),
        ("groups", {}),
        ("groups", [None, None]),
        ("label", ""),
        ("label", "   "),
        ("label", "中文 "),
        ("label", "x" * 49),
        ("label", None),
        ("label", "private key"),
        ("label", "C:\\private\\run.py"),
        ("label", "实验 m1"),
        ("label", 10),
        ("label", "\u202epath"),
        ("members", []),
        ("members", {}),
        ("members", [None]),
        ("members", [[]]),
        ("id", None),
        ("id", []),
        ("id", "A" * 32),
        ("id", "0" * 31),
        ("id", "../file"),
        ("unit", -1),
        ("unit", 1000000),
        ("unit", False),
        ("unit", 2.0),
        ("unit", "2"),
        ("segment", 64),
        ("segment", -1),
        ("segment", False),
        ("segment", 0.0),
    ],
)
def test_invalid_labels_fields_and_boolean_numbers_are_rejected(key, bad):
    spec = declaration(MATRIX)
    group = spec["groups"][0]
    target = spec if key in spec else group if key in group else group["members"][0]
    target[key] = bad
    with pytest.raises(Problem, match="^INVALID_REQUEST$"):
        cohort.design(spec)


def test_every_declared_object_is_closed_and_required():
    spec = declaration(MATRIX)
    group = spec["groups"][0]
    for obj in (spec, group, group["members"][0]):
        for key in tuple(obj):
            value = obj.pop(key)
            with pytest.raises(Problem, match="INVALID_REQUEST"):
                cohort.design(spec)
            obj[key] = value
        for extra in ("path", "scope", "project", "reviewed", "direction", "score"):
            obj[extra] = "private"
            with pytest.raises(Problem, match="^INVALID_REQUEST$"):
                cohort.design(spec)
            del obj[extra]


@pytest.mark.parametrize("fault", ["same-file", "restart", "same-unit", "same-label"])
def test_one_file_is_not_an_independent_replicate_and_units_must_be_unique_in_a_group(fault):
    spec = declaration(MATRIX)
    a, b = spec["groups"][:2]
    left, right = a["members"][0], b["members"][0]
    if fault in ("same-file", "restart"):
        right.update(id=left["id"], segment=left["segment"] if fault == "same-file" else 1)
    elif fault == "same-unit":
        a["members"][1]["unit"] = left["unit"]
    else:
        b["label"] = a["label"].casefold()
    with pytest.raises(Problem, match="INVALID_REQUEST"):
        cohort.design(spec)


@pytest.mark.parametrize("sizes", [(1,), (1,) * 7, (13, 1), (12, 12, 1), (5,) * 5])
def test_member_group_and_union_caps(sizes):
    with pytest.raises(Problem, match="INVALID_REQUEST"):
        cohort.design(declaration([dict.fromkeys(range(n), 0) for n in sizes]))
    with pytest.raises(Problem, match="INVALID_REQUEST"):
        cohort.design(declaration([dict.fromkeys(range(12), 0), {12: 0}]))


@pytest.mark.parametrize("axis", ["fold", "seed"])
@pytest.mark.parametrize("metric", ["accuracy", "f1", "uar", "loss"])
@pytest.mark.parametrize("split", ["val", "test"])
def test_exact_three_way_intersection_equal_unit_weight_and_signed_paired_statistics(
    axis, metric, split
):
    answer = compute(MATRIX, axis=axis, metric=metric, split=split)
    minimize = metric == "loss"
    assert answer["direction"] == ("minimize" if minimize else "maximize")
    assert answer["verdict"] == ("RANKED" if split == "val" else "DESCRIPTIVE")
    assert answer["common"] == [2, 7, 42]
    assert answer["excluded"] == [6, 9, 10, 11]
    ranks = [1, 1, 3] if minimize else [2, 2, 1]
    if split == "test":
        ranks = [None] * 3
    assert answer["groups"] == [
        dict(
            group=0,
            available=7,
            n=3,
            mean=0.5,
            stdev=0.25,
            delta_mean=None,
            delta_stdev=None,
            wins=0,
            ties=0,
            losses=0,
            rank=ranks[0],
        ),
        dict(
            group=1,
            available=4,
            n=3,
            mean=0.5,
            stdev=0.0,
            delta_mean=0.0,
            delta_stdev=0.25,
            wins=1,
            ties=1,
            losses=1,
            rank=ranks[1],
        ),
        dict(
            group=2,
            available=6,
            n=3,
            mean=0.75,
            stdev=0.0,
            delta_mean=0.25,
            delta_stdev=0.25,
            wins=0 if minimize else 2,
            ties=1,
            losses=2 if minimize else 0,
            rank=ranks[2],
        ),
    ]


def test_all_four_absence_reasons_and_exact_original_line_spans():
    preview, selected = prepare(MATRIX)
    result = cohort.compute(preview, selected)
    actual = result["cells"]
    expected = []
    for i, group in enumerate(preview["design"]["groups"]):
        identities = {m["unit"]: m["id"] for m in group["members"]}
        for unit in [2, 6, 7, 9, 10, 11, 42]:
            key = identities.get(unit)
            point = selected.get(key)
            entry = MATRIX[i].get(unit, "NO_MEMBER")
            reason = entry if type(entry) is str else "OK"
            expected.append(
                dict(
                    group=i,
                    unit=unit,
                    id=key,
                    status=reason,
                    line=point["line"] if point else None,
                    offset=point["offset"] if point else None,
                    length=point["length"] if point else None,
                    value=float(entry) if reason == "OK" else None,
                )
            )
    assert actual == expected
    assert {row["status"] for row in actual} == {
        "OK",
        "NO_VALUE",
        "NO_STEP",
        "NO_MEMBER",
        "NO_SPLIT",
    }
    assert all(type(row["value"]) is float for row in actual if row["status"] == "OK")
    assert result == cohort.compute(preview, dict(reversed(selected.items())))
    assert "samples" not in str(actual) and "train" not in str(actual)


@pytest.mark.parametrize("n", [0, 1])
@pytest.mark.parametrize("split", ["val", "test"])
def test_no_statistics_or_ranking_when_fewer_than_two_units_are_common(n, split):
    second = {2: 0.5, 3: 1.0, 0: "NO_SPLIT"}
    if n:
        second[0] = 0.5
    answer = compute([{0: 0.25, 1: 1.0}, second], split=split)
    assert answer["verdict"] == "INSUFFICIENT"
    assert answer["common"] == ([0] if n else [])
    assert [g["available"] for g in answer["groups"]] == [2, n + 2]
    for group in answer["groups"]:
        assert group["n"] == n
        assert all(group[k] is None for k in ("mean", "stdev", "delta_mean", "delta_stdev", "rank"))
        assert group["wins"] == group["ties"] == group["losses"] == 0


def test_exact_means_can_rank_differently_when_float_displays_match():
    above = math.nextafter(0.5, 1)
    rows = [
        {1: 0.5, 0: 0.5},
        {0: above, 1: 0.5},
        {1: above, 0: 0.5},
        {0: 0.25, 1: 0.75},
        {0: 0.25, 1: 0.25},
    ]
    result = compute(rows, step=0)
    groups = result["groups"]
    assert [g["mean"] for g in groups] == [0.5] * 4 + [0.25]
    assert [g["rank"] for g in groups] == [3, 1, 1, 3, 5]
    assert groups[1]["delta_mean"] == (above - 0.5) / 2
    assert groups[1]["wins"] == groups[1]["ties"] == 1
    test = compute(rows, split="test")
    assert all(g["rank"] is None for g in test["groups"])


def test_signed_differences_remain_paired_through_catastrophic_cancellation():
    large = 2.0**900
    a = {0: large, 1: 1.0, 2: 0.0}
    b = {2: 1.25, 1: large, 0: 0.0}
    groups = compute([a, b], metric="loss", step=MAX_STEP)["groups"]
    assert groups[0]["mean"] == groups[1]["mean"]
    assert [g["rank"] for g in groups] == [1, 2]
    assert groups[1]["delta_mean"] == 1 / 12
    assert groups[1]["delta_stdev"] == large
    assert groups[1]["wins"] == 1 and groups[1]["losses"] == 2


def test_large_input_means_and_spreads_need_no_intermediate_float_sum_or_square():
    groups = compute(
        [{0: LARGEST, 1: LARGEST}, {0: 0.0, 1: LARGEST}, {0: 0.0, 1: 0.0}],
        metric="loss",
    )["groups"]
    assert groups[0]["mean"] == LARGEST and groups[0]["stdev"] == 0.0
    assert groups[1]["mean"] == LARGEST / 2
    assert groups[1]["stdev"] == pytest.approx(LARGEST / math.sqrt(2))
    assert groups[1]["delta_mean"] == -LARGEST / 2
    assert groups[2]["delta_mean"] == -LARGEST and groups[2]["delta_stdev"] == 0.0
    assert [g["rank"] for g in groups] == [3, 2, 1]


def test_representable_subnormals_survive_pairing_and_square_root():
    a = {1: SMALLEST, 2: 3 * SMALLEST}
    b = {2: SMALLEST, 1: 3 * SMALLEST}
    left, right = compute([a, b], metric="loss")["groups"]
    assert left["mean"] == right["mean"] == 2 * SMALLEST
    assert left["stdev"] == right["stdev"] == SMALLEST
    assert right["delta_mean"] == 0.0 and right["delta_stdev"] == 3 * SMALLEST
    assert right["wins"] == right["losses"] == 1


@pytest.mark.parametrize(
    "a,b",
    [
        ([LARGEST, 0.0], [0.0, LARGEST]),  # paired sample stdev overflows
        ([SMALLEST, 0.0], [0.0, 0.0]),  # mean rounds to zero
        ([1.0, SMALLEST], [1.0, 0.0]),  # paired mean rounds to zero
        ([SMALLEST] * 4 + [SMALLEST * 2], [0.0] * 5),  # sample stdev rounds to zero
        (
            [0.0, 0.0, SMALLEST, SMALLEST * 2, SMALLEST * 3],
            [SMALLEST, SMALLEST, SMALLEST * 2, SMALLEST * 3, SMALLEST * 5],
        ),
    ],
)
def test_unrepresentable_means_and_spreads_reject_the_whole_analysis(a, b):
    matrix = [dict(enumerate(row)) for row in (a, b)]
    with pytest.raises(Problem, match="^COHORT_RANGE$"):
        compute(matrix, metric="loss")


def test_excluded_extremes_are_never_silently_used_in_statistics():
    groups = compute(
        [{0: 0.5, 1: 0.25, 2: LARGEST}, {0: 0.5, 1: 0.25, 2: "NO_VALUE"}],
        metric="loss",
    )["groups"]
    assert groups[0]["mean"] == groups[1]["mean"] == 0.375
    assert groups[1]["ties"] == 2 and groups[1]["rank"] == 1


def test_full_twelve_unit_overlap_uses_sample_stdev_and_the_original_unit_scale():
    left = {i: i / 16 for i in range(12)}
    right = {i: (i + 2) / 16 for i in reversed(left)}
    groups = compute([left, right], metric="uar", axis="fold")["groups"]
    assert groups[0]["n"] == groups[1]["n"] == 12
    assert groups[0]["mean"] == float(sum(map(Fraction, left.values())) / 12)
    assert groups[0]["stdev"] == statistics.stdev(left.values())
    assert groups[1]["wins"] == 12 and groups[1]["delta_mean"] == 0.125
    assert groups[1]["delta_stdev"] == 0.0


def test_maximum_sparse_matrix_and_long_unicode_labels_fit_the_response_budget():
    units = [0, *range(1, 11), 999999]
    matrix = [{units[(4 * i + j) % 12]: LARGEST for j in range(4)} for i in range(6)]
    preview, selected = prepare(matrix, metric="loss", step=MAX_STEP)
    for i, group in enumerate(preview["design"]["groups"]):
        group["label"] = "组" * 47 + str(i)
    for source in preview["sources"]:
        source["label"] = "数" * 48
    preview["digest"] = digest({k: v for k, v in preview.items() if k != "digest"})
    result = cohort.compute(preview, selected)
    assert len(result["cells"]) == 72 and len(result["groups"]) == 6
    assert not result["common"] and result["excluded"] == units
    assert len(encode(dict(preview=preview, result=result))) <= 120 * 1024


def reseal(preview):
    preview["digest"] = digest({k: v for k, v in preview.items() if k != "digest"})


@pytest.fixture
def sample():
    return prepare([{3: 0.5, 0: 0.0}, {0: 0.0, 3: 0.75}])


@pytest.mark.parametrize("part", ["design", "metric", "source", "digest", "null"])
def test_digest_binds_design_source_identity_and_reviewed_labels(sample, part):
    preview, selected = sample
    if part == "design":
        preview["design"]["groups"][1]["label"] = "Renamed"
    elif part == "metric":
        preview["design"]["metric"] = "f1"
    elif part == "source":
        preview["sources"][0]["label"] = "Renamed"
    elif part == "digest":
        preview["digest"] = "0" * 64
    else:
        preview["digest"] = None
    with pytest.raises(Problem, match="^COHORT_REVIEW_REQUIRED$"):
        cohort.compute(preview, selected)


def test_evidence_covers_all_assignments_and_includes_the_reviewed_preview(sample):
    preview, selected = sample
    original = cohort.compute(preview, selected)
    variant = deepcopy(preview)
    variant["design"]["axis"] = "fold"
    reseal(variant)
    observed = cohort.compute(variant, selected)
    assert observed["evidence"] != original["evidence"]
    assert {k: v for k, v in observed.items() if k != "evidence"} == {
        k: v for k, v in original.items() if k != "evidence"
    }
    positions = deepcopy(selected)
    positions[next(iter(selected))]["offset"] += 1
    changed = cohort.compute(preview, positions)
    assert changed["groups"] == original["groups"]
    assert changed["evidence"] != original["evidence"]


@pytest.mark.parametrize(
    "part",
    [
        "units",
        "unsorted",
        "duplicate",
        "extra",
        "wrong-type",
        "source-order",
        "missing",
        "more",
        "wrong-id",
        "extra-selected",
        "missing-selected",
        "no-selected",
        "no-endpoint",
    ],
)
def test_inconsistent_correspondence_is_rejected_even_if_the_outer_digest_matches(sample, part):
    preview, selected = sample
    if part == "units":
        preview["units"] = [False, 3]
    elif part == "unsorted":
        preview["units"].reverse()
    elif part == "duplicate":
        preview["units"].append(3)
    elif part == "extra":
        preview["units"].append(4)
    elif part == "wrong-type":
        preview["units"] = "0,3"
    elif part == "source-order":
        preview["sources"].reverse()
    elif part == "missing":
        preview["sources"].pop()
    elif part == "more":
        preview["sources"].append(preview["sources"][0])
    elif part == "wrong-id":
        preview["sources"][0]["id"] = preview["sources"][1]["id"]
    elif part == "extra-selected":
        selected["0" * 32] = None
    elif part == "missing-selected":
        selected.pop(next(iter(selected)))
    elif part == "no-selected":
        selected = None
    else:
        selected[next(iter(selected))] = None
    reseal(preview)
    with pytest.raises(Problem, match="^SERIES_CHANGED$"):
        cohort.compute(preview, selected)


@pytest.mark.parametrize(
    "key,bad",
    [
        ("segment", 0),
        ("segment", True),
        ("sha256", "0" * 63),
        ("sha256", "A" * 64),
        ("receipt", None),
        ("receipt", []),
        ("format", "json"),
        ("format", "jsonl"),
        ("label", "../input"),
        ("label", None),
        ("rows", False),
        ("rows", 0),
        ("rows", 8193),
        ("rows", 1.0),
        ("rows", 2),
        ("n", True),
        ("n", 0),
        ("n", -1),
        ("n", 2),
        ("first_step", False),
        ("last_step", MAX_STEP + 1),
        ("first_step", None),
        ("last_step", 3),
        ("path", "private-file"),
    ],
)
def test_bad_source_counts_segments_coordinates_or_labels(sample, key, bad):
    preview, selected = sample
    preview["sources"][0][key] = bad
    reseal(preview)
    with pytest.raises(Problem, match="^SERIES_CHANGED$"):
        cohort.compute(preview, selected)


@pytest.mark.parametrize(
    "key,bad",
    [
        ("split", "test"),
        ("segment", 0),
        ("segment", True),
        ("step", 1),
        ("step", 2.0),
        ("index", True),
        ("index", 0),
        ("index", 8193),
        ("line", True),
        ("line", 0),
        ("line", 3),
        ("offset", True),
        ("offset", -1),
        ("offset", 0),
        ("offset", 999999),
        ("offset", 1024 * 1024),
        ("length", False),
        ("length", 0),
        ("length", 1025),
        ("sha256", "a" * 65),
        ("sha256", None),
        ("path", "/private"),
        ("values", None),
        ("values", {}),
        ("values", {"loss": 1.0}),
        ("values", {"accuracy": None}),
        ("values", {"accuracy": True}),
        ("values", {"accuracy": 1}),
        ("values", {"accuracy": -1.0}),
        ("values", {"accuracy": math.nextafter(1.0, 2)}),
        ("values", {"accuracy": math.inf}),
        ("values", {"accuracy": math.nan}),
        ("values", {"accuracy": 0.2, "extra": 1}),
        ("values", {"accuracy": 0.2, "lr": 0.0}),
        ("values", {"accuracy": 0.2, "epoch": False}),
        ("values", {"accuracy": 0.2, "loss": -1.0}),
    ],
)
def test_only_bounded_numeric_parse_rows_from_the_requested_point_can_be_used(sample, key, bad):
    preview, selected = sample
    selected[next(iter(selected))][key] = bad
    with pytest.raises(Problem, match="^SERIES_CHANGED$"):
        cohort.compute(preview, selected)


def test_sparse_points_are_not_chosen_from_another_segment_or_a_nearby_step():
    preview, selected = prepare([{0: "NO_VALUE", 1: "NO_STEP"}, {0: "NO_SPLIT", 1: 0.0}])
    result = cohort.compute(preview, selected)
    assert [row["status"] for row in result["cells"]] == ["NO_VALUE", "NO_STEP", "NO_SPLIT", "OK"]
    for i in range(3):
        damaged = deepcopy(preview)
        damaged["sources"][i]["n"] = 1 if i != 1 else 2
        if i == 1:
            damaged["sources"][i]["rows"] = 3  # 1, 2 and 3 cannot omit step 2.
        reseal(damaged)
        with pytest.raises(Problem, match="SERIES_CHANGED"):
            cohort.compute(damaged, selected)


def test_exact_restarted_first_step_and_plain_jsonl_byte_zero():
    preview, selected = prepare([{0: 0.5, 1: 0.5}, {0: 0.75, 1: 0.25}], step=0)
    source = preview["sources"][2]
    raw = b'{"step":0,"split":"val","segment":63,"accuracy":0.75}'
    (row,) = series_codec.parse(raw, "jsonl")
    item = dict(source, size=len(raw), sha256=hashlib.sha256(raw).hexdigest())
    source.update(
        sha256=item["sha256"], receipt=series.receipt(item, series_codec.summarize([row]))
    )
    selected[source["id"]] = row
    reseal(preview)
    cell = cohort.compute(preview, selected)["cells"][2]
    assert cell["line"] == 1 and cell["offset"] == 0 and cell["length"] == len(raw)


def test_a_slice_must_fit_before_and_after_the_physical_point(sample):
    preview, selected = sample
    source = preview["sources"][0]
    source.update(rows=8192, first_step=2, last_step=8193)
    reseal(preview)
    with pytest.raises(Problem, match="SERIES_CHANGED"):
        cohort.compute(preview, selected)


def test_unrecognized_preview_fields_do_not_grant_a_different_selection(sample):
    preview, selected = sample
    for malformed in (None, [], {}, dict(preview, project="private"), dict(preview, format="bad")):
        with pytest.raises(Problem, match="^INVALID_REQUEST$"):
            cohort.compute(malformed, selected)


@pytest.mark.parametrize(
    "step,status,line,value",
    [
        (0, "NO_STEP", None, None),
        (1, "NO_VALUE", 2, None),
        (2, "NO_STEP", None, None),
        (3, "OK", 4, 0.5),
        (4, "NO_STEP", None, None),
        (5, "OK", 6, 0.125),
        (6, "NO_STEP", None, None),
    ],
)
def test_inside_outside_and_between_observed_steps(step, status, line, value):
    preview, selected = prepare([{0: 0, 1: 0}, {0: 0, 1: 0}], step=step)
    source = preview["sources"][0]
    raw = (
        b"step,segment,split,accuracy,epoch\r\n"
        b"1,63,val,,0\r\n"
        b"2,63,train,0.25,0\r\n"
        b"3,63,val,0.5,1\r\n"
        b"4,63,test,0.75,1\r\n"
        b"5,63,val,0.125,2\r\n"
    )
    rows = series_codec.parse(raw, "csv")
    point = next((r for r in rows if r["split"] == "val" and r["step"] == step), None)
    selected[source["id"]] = point
    item = dict(source, size=len(raw), sha256=hashlib.sha256(raw).hexdigest())
    source.update(
        rows=3,
        n=2,
        first_step=1,
        last_step=5,
        sha256=item["sha256"],
        receipt=series.receipt(item, series_codec.summarize(rows)),
    )
    reseal(preview)
    result = cohort.compute(preview, selected)
    assert result["common"] == ([0, 1] if status == "OK" else [1])
    cell = result["cells"][0]
    assert (cell["status"], cell["line"], cell["value"]) == (status, line, value)
    if line is not None:
        start = cell["offset"]
        assert raw[start : start + cell["length"]] == raw.splitlines(True)[line - 1]


def test_last_permitted_csv_row_includes_a_separate_header_line():
    last = series_codec.MAX_ROWS - 1
    preview, selected = prepare([{0: 0}, {0: 0}], step=last)
    source = preview["sources"][0]
    raw = b"step,segment,split,accuracy\n" + b"".join(
        f"{i},63,val,0.5\n".encode() for i in range(last + 1)
    )
    rows = series_codec.parse(raw, "csv")
    selected[source["id"]] = rows[-1]
    item = dict(source, size=len(raw), sha256=hashlib.sha256(raw).hexdigest())
    source.update(
        rows=len(rows),
        n=len(rows),
        first_step=0,
        last_step=last,
        sha256=item["sha256"],
        receipt=series.receipt(item, series_codec.summarize(rows)),
    )
    reseal(preview)
    cell = cohort.compute(preview, selected)["cells"][0]
    assert cell["line"] == series_codec.MAX_ROWS + 1
    assert cell["offset"] + cell["length"] == len(raw)
