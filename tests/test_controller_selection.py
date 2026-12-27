"""Validate original row choices and paired test descriptions on local synthetic bytes."""

from __future__ import annotations

import hashlib
import math
import statistics
import sys
from copy import deepcopy
from itertools import product
from typing import Any

import pytest

from labmoor.controller import selection, series, series_codec
from labmoor.private import Problem, Record, digest, encode

MAX = 2**53 - 1
LARGE = sys.float_info.max
TINY = math.ulp(0.0)
Curve = dict[int, float | None]
Run = tuple[Curve, Curve]
Inputs = tuple[Record, dict[str, selection.Pair]]


def _parse(raw: bytes, fmt: str, member: Record, spec: Record) -> tuple[Record, selection.Pair]:
    parsed = series_codec.parse(raw, fmt)
    segment = member["segment"]
    item = dict(
        id=member["id"],
        label="合成记录",
        format=fmt,
        size=len(raw),
        sha256=hashlib.sha256(raw).hexdigest(),
    )
    val = [p for p in parsed if p["segment"] == segment and p["split"] == "val"]
    test = [p for p in parsed if p["segment"] == segment and p["split"] == "test"]
    source = dict(
        item,
        receipt=series.receipt(item, series_codec.summarize(parsed)),
        segment=segment,
        rows=len(val),
        n=sum(spec["select"] in p["values"] for p in val),
        first_step=val[0]["step"] if val else None,
        last_step=val[-1]["step"] if val else None,
    )
    del source["size"]
    physical = raw.splitlines(True)
    for point in parsed:
        start = point["offset"]
        line = raw[start : start + point["length"]]
        assert line == physical[point["line"] - 1]
        assert hashlib.sha256(line).hexdigest() == point["sha256"]
    return source, (
        {p["step"]: p for p in val if p["step"] in spec["steps"]},
        {p["step"]: p for p in test if p["step"] in spec["steps"]},
    )


def _prepare(
    matrix: list[dict[int, Run]],
    *,
    steps: tuple[int, ...] = (0, 2, 4),
    axis: str = "seed",
    select: str = "loss",
    measure: str = "accuracy",
) -> Inputs:
    groups: list[Record] = []
    spec: Record = dict(axis=axis, select=select, measure=measure, steps=list(steps), groups=groups)
    sources: list[Record] = []
    selected: dict[str, selection.Pair] = {}
    for i, units in enumerate(matrix):
        members: list[Record] = []
        groups.append(dict(label=f"模型 M{i}", members=members))
        for unit, (val, test) in units.items():
            serial = len(sources) + 1
            segment = 63 if serial % 2 else 0
            member: Record = dict(id=f"{1000 - serial:032x}", segment=segment, unit=unit)
            members.append(member)
            rows: list[Record] = []
            if segment:
                rows.append(dict(segment=0, split="val", step=steps[0], loss=0.0))
            rows.append(dict(segment=segment, split="train", step=0, samples=serial))
            for step in sorted(val.keys() | test.keys()):
                for split, metric, curve in (("test", measure, test), ("val", select, val)):
                    if step in curve:
                        rows.append(
                            dict(
                                segment=segment,
                                split=split,
                                step=step,
                                samples=serial**5,
                                **{metric: curve[step]},
                            )
                        )
            if serial % 2:
                fmt = "csv"
                columns = ("step", "segment", "split", "samples", "loss", "accuracy", "uar", "f1")
                lines = [",".join(columns)]
                for row in rows:
                    lines.append(
                        ",".join(str(row[k]) if row.get(k) is not None else "" for k in columns)
                    )
                raw = "\r\n".join(lines).encode()
            else:
                fmt = "jsonl"
                raw = b"\n".join(map(encode, rows)) + b"\n"
            source, pair = _parse(raw, fmt, member, spec)
            sources.append(source)
            selected[member["id"]] = pair
    preview: Record = dict(
        format="local-selection-1",
        design=spec,
        units=sorted({u for g in matrix for u in g}),
        sources=sources,
    )
    return dict(preview, digest=digest(preview)), selected


def _seal(preview: Record) -> None:
    preview["digest"] = digest({k: v for k, v in preview.items() if k != "digest"})


def _result(inputs: Inputs) -> Record:
    preview, selected = inputs
    before = deepcopy(inputs)
    result = selection.compute(preview, selected)
    assert before == inputs
    assert set(result) == {
        "selection_direction",
        "direction",
        "verdict",
        "common",
        "excluded",
        "cells",
        "groups",
        "evidence",
    }
    body = {k: v for k, v in result.items() if k != "evidence"}
    assert result["evidence"] == digest(dict(preview=preview, result=body))
    assert len(encode(dict(preview=preview, result=result))) <= 120 * 1024
    return result


def _sample() -> Inputs:
    run: Run = ({0: 0.75, 2: 0.5, 4: 0.25}, {0: 0.2, 2: 0.3, 4: 0.8})
    return _prepare([{7: run, 0: run}, {0: run, 7: run}])


def test_complete_validation_precedes_any_test_and_fully_traces_absences() -> None:
    first: dict[int, Run] = {
        7: ({0: 0.2, 2: 0.3, 3: 0.0, 4: 0.2}, {0: 0.5, 2: 0.9812345, 4: 1.0}),
        2: ({0: 0.9, 2: 0.6, 4: 0.2}, {4: 0.75}),
        9: ({0: 0.5, 4: 0.3}, {4: 0.9}),
        11: ({0: 0.1, 2: None, 4: 0.2}, {0: 0.3}),
        10: ({0: 0.4, 2: 0.2, 4: 0.9}, {0: 1.0, 3: 1.0, 4: 1.0}),
        5: ({0: 0.4, 2: 0.2, 4: 0.4}, {0: 1.0, 2: None, 4: 1.0}),
    }
    second: dict[int, Run] = {
        2: ({0: 0.05, 2: 0.6, 4: 0.2}, {0: 0.25, 2: 0.99}),
        7: ({0: 0.7, 2: 0.4, 4: 0.4}, {2: 0.75, 4: 0.9}),
        12: ({}, {0: 0.4, 2: 0.6, 4: 0.9}),
    }
    preview, selected = _prepare([first, second])
    result = _result((preview, selected))
    assert selection.FORMAT == preview["format"]
    assert selection.design(preview["design"]) == [f"{j:032x}" for j in range(999, 990, -1)]
    assert result["common"] == [2, 7] and result["excluded"] == [5, 9, 10, 11, 12]
    assert result["verdict"] == "DESCRIPTIVE"
    assert result["selection_direction"] == "minimize" and result["direction"] == "maximize"
    cells = result["cells"]
    assert [(c["group"], c["unit"]) for c in cells] == list(product(range(2), preview["units"]))
    assert [(c["chosen"], c["tied"], c["status"]) for c in cells[:7]] == [
        (4, 1, "OK"),
        (2, 1, "NO_TEST_VALUE"),
        (0, 2, "OK"),
        (None, 0, "INCOMPLETE_VAL"),
        (2, 1, "NO_TEST_STEP"),
        (None, 0, "INCOMPLETE_VAL"),
        (None, 0, "NO_MEMBER"),
    ]
    assert [c["chosen"] for c in cells[7:]] == [0, None, 2, None, None, None, None]
    assert cells[9]["tied"] == 2 and cells[9]["test"]["value"] == 0.75
    assert cells[6]["id"] is None and cells[6]["checks"] == []
    assert cells[-1]["status"] == "INCOMPLETE_VAL"
    assert [p["status"] for p in cells[-1]["checks"]] == ["NO_STEP"] * 3
    assert cells[3]["checks"][1]["status"] == "NO_STEP"
    assert cells[5]["checks"][1]["status"] == "NO_VALUE"
    for cell in cells:
        if cell["chosen"] is None:
            assert cell["test"] is None and cell["tied"] == 0
        if cell["id"] is None:
            continue
        val, test = selected[cell["id"]]
        assert [r["step"] for r in cell["checks"]] == [0, 2, 4]
        reads = [(p, val, "loss") for p in cell["checks"]]
        if cell["test"] is not None:
            reads.append((cell["test"], test, "accuracy"))
        for reading, points, metric in reads:
            point = points.get(reading["step"])
            value = point["values"].get(metric) if point else None
            reason = "NO_STEP" if point is None else "NO_VALUE" if value is None else "OK"
            coords = {
                k: point[k] if point else None for k in ("line", "offset", "length", "sha256")
            }
            assert reading == dict(step=reading["step"], status=reason, value=value, **coords)
    assert b"0.9812345" not in encode(result) and b"samples" not in encode(result)
    assert result["groups"][1] == dict(
        group=1,
        n=2,
        available=2,
        mean=0.5,
        stdev=statistics.stdev([0.25, 0.75]),
        delta_mean=-0.125,
        delta_stdev=statistics.stdev([-0.5, 0.25]),
        wins=1,
        losses=1,
        ties=0,
        rank=None,
    )
    reversed_rows = {
        key: (dict(reversed(v.items())), dict(reversed(t.items())))
        for key, (v, t) in reversed(selected.items())
    }
    assert result == selection.compute(preview, reversed_rows)


@pytest.mark.parametrize("select", ["loss", "accuracy", "f1", "uar"])
@pytest.mark.parametrize("measure", ["loss", "accuracy", "f1", "uar"])
def test_choice_is_exact_and_direction_of_paired_statistics_depends_on_test_metric(
    select: str, measure: str
) -> None:
    above = math.nextafter(0.5, 1.0)

    def run(value: float) -> Run:
        return ({0: 0.5, 2: above, 4: above}, {0: value, 2: value, 4: 1.0})

    rows = [
        {3: run(0.75), 1: run(0.25), 2: run(0.5), 99: run(1.0)},
        {1: run(0.5), 2: run(0.75), 3: run(0.75), 99: run(0.0)},
        {1: run(0.25), 2: run(0.5), 3: run(0.75)},
    ]
    result = _result(_prepare(rows, axis="fold", select=select, measure=measure))
    assert result["common"] == [1, 2, 3] and result["excluded"] == [99]
    expected = (0, 1) if select == "loss" else (2, 2)
    assert {(c["chosen"], c["tied"]) for c in result["cells"] if c["id"]} == {expected}
    assert result["selection_direction"] == ("minimize" if select == "loss" else "maximize")
    assert result["direction"] == ("minimize" if measure == "loss" else "maximize")
    base, candidate, same = result["groups"]
    assert (base["available"], candidate["available"], same["available"]) == (4, 4, 3)
    assert all(g["rank"] is None and g["n"] == 3 for g in result["groups"])
    assert base["mean"] == 0.5 and base["stdev"] == 0.25 and base["delta_mean"] is None
    assert candidate["delta_mean"] == 1 / 6
    assert candidate["delta_stdev"] == statistics.stdev([0.25, 0.25, 0.0])
    assert (candidate["wins"], candidate["ties"], candidate["losses"]) == (
        (0, 1, 2) if measure == "loss" else (2, 1, 0)
    )
    assert same["ties"] == 3 and same["delta_mean"] == same["delta_stdev"] == 0


def test_unselected_test_numbers_are_neither_a_choice_input_nor_disclosed() -> None:
    preview, selected = _sample()
    original = _result((preview, selected))
    val, test = next(iter(selected.values()))
    test[0]["values"]["accuracy"] = 0.9932455
    test.pop(2)
    assert selection.compute(preview, selected) == original
    chosen = test.pop(4)
    unavailable = selection.compute(preview, selected)
    a, b = [
        next(c for c in result["cells"] if c["id"] == preview["sources"][0]["id"])
        for result in (original, unavailable)
    ]
    assert a["checks"] == b["checks"] and a["chosen"] == b["chosen"] == 4
    assert b["status"] == "NO_TEST_STEP" and b["test"]["step"] == 4
    assert b"0.9932455" not in encode(unavailable)
    assert unavailable["verdict"] == "INSUFFICIENT" and unavailable["common"] == [0]
    assert unavailable["evidence"] != original["evidence"]
    test[4] = chosen
    val[0]["sha256"] = "0" * 64
    different = selection.compute(preview, selected)
    assert (
        different["groups"] == original["groups"] and different["evidence"] != original["evidence"]
    )


def test_exhaustive_three_step_absences_ties_and_completeness() -> None:
    # Each split can omit a row (-1), omit its metric (None), or record one of two scores.
    steps = (0, 2, 4)
    baseline: Run = ({0: 0.2, 2: 0.3, 4: 0.4}, {0: 0.5})
    for pattern in product((-1.0, None, 0.25, 0.75), repeat=6):
        a, b = pattern[:3], pattern[3:]
        val: Curve = {k: v for k, v in zip(steps, a, strict=True) if v != -1.0}
        test: Curve = {k: v for k, v in zip(steps, b, strict=True) if v != -1.0}
        val.update({1: 0.0, 3: 0.0, 5: 0.0})
        test[1] = 1.0
        preview, selected = _prepare([{0: (val, test)}, {0: baseline}])
        result = selection.compute(preview, selected)
        cell = result["cells"][0]
        assert result["verdict"] == "INSUFFICIENT"
        assert all(
            g["mean"] is g["stdev"] is g["rank"] is None
            and g["wins"] == g["losses"] == g["ties"] == 0
            for g in result["groups"]
        )
        if None in a or -1.0 in a:
            assert cell["status"] == "INCOMPLETE_VAL" and cell["chosen"] is cell["test"] is None
            assert cell["tied"] == 0
        else:
            best = 0.25 if 0.25 in a else 0.75
            k = a.index(best)
            assert cell["chosen"] == steps[k] and cell["tied"] == a.count(best)
            assert cell["status"] == {None: "NO_TEST_VALUE", -1.0: "NO_TEST_STEP"}.get(b[k], "OK")
            assert cell["test"]["value"] == (None if b[k] == -1.0 else b[k])
        assert result["common"] == ([0] if cell["status"] == "OK" else [])


def _losses(left: list[float], right: list[float]) -> list[Record]:
    def make(row: list[float]) -> dict[int, Run]:
        return {i: ({0: 1.0, MAX: 0.0}, {0: 0.0, MAX: v}) for i, v in enumerate(row)}

    result = _result(_prepare([make(left), make(right)], steps=(0, MAX), measure="loss"))
    groups: list[Record] = result["groups"]
    return groups


def test_exact_pairing_with_extreme_binary64_values() -> None:
    huge = 2.0**900
    first, second = _losses([huge, 1.0, 0.0], [0.0, huge, 1.25])
    assert first["mean"] == second["mean"] and second["delta_mean"] == 1 / 12
    assert second["delta_stdev"] == huge
    first, second = _losses([LARGE, LARGE], [0.0, LARGE])
    assert first["mean"] == LARGE and first["stdev"] == 0
    assert second["delta_mean"] == -LARGE / 2
    first, second = _losses([TINY, 3 * TINY], [3 * TINY, TINY])
    assert first["mean"] == second["mean"] == 2 * TINY
    assert second["stdev"] == TINY and second["delta_stdev"] == 3 * TINY


@pytest.mark.parametrize(
    "left,right",
    [
        ([LARGE, 0.0], [0.0, LARGE]),
        ([TINY, 0.0], [0.0, 0.0]),
        ([1.0, TINY], [1.0, 0.0]),
        ([TINY] * 4 + [2 * TINY], [0.0] * 5),
    ],
)
def test_unrepresentable_means_or_spreads_stop_analysis(
    left: list[float], right: list[float]
) -> None:
    with pytest.raises(Problem, match="^COHORT_RANGE$"):
        _losses(left, right)


def test_maximal_sparse_table_long_labels_and_all_candidate_steps_fit_budget() -> None:
    units = [*range(11), 999999]
    steps = tuple(range(MAX - 7, MAX + 1))
    run: Run = (dict.fromkeys(steps, LARGE), dict.fromkeys(steps, LARGE))
    matrix = [{units[(i * 4 + j) % 12]: run for j in range(4)} for i in range(6)]
    preview, selected = _prepare(matrix, steps=steps, measure="loss")
    for i, group in enumerate(preview["design"]["groups"]):
        group["label"] = "组" * 47 + str(i)
    for source in preview["sources"]:
        source["label"] = "数" * 48
    _seal(preview)
    result = _result((preview, selected))
    assert len(result["cells"]) == 72 and len(result["groups"]) == 6
    assert sum(c["tied"] == 8 and c["chosen"] == steps[0] for c in result["cells"]) == 24
    assert not result["common"] and result["excluded"] == units
    assert len(encode(dict(ok=True, preview=preview, result=result))) < 120 * 1024


def _reject(preview: Any, selected: Any, code: str = "SERIES_CHANGED") -> None:
    with pytest.raises(Problem) as error:
        selection.compute(preview, selected)
    assert error.value.code == str(error.value) == code


def test_only_closed_assignments_are_accepted_without_reordering_or_normalization() -> None:
    spec = _sample()[0]["design"]
    before = deepcopy(spec)
    assert selection.design(spec) == [f"{i:032x}" for i in range(999, 995, -1)]
    assert before == spec
    bad: object
    for bad in (None, [], "private", 1, True, {}, dict(spec, split="test")):
        with pytest.raises(Problem, match="^INVALID_REQUEST$"):
            selection.design(bad)
    group = spec["groups"][0]
    for obj in (spec, group, group["members"][0]):
        for key in list(obj):
            original = obj.pop(key)
            with pytest.raises(Problem, match="^INVALID_REQUEST$"):
                selection.design(spec)
            obj[key] = original
        obj["file"] = "C:\\private\\input"
        with pytest.raises(Problem, match="^INVALID_REQUEST$"):
            selection.design(spec)
        del obj["file"]


@pytest.mark.parametrize(
    "field,bad",
    [
        ("axis", "run"),
        ("axis", True),
        ("measure", "samples"),
        ("measure", []),
        ("select", "test"),
        ("select", None),
        ("steps", None),
        ("steps", ()),
        ("steps", [0]),
        ("steps", list(range(9))),
        ("steps", [0, 0]),
        ("steps", [1, 0]),
        ("steps", [0, 1, 3, 2]),
        ("steps", [-1, 0]),
        ("steps", [0, MAX + 1]),
        ("steps", [False, 2]),
        ("steps", [0, True]),
        ("steps", [0, 2.0]),
        ("steps", [0, math.inf]),
        ("steps", [0, math.nan]),
        ("steps", [0, None]),
        ("steps", [0, "1"]),
        ("groups", []),
        ("label", "private key"),
        ("label", "模型 m1"),
        ("label", "x" * 49),
        ("id", f"{998:032x}"),
        ("id", "../other"),
        ("segment", 64),
        ("segment", False),
        ("unit", 0),
        ("unit", True),
        ("unit", 1.0),
        ("unit", 1000000),
    ],
)
def test_reject_invalid_steps_names_duplicates_and_unknown_metrics(field: str, bad: Any) -> None:
    spec = _sample()[0]["design"]
    group = spec["groups"][0]
    target = spec if field in spec else group if field in group else group["members"][0]
    target[field] = bad
    with pytest.raises(Problem, match="^INVALID_REQUEST$"):
        selection.design(spec)


@pytest.mark.parametrize("sizes", [(1,), (1,) * 7, (13, 1), (12, 12, 1), (5,) * 5])
def test_design_bounds_groups_total_and_unit_union(sizes: tuple[int, ...]) -> None:
    template = _sample()[0]["design"]

    def declaration(widths: tuple[int, ...], disjoint: bool = False) -> Record:
        groups = []
        for i, count in enumerate(widths):
            members = [
                dict(id=f"{100 * i + j:032x}", segment=0, unit=(100 * i if disjoint else 0) + j)
                for j in range(count)
            ]
            groups.append(dict(label=f"G{i}", members=members))
        return dict(template, groups=groups)

    with pytest.raises(Problem, match="^INVALID_REQUEST$"):
        selection.design(declaration(sizes))
    with pytest.raises(Problem, match="^INVALID_REQUEST$"):
        selection.design(declaration((12, 1), True))


def test_reviewed_digest_binds_all_source_and_design_descriptions() -> None:
    preview, selected = _sample()
    for malformed in (
        None,
        {},
        dict(preview, format="local-cohort-1"),
        dict(preview, path="private"),
    ):
        _reject(malformed, selected, "INVALID_REQUEST")
    for overlay in (dict(digest=None), dict(digest="0" * 64)):
        _reject(dict(preview, **overlay), selected, "SELECTION_REVIEW_REQUIRED")
    for key, value in (
        ("steps", [0, 4]),
        ("select", "accuracy"),
        ("measure", "loss"),
        ("axis", "fold"),
    ):
        _reject(
            dict(preview, design=dict(preview["design"], **{key: value})),
            selected,
            "SELECTION_REVIEW_REQUIRED",
        )
    first = selection.compute(preview, selected)
    preview["sources"][0]["label"] = "另一标签"
    _reject(preview, selected, "SELECTION_REVIEW_REQUIRED")
    _seal(preview)
    after = selection.compute(preview, selected)
    assert first["cells"] == after["cells"] and first["evidence"] != after["evidence"]


def test_consistent_member_source_and_step_sets_are_required_even_after_resealing() -> None:
    preview, selected = _sample()
    sources = preview["sources"]
    for altered in (
        dict(units=[7, 0]),
        dict(units=[False, 7]),
        dict(units=[0, 7, 7]),
        dict(sources=sources[:-1]),
        dict(sources=list(reversed(sources))),
    ):
        bad = dict(preview, **altered)
        _seal(bad)
        _reject(bad, selected)
    key = next(iter(selected))
    val, test = selected[key]
    broken: object
    for broken in (None, [], {}, dict(selected, extra=({}, {}))):
        _reject(preview, broken)
    pair: object
    for pair in (
        None,
        {},
        (),
        (val,),
        (val, test, {}),
        [val, test],
        (val, []),
        (test, val),
        ({0: None}, test),
        ({False: val[0]}, test),
        (val, {0.0: test[0]}),
        (val, {3: test[2]}),
        (val, {0: test[2]}),
        ({2: val[2]}, test),
    ):
        _reject(preview, {**selected, key: pair})
    sources[0]["sha256"] = sources[1]["sha256"]
    _seal(preview)
    _reject(preview, selected)


@pytest.mark.parametrize(
    "field,bad",
    [
        ("id", "0" * 32),
        ("sha256", "z" * 64),
        ("receipt", False),
        ("label", "../file"),
        ("path", "private"),
        ("format", "jsonl"),
        ("segment", 0),
        ("segment", True),
        ("rows", 0),
        ("rows", 4),
        ("rows", 8193),
        ("n", True),
        ("n", 1),
        ("n", 4),
        ("first_step", False),
        ("last_step", 5),
    ],
)
def test_source_counts_and_physical_capacity_conflicts(field: str, bad: Any) -> None:
    preview, selected = _sample()
    preview["sources"][0][field] = bad
    _seal(preview)
    _reject(preview, selected)


@pytest.mark.parametrize("split", [0, 1])
@pytest.mark.parametrize(
    "field,bad",
    [
        ("step", 1),
        ("step", False),
        ("step", 0.0),
        ("split", "train"),
        ("segment", 1),
        ("segment", True),
        ("index", False),
        ("index", 8193),
        ("line", 0),
        ("offset", True),
        ("offset", 1024**2),
        ("length", False),
        ("length", 1025),
        ("sha256", "A" * 64),
        ("path", "private"),
        ("values", None),
        ("values", {}),
        ("values", {"loss": True}),
        ("values", {"loss": 1}),
        ("values", {"loss": math.inf}),
        ("values", {"accuracy": math.nan}),
        ("values", {"loss": -1.0}),
        ("values", {"uar": math.nextafter(1.0, 2.0)}),
        ("values", {"accuracy": 0.5, "extra": 1}),
        ("values", {"loss": 0.2, "samples": 1.0}),
    ],
)
def test_all_supplied_rows_retain_the_exact_parse_contract(
    split: int, field: str, bad: Any
) -> None:
    preview, selected = _sample()
    point = next(iter(selected.values()))[split][0]
    point[field] = bad
    _reject(preview, selected)


@pytest.mark.parametrize("fault", ["duplicate", "gap", "overlap", "order", "samples", "absent"])
def test_row_placement_and_monotonicity_even_with_interleaved_splits(fault: str) -> None:
    preview, selected = _sample()
    val, test = next(iter(selected.values()))
    if fault == "duplicate":
        for key in ("index", "line", "offset", "length"):
            test[0][key] = val[0][key]
    elif fault in ("gap", "overlap"):
        val[2]["offset"] += 1 if fault == "gap" else -1
    elif fault == "order":
        for key in ("index", "line", "offset", "length"):
            test[0][key], test[2][key] = test[2][key], test[0][key]
    elif fault == "samples":
        val[0]["values"]["samples"] = 999999
    else:
        val.pop(2)
        preview["sources"][0].update(rows=5)
        _seal(preview)
    _reject(preview, selected)


def test_full_file_tail_and_first_jsonl_byte_are_valid_test_provenance() -> None:
    preview, selected = _sample()
    spec = preview["design"]
    csv = b"step,segment,split,loss,accuracy\r\n" + b"".join(
        f"{i},63,val,{int(i != 4)},\r\n".encode() for i in range(series_codec.MAX_ROWS - 1)
    )
    csv += b"4,63,test,,0.75"
    jsonl = (
        b'{"step":0,"split":"test","accuracy":0.5}\n'
        b'{"step":0,"split":"val","loss":0.1}\n'
        b'{"step":2,"split":"val","loss":0.2}\n'
        b'{"step":4,"split":"val","loss":0.3}'
    )
    for i, (raw, fmt) in enumerate(((csv, "csv"), (jsonl, "jsonl"))):
        member = spec["groups"][0]["members"][i]
        preview["sources"][i], selected[member["id"]] = _parse(raw, fmt, member, spec)
    _seal(preview)
    cells = _result((preview, selected))["cells"]
    head, tail = cells[0]["test"], cells[1]["test"]
    assert head["line"] == 1 and head["offset"] == 0 and head["step"] == 0
    assert (
        tail["line"] == 8193 and tail["offset"] + tail["length"] == len(csv) and tail["step"] == 4
    )
