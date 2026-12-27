"""In-memory conversions from the canonical saved CSV, independent of both stores."""

from __future__ import annotations

import hashlib
import json
import sqlite3
from copy import deepcopy
from pathlib import Path
from unittest.mock import patch

import pytest

from labmoor.controller import series_codec
from labmoor.private import Problem, Record, digest, encode
from labmoor.research import report_series as relay
from labmoor.research import reporting, telemetry

V1, V2, V3 = reporting.SCHEMA, reporting.MIXED_SCHEMA, reporting.COMPARISON_SCHEMA
FORMAT = "research-report-series-1"
OUTPUT, INDEX = "measurements.jsonl", "provenance.json"
Snapshot = tuple[Record, bytes]


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _snapshot(*sources: Record | bytes | None, schema: str = V1) -> Snapshot:
    """Generate the relevant restored fields with the actual telemetry and table writers."""
    contexts: list[Record] = []
    items = []
    common = dict(runner_version="research-3.1", runner_sha256=digest(1))
    for i, source in enumerate(sources, 1):
        metric = None
        original = None
        if source is not None:
            raw = source if isinstance(source, bytes) else encode(source)
            original = telemetry.metric(raw, csv=isinstance(source, bytes))
            assert original is not None
            metric = dict(original, sha256=_sha(raw), file_index=3)
            metric["history_rows"] = len(metric.pop("history"))
        contexts.append(dict(metrics=original))
        item: Record = dict(
            index=i,
            run=f"00000000-0000-4000-8000-{i:012d}",
            attempt=f"00000000-0000-4000-8000-{i + 4:012d}",
            snapshot=digest(["snapshot", i]),
            environment_sha256=None if schema == V1 else digest(["env", i]),
            metrics=metric,
            files=[dict(name="PRIVATE_location")],
            resources=[dict(identity="PRIVATE_identifier")],
        )
        if schema != V1:
            item.update(runner_version=f"research-3.{i}", runner_sha256=digest(i))
        items.append(item)
    table, count = reporting.series(contexts)
    doc: Record = dict(
        schema=schema,
        experiments=items,
        csv=dict(rows=count, bytes=len(table), sha256=_sha(table), file=reporting.CSV_NAME),
    )
    if schema == V1:
        doc.update(common)
    return doc, table


def _identity(report: Record, experiment: int = 1) -> Record:
    return dict(report=_sha(encode(report) + b"\n"), experiment=experiment)


def _args(doc: Record, experiment: int = 1, /, *, axis: str = "step", **columns: str) -> Record:
    return dict(
        _identity(doc, experiment),
        axis=axis,
        allow_limited=False,
        columns=[dict(field=k, split=v) for k, v in columns.items()],
    )


def _error(snapshot: Snapshot, args: Record, code: str) -> None:
    with pytest.raises(Problem) as exc:
        relay.convert(*snapshot, args)
    error = exc.value
    assert error.code == str(error) == code
    assert error.status == (2 if code == "INVALID_REQUEST" or code.startswith("SERIES_") else 3)
    assert error.__cause__ is error.__context__ is None


@pytest.mark.parametrize("schema", [V1, V2, V3])
def test_wide_rows_replay_exact_offsets_and_only_selected_evidence(schema: str) -> None:
    elsewhere = dict(loss=56789, history=[dict(step=1, loss=56789)])
    source = dict(
        loss=98765,
        history=[
            dict(
                step=1.0,
                split="train",
                loss=1 / 3,
                learning_rate=1e-5,
                val_accuracy=0.75,
                test_loss=0.125,
                seed=54321,
                note="PRIVATE_note",
            ),
            dict(iteration=12, stage="test"),
            dict(step=2, loss=0.5, part="train"),
        ],
    )
    doc, table = _snapshot(elsewhere, source, elsewhere, schema=schema)
    ident = _identity(doc, 2)
    args = _args(doc, 2, test_loss="test", val_accuracy="val", loss="train", learning_rate="train")
    before = deepcopy((doc, args))
    with (
        patch.object(reporting, "restore", side_effect=AssertionError),
        patch.object(sqlite3, "connect", side_effect=AssertionError),
        patch.object(Path, "open", side_effect=AssertionError),
        patch("builtins.open", side_effect=AssertionError),
    ):
        catalog = relay.catalog(doc, table, ident)
        preview, files = relay.convert(doc, table, args)
        assert relay.convert(doc, table, args) == (preview, files)
    assert (doc, args) == before
    choices = ["train", "val", "test", "recorded"]
    assert catalog == dict(
        format=FORMAT,
        **ident,
        rows=3,
        limited=False,
        warnings=[],
        axes=["step", "iteration"],
        fields=[
            dict(field="learning_rate", metric="lr", splits=choices, n=1),
            dict(field="loss", metric="loss", splits=choices, n=2),
            dict(field="test_loss", metric="loss", splits=["test"], n=1),
            dict(field="val_accuracy", metric="accuracy", splits=["val"], n=1),
        ],
    )
    raw = (
        b'{"loss":0.3333333333333333,"lr":1e-05,"split":"train","step":1}'
        b"\n"
        b'{"accuracy":0.75,"split":"val","step":1}'
        b"\n"
        b'{"loss":0.125,"split":"test","step":1}'
        b"\n"
        b'{"loss":0.5,"split":"train","step":2}'
        b"\n"
    )
    assert files.keys() == {OUTPUT, INDEX} and files[OUTPUT] == raw
    summary = series_codec.summarize(series_codec.parse(raw, "jsonl"))
    assert summary["rows"] == 4
    assert summary["groups"][1]["metrics"]["lr"]["missing"] == 1
    expected = dict(
        format=FORMAT,
        **ident,
        axis="step",
        columns=[
            dict(col, metric=metric)
            for col, metric in zip(args["columns"], ("loss", "accuracy", "loss", "lr"), strict=True)
        ],
        limited=False,
        warnings=[],
        source_rows=3,
        used_rows=2,
        skipped_rows=1,
        summary=summary,
        output=dict(file=OUTPUT, bytes=len(raw), sha256=_sha(raw)),
    )
    csv = table.splitlines(keepends=True)
    lines = []
    for i, output in enumerate(raw.splitlines(keepends=True), 1):
        number = 4 if i <= 3 else 6
        row = csv[number - 1]
        assert row.startswith(b"2,history,") and row.endswith(b"\r\n")
        lines.append(
            dict(
                line=i,
                sha256=_sha(output),
                history_row=number - 3,
                csv_line=number,
                offset=len(b"".join(csv[: number - 1])),
                length=len(row),
                csv_sha256=_sha(row),
            )
        )
    item = doc["experiments"][1]
    expected_source = dict(
        schema=schema,
        run=item["run"],
        attempt=item["attempt"],
        snapshot=item["snapshot"],
        environment_sha256=item["environment_sha256"],
        runner_version="research-3.1" if schema == V1 else "research-3.2",
        runner_sha256=digest(1 if schema == V1 else 2),
        csv_sha256=_sha(table),
        metrics_sha256=_sha(encode(source)),
        file_index=3,
    )
    index = encode(dict(expected, source=expected_source, lines=lines))
    assert files[INDEX] == index and b"PRIVATE" not in index
    expected["index"] = dict(file=INDEX, bytes=len(index), sha256=_sha(index))
    assert preview == dict(expected, digest=digest(expected))
    args["columns"].reverse()
    other, second = relay.convert(doc, table, args)
    assert other["columns"] == list(reversed(preview["columns"]))
    assert second[OUTPUT] == raw and second[INDEX] != index and other["digest"] != preview["digest"]


@pytest.mark.parametrize(
    "source,rows,axes,warnings",
    [
        (None, 0, [], []),
        (dict(loss=1, step=1, confusion=[]), 0, [], ["INVALID_MATRIX"]),
        (dict(history=[dict(precision=0.5, epoch=3)]), 1, ["epoch"], []),
        (dict(history=[dict(stage="train")]), 1, [], []),
    ],
)
def test_empty_catalog_cannot_use_other_experiments_or_summary(
    source: Record | None, rows: int, axes: list[str], warnings: list[str]
) -> None:
    snapshot = _snapshot(source, dict(history=[dict(step=2, loss=3)]))
    args = _identity(snapshot[0])
    assert relay.catalog(*snapshot, args) == dict(
        format=FORMAT, **args, rows=rows, limited=False, warnings=warnings, axes=axes, fields=[]
    )
    _error(snapshot, _args(snapshot[0], loss="train"), "REPORT_NO_DATA")
    _error(snapshot, _args(snapshot[0], 3, loss="train"), "UNKNOWN_EXPERIMENT")


@pytest.mark.parametrize(
    "field,metric,split",
    [
        ("loss", "loss", "recorded"),
        ("accuracy", "accuracy", "test"),
        ("acc", "accuracy", "test"),
        ("f1", "f1", "recorded"),
        ("uar", "uar", "test"),
        ("lr", "lr", "test"),
        ("learning_rate", "lr", "recorded"),
        ("elapsed_seconds", "elapsed_s", "test"),
        ("samples", "samples", "test"),
        ("train_loss", "loss", "train"),
        ("train_accuracy", "accuracy", "train"),
        ("val_loss", "loss", "val"),
        ("validation_loss", "loss", "val"),
        ("val_accuracy", "accuracy", "val"),
        ("validation_accuracy", "accuracy", "val"),
        ("test_loss", "loss", "test"),
        ("test_accuracy", "accuracy", "test"),
    ],
)
def test_supported_vocabulary_and_original_integer_axis(
    field: str, metric: str, split: str
) -> None:
    row = dict(step=19, epoch=5.0, iteration=999_999_999_999_999, part="test", **{field: 1})
    doc, table = _snapshot(dict(history=[row]))
    catalog = relay.catalog(doc, table, _identity(doc))
    assert catalog["axes"] == ["step", "epoch", "iteration"]
    assert catalog["fields"][0]["field"] == field
    args = _args(doc, axis="iteration", **{field: split})
    _, files = relay.convert(doc, table, args)
    target = "test" if split == "recorded" else split
    assert json.loads(files[OUTPUT]) == dict(step=row["iteration"], split=target, **{metric: 1})


def test_recorded_split_is_per_row_and_order_is_independent_per_split() -> None:
    data = (
        b"epoch,split,part,loss,precision\r\n"
        b"0,valid,validation,1,\r\n1.0,train,,2,\r\n-1,,,,0.25\r\n"
        b"1,validation,,3,\r\n0,,test,4,\r\n"
    )
    doc, table = _snapshot(data)
    args = _args(doc, axis="epoch", loss="recorded")
    preview, files = relay.convert(doc, table, args)
    points = series_codec.parse(files[OUTPUT], "jsonl")
    assert [(p["split"], p["step"], p["values"]["loss"]) for p in points] == [
        ("val", 0, 1),
        ("train", 1, 2),
        ("val", 1, 3),
        ("test", 0, 4),
    ]
    assert preview["skipped_rows"] == 1
    proof = json.loads(files[INDEX])
    assert [line["history_row"] for line in proof["lines"]] == [1, 2, 4, 5]
    assert proof["source"]["metrics_sha256"] == _sha(data)


@pytest.mark.parametrize(
    "labels,requested",
    [
        (dict(), "recorded"),
        (dict(stage="train", mode="train"), "recorded"),
        (dict(split="eval"), "recorded"),
        (dict(split="eval", part="test"), "recorded"),
        (dict(split="eval"), "train"),
        (dict(part="train"), "val"),
        (dict(split="train", part="test"), "recorded"),
        (dict(split="valid", part="test"), "test"),
        (dict(split="eval", part="valid"), "test"),
    ],
)
def test_missing_ambiguity_and_conflicting_evidence_are_not_relabelled(
    labels: Record, requested: str
) -> None:
    snapshot = _snapshot(dict(history=[dict(step=0, loss=1, **labels)]))
    _error(snapshot, _args(snapshot[0], loss=requested), "REPORT_SERIES_SPLIT")


@pytest.mark.parametrize("split", ["val", "test"])
def test_eval_requires_an_explicit_choice_and_a_wide_row_cannot_hide_a_conflict(split: str) -> None:
    snapshot = _snapshot(dict(history=[dict(step=1, part="eval", loss=1)]))
    _, files = relay.convert(*snapshot, _args(snapshot[0], loss=split))
    assert json.loads(files[OUTPUT])["split"] == split
    row = dict(step=0, split="train", part="valid", test_loss=1)
    broken = _snapshot(dict(history=[row]))
    _error(broken, _args(broken[0], test_loss="test"), "REPORT_SERIES_SPLIT")


@pytest.mark.parametrize(
    "bad",
    [
        dict(report="A" * 64),
        dict(report="f" * 63),
        dict(report=[]),
        dict(extra="PRIVATE"),
        dict(experiment=0),
        dict(experiment=5),
        dict(experiment=1.0),
        dict(experiment=True),
        dict(axis=1),
        dict(axis=""),
        dict(axis="x" * 65),
        dict(allow_limited=1),
        dict(allow_limited=None),
        dict(columns=[]),
        dict(columns=()),
        dict(columns=["a"] * 9),
        dict(columns=[None]),
        dict(columns=[dict(field="loss")]),
        dict(columns=[dict(field="loss", split=True)]),
        dict(columns=[dict(field="loss", split="val", metric="loss")]),
        dict(columns=[dict(field=[], split="test")]),
    ],
)
def test_validate_rejects_invalid_types_and_extra_keys_before_reading_any_report(
    bad: Record,
) -> None:
    snapshot = _snapshot(None)
    args = _args(snapshot[0], loss="train")
    args.update(bad)
    with pytest.raises(Problem, match="^INVALID_REQUEST$"):
        relay.validate(args, preview=True)
    _error(snapshot, args, "INVALID_REQUEST")


def test_distinct_closed_requests_do_not_accept_preview_output_or_download_parameters() -> None:
    args = _args({}, loss="train")
    for key in args:
        with pytest.raises(Problem, match="^INVALID_REQUEST$"):
            relay.validate({k: v for k, v in args.items() if k != key}, preview=True)
    with pytest.raises(Problem, match="^INVALID_REQUEST$"):
        relay.validate(args, preview=False)
    with pytest.raises(Problem, match="^INVALID_REQUEST$"):
        relay.validate(dict(args, part="index", digest=digest(0), offset=0), preview=True)
    with pytest.raises(Problem, match="^INVALID_REQUEST$"):
        relay.validate(dict(_identity({}), experiment=False), preview=False)


@pytest.mark.parametrize(
    "changes,code",
    [
        (dict(axis="row"), "REPORT_SERIES_AXIS"),
        (dict(columns=[dict(field="loss", split="eval")]), "REPORT_SERIES_SPLIT"),
        (dict(columns=[dict(field="steps", split="test")]), "REPORT_SERIES_MAPPING"),
        (dict(columns=[dict(field="eval_loss", split="test")]), "REPORT_SERIES_MAPPING"),
        (dict(columns=[dict(field="val_loss", split="recorded")]), "REPORT_SERIES_MAPPING"),
        (dict(columns=[dict(field="test_loss", split="train")]), "REPORT_SERIES_MAPPING"),
        (
            dict(columns=[dict(field="loss", split=s) for s in ("test", "train")]),
            "REPORT_SERIES_MAPPING",
        ),
    ],
)
def test_unavailable_static_mapping_does_not_need_access_to_report(
    changes: Record, code: str
) -> None:
    args = _args({}, loss="train")
    args.update(changes)
    with pytest.raises(Problem) as exc:
        relay.validate(args, preview=True)
    assert exc.value.code == code and exc.value.status == 3


@pytest.mark.parametrize(
    "cols",
    [
        dict(loss="recorded", test_loss="test"),
        dict(train_loss="train", loss="recorded"),
        dict(val_loss="val", validation_loss="val"),
        dict(acc="train", accuracy="train"),
        dict(learning_rate="recorded", lr="val"),
        dict(lr="test", learning_rate="recorded"),
    ],
)
def test_targets_are_reserved_independently_of_which_rows_have_values(cols: dict[str, str]) -> None:
    with pytest.raises(Problem, match="^REPORT_SERIES_MAPPING$"):
        relay.validate(_args({}, **cols), preview=True)


def test_all_selected_columns_must_exist_and_have_usable_axes() -> None:
    snapshot = _snapshot(dict(step=7, accuracy=0.5, history=[dict(step=1, loss=1)]))
    _error(snapshot, _args(snapshot[0], loss="train", accuracy="test"), "REPORT_SERIES_MAPPING")
    for row in (dict(epoch=0), dict(step=-1), dict(step=1.5), dict(step=1e15), dict(step=True)):
        snapshot = _snapshot(dict(step=7, history=[dict(step=0, loss=1), dict(row, loss=2)]))
        _error(snapshot, _args(snapshot[0], loss="train"), "REPORT_SERIES_AXIS")


@pytest.mark.parametrize(
    "field,first,second",
    [
        ("loss", 1, -1),
        ("lr", 1e-9, 0),
        ("accuracy", 1, 95),
        ("acc", 0, 1.0000000000000002),
        ("uar", 0, -0.01),
        ("f1", 0.2, 1.2),
        ("samples", 1, 1.5),
        ("samples", 1, 2.0),
        ("elapsed_seconds", 0, -1),
    ],
)
def test_selected_values_must_survive_real_series_intake(
    field: str, first: int | float, second: int | float
) -> None:
    history = [dict(step=i, **{field: value}) for i, value in enumerate([first, second])]
    snapshot = _snapshot(dict(history=history))
    _error(snapshot, _args(snapshot[0], **{field: "val"}), "SERIES_NUMBER")


@pytest.mark.parametrize(
    "row",
    [dict(step=3), dict(step=2), dict(step=4, samples=1), dict(step=4, elapsed_seconds=0.125)],
)
def test_duplicate_step_reversal_and_regressing_counters_are_not_sorted_or_reset(
    row: Record,
) -> None:
    first = dict(step=3, samples=2, elapsed_seconds=1, loss=1)
    snapshot = _snapshot(dict(history=[first, dict(row, loss=2)]))
    args = _args(snapshot[0], loss="val", elapsed_seconds="val", samples="val")
    _error(snapshot, args, "SERIES_ORDER")


def test_disjoint_measurements_cannot_merge_across_input_rows_at_the_same_step() -> None:
    source = dict(history=[dict(step=7, loss=0), dict(step=7, f1=0.8)])
    snapshot = _snapshot(source)
    _error(snapshot, _args(snapshot[0], loss="val", f1="val"), "SERIES_ORDER")
    # The same step in another split is distinct. Preserve input order even if
    # train would come before val within a single wide row.
    args = _args(snapshot[0], loss="val", f1="train")
    _, files = relay.convert(*snapshot, args)
    assert [json.loads(line)["split"] for line in files[OUTPUT].splitlines()] == ["val", "train"]


def test_only_selected_values_survive_and_unmarked_percentages_are_not_scaled() -> None:
    raw = b"step,loss,accuracy\r\n1,0.5,75\r\n2,,95\r\n"
    snapshot = _snapshot(raw)
    preview, files = relay.convert(*snapshot, _args(snapshot[0], loss="train"))
    assert preview["skipped_rows"] == 1
    assert all(b"accuracy" not in content for content in files.values())
    _error(snapshot, _args(snapshot[0], accuracy="train"), "SERIES_NUMBER")
    # Only the original CSV telemetry reader understands an explicit percent sign.
    marked = _snapshot(b"step,accuracy\r\n1,75%\r\n")
    _, files = relay.convert(*marked, _args(marked[0], accuracy="train"))
    assert json.loads(files[OUTPUT])["accuracy"] == 0.75


def test_largest_retained_wide_window_preserves_warnings_and_raw_line_numbers() -> None:
    history = [
        dict(
            step=i,
            train_loss=i,
            val_loss=i,
            test_loss=i,
            train_accuracy=1,
            val_accuracy=1,
            test_accuracy=1,
            samples=i,
            learning_rate=1e-8,
        )
        for i in range(1025)
    ]
    source = dict(history=history, accuracy=0, uar=0, confusion=[[2, 0], [0, 2]])
    doc, table = _snapshot(*([source] * 4), schema=V3)
    args = _args(
        doc,
        4,
        train_loss="train",
        val_loss="val",
        test_loss="test",
        train_accuracy="train",
        val_accuracy="val",
        test_accuracy="test",
        samples="train",
        learning_rate="train",
    )
    warnings = ["ACCURACY_MISMATCH", "UAR_MISMATCH"]
    cat = relay.catalog(doc, table, _identity(doc, 4))
    assert cat["rows"] == 1024 and cat["limited"] is True and cat["warnings"] == warnings
    assert len(cat["fields"]) == 8 and all(c["n"] == 1024 for c in cat["fields"])
    _error((doc, table), args, "REPORT_SERIES_LIMITED")
    preview, files = relay.convert(doc, table, dict(args, allow_limited=True))
    assert preview["limited"] is True and preview["warnings"] == warnings
    assert preview["source_rows"] == preview["used_rows"] == 1024
    assert preview["summary"]["rows"] == 3072
    assert len(files[OUTPUT]) <= 1024**2 and len(files[INDEX]) <= 2 * 1024**2
    index = json.loads(files[INDEX])
    assert index["limited"] is True and index["warnings"] == warnings
    assert len(index["lines"]) == 3072
    first, last = index["lines"][0], index["lines"][-1]
    assert (first["csv_line"], first["history_row"]) == (3 * 1025 + 2, 1)
    assert (last["csv_line"], last["history_row"]) == (4100, 1024)
    lines = files[OUTPUT].splitlines()
    assert json.loads(lines[0])["step"] == 1 and json.loads(lines[-1])["step"] == 1024


def test_identical_numbers_keep_distinct_report_evidence_and_unread_tail_is_checked() -> None:
    data = dict(history=[dict(step=0, loss=1)])
    a, b = (_snapshot(data, dict(loss=x)) for x in (5, 6))
    p, left = relay.convert(*a, _args(a[0], loss="train"))
    q, right = relay.convert(*b, _args(b[0], loss="train"))
    assert left[OUTPUT] == right[OUTPUT] and left[INDEX] != right[INDEX]
    assert p["digest"] != q["digest"]
    _error(b, _args(a[0], loss="train"), "REPORT_CHANGED")
    _error((a[0], b[1]), _args(a[0], loss="train"), "REPORT_CHANGED")
    wrong = deepcopy(a[0])
    wrong["csv"] = b[0]["csv"]
    _error((wrong, b[1]), _args(wrong, loss="train"), "REPORT_CHANGED")
    with pytest.raises(Problem, match="^REPORT_CHANGED$"):
        relay.catalog(wrong, b[1], _identity(wrong))


def test_byte_limits_include_physical_newlines_and_all_provenance() -> None:
    snapshot = _snapshot(dict(history=[dict(step=0, loss=0)]))
    args = _args(snapshot[0], loss="train")
    _, files = relay.convert(*snapshot, args)
    size, index = len(files[OUTPUT]), len(files[INDEX])
    assert files[OUTPUT].endswith(b"\n")
    with patch.object(series_codec, "MAX_BYTES", size), patch.object(relay, "MAX_INDEX", index):
        assert relay.convert(*snapshot, args)[1] == files
    with patch.object(series_codec, "MAX_BYTES", size - 1):
        _error(snapshot, args, "SERIES_LIMIT")
    with patch.object(relay, "MAX_INDEX", index - 1):
        _error(snapshot, args, "REPORT_LIMIT")
