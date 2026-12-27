"""Operator projections over synthetic report bytes, without a home or a live ledger."""

from __future__ import annotations

import hashlib
import math
from copy import deepcopy
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest

from labmoor.private import Problem, Record, digest, encode
from labmoor.research import comparison, measurement, report_projection, reporting, telemetry

V1, V2, V3 = reporting.SCHEMA, reporting.MIXED_SCHEMA, reporting.COMPARISON_SCHEMA
FORMAT = "research-report-library-1"
Snapshot = tuple[Record, bytes]
DAY = "2026-12-10T00:00:00+00:00"


def _sha(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def _metric(data: Record | bytes) -> Record:
    raw = data if isinstance(data, bytes) else encode(data)
    metric = telemetry.metric(raw, csv=isinstance(data, bytes))
    assert metric is not None
    return dict(metric, sha256=_sha(raw), source="PRIVATE_result")


def _snapshot(metrics: list[Record | None], schema: str = V1) -> Snapshot:
    """Reuse the real canonical CSV writer and the historical comparison calculation."""
    context: list[Record] = []
    experiments = []
    runners = []
    for i, metric in enumerate(metrics, 1):
        run = f"00000000-0000-4000-8000-{i:012d}"
        attempt = f"00000000-0000-4000-8000-{i + 10:012d}"
        runner = 1 if schema == V1 else i
        runners.append(dict(runner_version=f"research-3.{runner}", runner_sha256=digest(runner)))
        context.append(
            dict(
                run=run,
                execution="SUCCEEDED",
                snapshot=digest("snapshot"),
                environment_sha256=None,
                project="PRIVATE_project",
                settings={},
                project_scope=digest(i),
                references=[],
                metrics=metric,
            )
        )
        visible = None
        if metric is not None:
            visible = {k: v for k, v in metric.items() if k not in ("source", "history")}
            visible.update(history_rows=len(metric["history"]), file_index=3)
        item: Record = dict(
            index=i,
            run=run,
            attempt=attempt,
            execution="SUCCEEDED",
            exit_code=0,
            approved_at=DAY,
            started_at=DAY,
            finished_at=DAY,
            plan=digest([i]),
            origin=digest("origin"),
            snapshot=digest("snapshot"),
            environment_sha256=None,
            input=digest("PRIVATE_input"),
            resources=[dict(identity="PRIVATE_name")],
            files=[dict(name="PRIVATE_location")],
            request={"cpu": 1},
            metrics=visible,
        )
        if schema != V1:
            item.update(runners[-1])
        experiments.append(item)
    table, count = reporting.series(context)
    summary = None
    if len(context) > 1 and all(metrics):
        summary = comparison.summary(context, legacy=schema != V3)
    report: Record = dict(
        schema=schema,
        experiments=experiments,
        comparison=summary,
        csv=dict(file=reporting.CSV_NAME, bytes=len(table), rows=count, sha256=_sha(table)),
    )
    if schema == V1:
        report.update(runners[0])
    elif schema == V3:
        pairs = [
            [row["plan"], ctx["project_scope"]]
            for row, ctx in zip(experiments, context, strict=True)
        ]
        report["comparison_sha256"] = digest(["report-comparison-v1", pairs])
    return report, table


def _key(doc: Record) -> str:
    return _sha(encode(doc) + b"\n")


def _read(snapshot: Snapshot, action: str, **args: Any) -> Record:
    doc, table = snapshot
    key = _key(doc)
    result = report_projection.project(action, dict(report=key, **args), doc, table)
    assert result["format"] == report_projection.FORMAT == FORMAT and result["verified"] is True
    assert result["sha256"] == key
    if action != "report-show":
        assert result["csv_sha256"] == _sha(table) and result["experiment"] == args["experiment"]
    assert len(encode(result)) <= 120 * 1024 and b"PRIVATE" not in encode(result)
    return result


def _error(snapshot: Snapshot, action: str, code: str, **args: Any) -> None:
    with pytest.raises(Problem) as caught:
        _read(snapshot, action, **args)
    assert caught.value.code == str(caught.value) == code
    assert caught.value.status == (2 if code == "INVALID_REQUEST" else 3)
    assert caught.value.__context__ is caught.value.__cause__ is None


@pytest.mark.parametrize("schema", [V1, V2, V3])
def test_show_retains_historical_rules_and_projects_only_declared_fields(schema: str) -> None:
    a = _metric(
        dict(
            split="test",
            samples=4,
            accuracy=0.75,
            loss=-9e14,
            history=[dict(step=10, loss=1.2), dict(step=5, stage="train", f1=0.5)],
        )
    )
    b = _metric(
        dict(
            split="test", samples=4, accuracy=0.5, loss=9e14, history=[dict(epoch=1, device="cpu")]
        )
    )
    snapshot = _snapshot([a, b], schema)
    report, table = snapshot
    before = deepcopy(report)
    with (
        patch.object(reporting, "restore", side_effect=AssertionError),
        patch.object(Path, "open", side_effect=AssertionError),
    ):
        show = _read(snapshot, "report-show")
    assert report == before
    assert set(show) == {
        "format",
        "verified",
        "sha256",
        "schema",
        "legacy",
        "csv",
        "experiments",
        "comparison",
    }
    assert show["legacy"] is (schema != V3) and show["schema"] == schema
    assert show["csv"] == dict(rows=5, bytes=len(table), sha256=_sha(table))
    for i, row in enumerate(show["experiments"]):
        old = report["experiments"][i]
        expected = {
            k: old[k]
            for k in (
                "index run attempt execution exit_code approved_at "
                "started_at finished_at plan origin snapshot environment_sha256"
            ).split()
        }
        runner = report if schema == V1 else old
        expected.update(
            runner_version=runner["runner_version"], runner_sha256=runner["runner_sha256"]
        )
        metric = old["metrics"]
        expected["metrics"] = {
            k: metric[k]
            for k in "format origin sha256 limited warnings values history_rows file_index".split()
        }
        expected["metrics"]["fields"] = ["epoch"] if i else ["f1", "loss", "step"]
        assert row == expected
    assert show["comparison"] == report["comparison"]
    scores = {r["field"]: r for r in show["comparison"]["rows"]}
    if schema == V3:
        assert show["comparison"]["warnings"] == ["DIFFERENT_REGISTRATION"]
        assert all(r["deltas"] is None for r in scores.values())
    else:
        assert scores["accuracy"]["deltas"] == [0.0, -0.25]
        assert scores["loss"]["deltas"] == [0.0, 1.8e15]
    scores["accuracy"]["values"].clear()
    show["experiments"][0]["metrics"]["values"].clear()
    assert report == before


def test_exact_numeric_types_nonmonotone_steps_and_category_only_history() -> None:
    high = 999999999999999
    exact = math.nextafter(0.5, 1.0)
    history: list[Record] = [
        dict(step=19, samples=high, loss=exact, stage="train"),
        dict(stage="test"),
        dict(step=19.0, loss=0),
        dict(step=-1, loss=-0.0),
        dict(epoch=1, loss=math.ulp(0.0)),
    ]
    metric = _metric(
        dict(
            history=history,
            loss=1.0,
            split="test",
            samples=high,
            accuracy=0.9,
            confusion=[[1, 0], [0, 1]],
            other="PRIVATE_annotation",
        )
    )
    snapshot = _snapshot([metric])
    view = _read(snapshot, "report-show")["experiments"][0]["metrics"]
    assert view["fields"] == ["epoch", "loss", "samples", "step"]
    assert view["warnings"] == ["MATRIX_SIZE_MISMATCH"] and "matrix" not in view
    assert view["values"] == dict(loss=1.0, split="test", samples=high, accuracy=0.9)
    for name in view["fields"]:
        series = _read(snapshot, "report-curve", experiment=1, field=name)
        expected = [r.get(name) for r in history]
        assert encode(series["values"]) == encode(expected)
        assert series["total"] == 5 and series["n"] == sum(v is not None for v in expected)
        assert series["field"] == name and series["limited"] is False
    rows = _read(snapshot, "report-rows", experiment=1)
    assert encode([x["values"] for x in rows["items"]]) == encode([*history, view["values"]])
    assert rows["total"] == 6 and rows["next"] is None
    for field in ("stage", "accuracy", "split", "PRIVATE/unknown", "LOSS", "index", "train_loss"):
        _error(snapshot, "report-curve", "REPORT_NO_DATA", experiment=1, field=field)


def test_pages_trace_exact_crlf_spans_across_other_experiments_and_summary() -> None:
    first = _metric(b"step,loss,accuracy,stage,note\n1,0.1,81.75%,train,PRIVATE\n2,,0%,test,x\n")
    history = [dict(step=i % 3, loss=i / 8) for i in range(35)]
    second = _metric(dict(history=history, steps=50))
    snapshot = _snapshot([None, first, second, None], V2)
    table = snapshot[1]
    physical = table.splitlines(keepends=True)
    assert len(physical) == 39 and all(line.endswith(b"\r\n") for line in physical)
    shown = _read(snapshot, "report-show")
    a, b = shown["experiments"][1:3]
    assert a["metrics"]["origin"] == "last_row" and a["metrics"]["format"] == "csv"
    assert a["metrics"]["fields"] == ["accuracy", "loss", "step"]
    assert b["metrics"]["fields"] == ["loss", "step"]
    assert shown["comparison"] is None
    first_rows = _read(snapshot, "report-rows", experiment=2)
    assert first_rows["total"] == 2 and first_rows["next"] is None
    assert [p["values"] for p in first_rows["items"]] == [
        dict(step=1, loss=0.1, accuracy=0.8175, stage="train"),
        dict(step=2, accuracy=0.0, stage="test"),
    ]
    assert _read(snapshot, "report-curve", experiment=2, field="loss")["values"] == [0.1, None]
    assert _read(snapshot, "report-rows", experiment=3)["next"] == 12
    for limit in (1, 7, 12, 32):
        items = []
        after = 0
        while True:
            page = _read(snapshot, "report-rows", experiment=3, after=after, limit=limit)
            assert page["total"] == 36 and 0 < len(page["items"]) <= limit
            items.extend(page["items"])
            if page["next"] is None:
                break
            assert page["next"] == after + limit == len(items)
            after = page["next"]
        assert len(items) == 36
        for index, item in enumerate(items):
            at = index + 3
            raw = physical[at]
            assert item == dict(
                section="history" if index < 35 else "summary",
                row=index + 1 if index < 35 else 1,
                line=at + 1,
                length=len(raw),
                offset=sum(map(len, physical[:at])),
                sha256=_sha(raw),
                values=history[index] if index < 35 else dict(steps=50),
            )
    empty = _read(snapshot, "report-rows", experiment=3, after=36)
    assert empty["total"] == 36 and not empty["items"] and empty["next"] is None
    _error(snapshot, "report-rows", "INVALID_REQUEST", experiment=3, after=37)


def test_empty_experiments_matrix_only_summary_only_and_category_only_history() -> None:
    blank = _snapshot([None])
    assert blank[1] == b"experiment,section,row\r\n"
    shown = _read(blank, "report-show")
    assert shown["experiments"][0]["metrics"] is None and shown["csv"]["rows"] == 0
    for action in ("report-rows", "report-curve"):
        opts = dict(field="accuracy") if action == "report-curve" else {}
        _error(blank, action, "UNKNOWN_EXPERIMENT", experiment=2, **opts)
    snapshot = _snapshot(
        [
            None,
            _metric(dict(confusion=[[1, 0], [1, 1]])),
            _metric(dict(loss=0.0)),
            _metric(dict(history=[dict(stage="train")])),
        ],
        V2,
    )
    entries: list[list[Record]] = [[], [], [dict(loss=0.0)], [dict(stage="train")]]
    for i, expected in enumerate(entries, 1):
        page = _read(snapshot, "report-rows", experiment=i)
        assert page["total"] == len(expected) and page["next"] is None
        assert [point["values"] for point in page["items"]] == expected
        _error(snapshot, "report-curve", "REPORT_NO_DATA", experiment=i, field="loss")
    rows = _read(snapshot, "report-show")["experiments"]
    assert rows[1]["metrics"]["values"] == {} and rows[2]["metrics"]["history_rows"] == 0
    assert rows[3]["metrics"]["fields"] == [] and rows[3]["metrics"]["history_rows"] == 1


def test_all_retained_history_rows_are_present_including_gaps_and_a_separate_summary() -> None:
    n = measurement.HISTORY
    history = [dict(step=i, loss=i / 8 if i % 3 else None) for i in range(n + 3)]
    metric = _metric(dict(history=history, loss=-10))
    snapshot = _snapshot([metric] * 4, V3)
    shown = _read(snapshot, "report-show")
    assert shown["csv"]["rows"] == 4 * (n + 1) and n == 1024
    assert all(e["metrics"]["history_rows"] == n for e in shown["experiments"])
    curve = _read(snapshot, "report-curve", experiment=4, field="loss")
    assert curve["limited"] is True and curve["total"] == n
    expected = [r["loss"] for r in history[-n:]]
    assert curve["values"] == expected and curve["n"] == sum(v is not None for v in expected)
    page = _read(snapshot, "report-rows", experiment=4, after=n - 1, limit=2)
    last, summary = page["items"]
    assert page["next"] is None and page["total"] == 1025
    assert last["row"] == n and last["values"]["step"] == n + 2
    assert summary["line"] == 4101 and summary["offset"] + summary["length"] == len(snapshot[1])
    assert summary["section"] == "summary" and summary["values"] == {"loss": -10}


@pytest.mark.parametrize(
    "action,args",
    [
        ("report-list", {}),
        ("report-show", dict(path="PRIVATE")),
        ("report-rows", {}),
        ("report-rows", dict(experiment=0)),
        ("report-rows", dict(experiment=True)),
        ("report-rows", dict(experiment=1.0)),
        ("report-rows", dict(experiment=5)),
        ("report-rows", dict(experiment=1, after=False)),
        ("report-rows", dict(experiment=1, after=-1)),
        ("report-rows", dict(experiment=1, limit=True)),
        ("report-rows", dict(experiment=1, limit=0)),
        ("report-rows", dict(experiment=1, limit=33)),
        ("report-rows", dict(experiment=1, limit=1.0)),
        ("report-curve", dict(experiment=1)),
        ("report-curve", dict(experiment=1, field=[])),
        ("report-curve", dict(experiment=1, field="")),
        ("report-curve", dict(experiment=1, field=True)),
        ("report-curve", dict(experiment=1, field="x" * 65)),
        ("report-curve", dict(experiment=1, field="loss", after=0)),
    ],
)
def test_closed_projection_arguments(action: str, args: Record) -> None:
    _error(_snapshot([None]), action, "INVALID_REQUEST", **args)


def _small() -> Snapshot:
    return _snapshot(
        [
            _metric(
                dict(
                    loss=0.25,
                    history=[
                        dict(step=1, stage="train", loss=0.5),
                        dict(step=0, stage="test", loss=0.125),
                    ],
                )
            )
        ]
    )


@pytest.mark.parametrize(
    "old,new",
    [
        (b"experiment", b"source"),
        (b",loss,stage", b",loss,loss"),
        (b",loss,stage", b",stage,loss"),
        (b",loss,", b",PRIVATE,"),
        (b"1,history", b"2,history"),
        (b"history,1", b"summary,1"),
        (b"history,2", b"history,1"),
        (b"summary,1", b"summary,2"),
        (b"0.25", b"0.5"),
        (b"0.5,train,1", b"0.5,train"),
        (b"train", b"PRIVATE"),
        (b"train", b"\xff"),
        (b"0.5", b"NaN"),
        (b"0.5", b"1000000000000000"),
        (b"0.5", b"-1000000000000000.0"),
        (b"0.5", b"0.50"),
        (b"0.5", b"1e-999"),
        (b"0.5", b"1e+500"),
        (b"0.5", b"=1"),
        (b"0.5", b'"0.5"'),
        (b"\r\n", b"\n"),
        (b"0.5,train,1", b",,"),
    ],
)
def test_inconsistent_row_shape_or_types_fail_even_with_matching_table_sha(
    old: bytes, new: bytes
) -> None:
    report, table = _small()
    assert old in table
    changed = table.replace(old, new, 1)
    report["csv"].update(bytes=len(changed), sha256=_sha(changed))
    _error((report, changed), "report-rows", "REPORT_CHANGED", experiment=1, limit=1)


def test_unread_tail_and_metadata_must_match_even_on_a_first_page_request() -> None:
    report, table = _small()
    _error((report, table.replace(b"0.5", b"0.4")), "report-show", "REPORT_CHANGED")
    for raw in (table[:-2], table + b"\r\n", table + table.splitlines(True)[-1]):
        changed = deepcopy(report)
        changed["csv"].update(bytes=len(raw), sha256=_sha(raw))
        _error((changed, raw), "report-rows", "REPORT_CHANGED", experiment=1, limit=1)
    for target, key, bad in (
        ("csv", "rows", 4),
        ("csv", "bytes", False),
        ("doc", "schema", "unknown"),
        ("item", "index", True),
        ("metric", "history_rows", 1),
        ("metric", "origin", "unknown"),
        ("metric", "history_rows", 1025),
    ):
        doc = deepcopy(report)
        item = doc["experiments"][0]
        {"doc": doc, "csv": doc["csv"], "item": item, "metric": item["metrics"]}[target][key] = bad
        _error((doc, table), "report-curve", "REPORT_CHANGED", experiment=1, field="loss")
    # Python equality would conflate a canonical int and a float with the same value.
    last, raw = _snapshot([_metric(dict(history=[dict(loss=2.0)]))])
    last["experiments"][0]["metrics"]["values"]["loss"] = 2
    _error((last, raw), "report-show", "REPORT_CHANGED")
