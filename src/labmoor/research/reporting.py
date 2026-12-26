"""Private reports from verified terminal evidence. No commands, host names or log fallback."""

from __future__ import annotations

import csv
import io
import os
import sqlite3
from contextlib import nullcontext
from pathlib import Path

from ..execution import codec, ledger
from ..private import Problem, Record, decode, digest, encode, require
from ..snapshot import policy
from . import (
    access,
    comparison,
    deployment,
    evidence,
    historical_report,
    offline,
    project_scope,
    records,
    telemetry,
    verification,
    views,
)
from . import protocol as wire
from .exposure import Catalog

SCHEMA = "labmoor-research-report-v1"
MIXED_SCHEMA = "labmoor-research-report-v2"
COMPARISON_SCHEMA = "labmoor-research-report-v3"
MAX_REPORT = 12 * 1024**2
CSV_NAME = "measurements.csv"
JSON_NAME = "report.json"


def select(items: list[Record]) -> None:
    require(type(items) is list and 1 <= len(items) <= 4, "INVALID_REPORT", 3)
    for item in items:
        codec.fields(item, "run metric")
        codec.uuid(item["run"])
        name = item["metric"]
        require(name is None or type(name) is str and 1 <= len(name) <= 180, "INVALID_REPORT", 3)
    require(len({item["run"] for item in items}) == len(items), "INVALID_REPORT", 3)


def file_records(entry: Record) -> list[Record]:
    result = []
    for index, item in enumerate(entry["status"]["files"], 1):
        cursor = entry["copies"].get(item["name"], {})
        result.append(
            dict(
                index=index,
                kind=item["kind"],
                observed_bytes=item["bytes"],
                sha256=item["sha256"],
                verified=bool(cursor.get("verified")),
                local_bytes=cursor.get("offset", 0),
                truncated=item["truncated"],
                error=item["error"],
            )
        )
    return result


def _experiment(
    db: sqlite3.Connection,
    catalog: Catalog,
    plan: Record,
    entry: Record,
    metric: str | None,
    index: int,
) -> tuple[Record, Record]:
    contract = plan["contract"]
    status = entry["status"]
    events = status["events"]
    env = contract["env"]
    inputs = contract["inputs"]
    cards = wire.cards(contract["gpu"])
    choices, report = views.reports(db, catalog, entry, metric)
    if metric is None:
        require(sum(c["error"] is None for c in choices) <= 1, "CHOOSE_METRIC", 3)
    metrics = None
    if report:
        position = next(
            i for i, file in enumerate(status["files"], 1) if file["name"] == report["source"]
        )
        metrics = {
            key: report[key]
            for key in ("format", "origin", "values", "limited", "matrix", "warnings", "sha256")
        }
        metrics.update(file_index=position, history_rows=len(report["history"]))
    settings = {
        field: inputs[field]
        for field in ("cpu", "memory_mib", "seconds", "log_bytes", "artifact_bytes")
    }
    settings.update(gpu_count=len(cards), min_free_mib=cards[0]["min_free_mib"] if cards else 0)
    for field in ("input_identity", "origin"):
        codec.sha(plan[field])
    codec.uuid(plan["attempt"])
    codec.timestamp(entry["approval"]["at"])
    data = dict(
        index=index,
        run=plan["run"],
        attempt=plan["attempt"],
        execution=entry["phase"],
        exit_code=status["code"],
        approved_at=entry["approval"]["at"],
        started_at=next((e["at"] for e in events if e["kind"] == "started"), None),
        finished_at=events[-1]["at"],
        receipt=events[-1]["digest"],
        plan=records.plan_digest(plan),
        input=plan["input_identity"],
        origin=plan["origin"],
        snapshot=contract["snapshot"],
        environment_sha256=env["fingerprint"] if env else None,
        cooperative_prefix=bool(env and env["cooperative"]),
        startup_verified=bool(status["ready"]),
        resources=[dict(kind=r["kind"], identity=r["identity"]) for r in contract["references"]],
        request=settings,
        files=file_records(entry),
        metrics=metrics,
    )
    # Used only to apply the same comparison rules as the UI. Never serialize this mapping.
    context = dict(
        run=data["run"],
        execution=data["execution"],
        snapshot=data["snapshot"],
        environment_sha256=data["environment_sha256"],
        project=plan["settings"]["project"],
        settings=catalog.settings(plan["settings"]),
        references=contract["references"],
        metrics=report,
    )
    return data, context


def series(reports: list[Record]) -> tuple[bytes, int]:
    """A wide CSV avoids repeating every step for each numeric column."""
    rows: list[tuple[int, str, int, Record]] = []
    for index, row in enumerate(reports, 1):
        report = row["metrics"]
        if report:
            for i, sample in enumerate(report["history"], 1):
                rows.append((index, "history", i, telemetry.values(sample)))
            if report["origin"] == "summary" and report["values"]:
                rows.append((index, "summary", 1, telemetry.values(report["values"])))
    keys = sorted({key for _, _, _, sample in rows for key in sample})
    stream = io.StringIO(newline="")
    writer = csv.writer(stream, lineterminator="\r\n")
    writer.writerow(["experiment", "section", "row", *keys])
    for index, section, position, sample in rows:
        writer.writerow([index, section, position, *(sample.get(k) for k in keys)])
    return stream.getvalue().encode("ascii"), len(rows)


def capture(home: Path, items: list[Record]) -> tuple[Record, bytes, bytes]:
    """Live review always uses the latest verified inputs, including on confirmation."""
    return _capture(home, items, None)


def _capture(home: Path, items: list[Record], saved: Record | None) -> tuple[Record, bytes, bytes]:
    select(items)
    legacy = saved is not None and saved["schema"] in (SCHEMA, MIXED_SCHEMA)
    previous = saved["experiments"] if saved is not None else None
    experiments = []
    runners = []
    context = []
    with offline.view(home) as db:
        require(db.execute("PRAGMA quick_check(1)").fetchone() == ("ok",), "LEDGER_CONFLICT", 5)
        current = policy.hash_bytes(deployment.archive())
        bootstrap = digest(deployment.command())
        catalog = Catalog(home)
        installs: dict[str, tuple[Record | None, Record]] = {}
        plans = []
        entries = []
        for item in items:
            plan, entry = records.load(db, item["run"])
            key = plan["deployment"]
            if key not in installs:
                installs[key] = verification.runner(home, db, key, current, bootstrap)
            checked = verification.attempt(home, db, item["run"], installs, codec.now())
            require(not checked["issues"], "LOCAL_CHECK_FAILED", 5)
            runner = installs[key][1]
            runners.append(dict(runner_version=runner["version"], runner_sha256=runner["sha256"]))
            require(entry["phase"] in evidence.TERMINAL, "REPORT_REQUIRES_TERMINAL", 3)
            plans.append(plan)
            entries.append(entry)
        if previous is not None:
            entries = historical_report.project(
                db, entries, previous, [file_records(entry) for entry in entries]
            )
        for i, (plan, entry, item) in enumerate(zip(plans, entries, items, strict=True), 1):
            metric = item["metric"]
            if previous is not None and previous[i - 1]["metrics"] is not None:
                files = entry["status"]["files"]
                index = previous[i - 1]["metrics"]["file_index"]
                codec.integer(index, 1, len(files))
                metric = files[index - 1]["name"]
            data, row = _experiment(db, catalog, plan, entry, metric, i)
            experiments.append(data)
            context.append(row)
        aligned = len(context) > 1 and all(row["metrics"] for row in context)
        proof = None
        if aligned and not legacy:
            # Bind ordered comparisons to the plans without exporting registration IDs.
            pairs = []
            for plan, data, row in zip(plans, experiments, context, strict=True):
                scope = project_scope.historical(db, catalog, plan)
                row["project_scope"] = scope
                pairs.append([data["plan"], scope])
            proof = digest(["report-comparison-v1", pairs])
    table, count = series(context)
    report = dict(
        schema=SCHEMA,
        experiments=experiments,
        comparison=comparison.summary(context, legacy=legacy) if aligned else None,
        csv=dict(file=CSV_NAME, sha256=policy.hash_bytes(table), rows=count, bytes=len(table)),
    )
    if proof is None and all(runner == runners[0] for runner in runners):
        report.update(runners[0])
    else:
        if proof is None:
            report["schema"] = MIXED_SCHEMA
        else:
            report.update(schema=COMPARISON_SCHEMA, comparison_sha256=proof)
        for experiment_row, identity in zip(experiments, runners, strict=True):
            experiment_row.update(identity)
    document = encode(report) + b"\n"
    require(len(document) + len(table) <= MAX_REPORT, "REPORT_LIMIT", 3)
    return report, document, table


def restore(home: Path, key: str) -> tuple[Record, bytes]:
    """Resolve only the saved run IDs and file ordinals. Regenerate both files from evidence."""
    codec.sha(key)
    root = home / "research" / "reports" / key
    failure = "REPORT_FILE_CHANGED"
    try:
        document = policy.stable(root / JSON_NAME, MAX_REPORT)
        require(policy.hash_bytes(document) == key, failure, 3)
        saved = decode(document, failure)
        require(saved["schema"] in (SCHEMA, MIXED_SCHEMA, COMPARISON_SCHEMA), failure, 3)
        values = saved["experiments"]
        require(type(values) is list and 1 <= len(values) <= 4, failure, 3)
        selected = [dict(run=row["run"], metric=None) for row in values]
        report, expected, table = _capture(home, selected, saved)
        require(document == expected, "REPORT_CHANGED", 3)
        require(policy.stable(root / CSV_NAME, MAX_REPORT) == table, failure, 3)
        return report, table
    except (
        OSError,
        AttributeError,
        IndexError,
        KeyError,
        TypeError,
        ValueError,
        RecursionError,
    ) as exc:
        raise Problem(failure, 3) from exc


def publish(home: Path, key: str, document: bytes, table: bytes) -> None:
    root = policy.folder(home, "research", "reports", key)
    names = [(CSV_NAME, table), (JSON_NAME, document)]
    for name, content in names:
        path = root / name
        if os.path.lexists(path):
            require(
                policy.plain(path).st_size == len(content)
                and policy.stable(path, len(content)) == content,
                "REPORT_FILE_CHANGED",
                5,
            )
    for name, content in names:
        path = root / name
        policy.publish(path, content)
        require(policy.stable(path, len(content)) == content, "REPORT_FILE_CHANGED", 5)


def prepare(home: Path, items: list[Record], confirm: str | None = None) -> Record:
    home = home.absolute()
    if confirm is not None:
        codec.sha(confirm)
    with access.writer(home) if confirm is not None else nullcontext():
        report, document, table = capture(home, items)
        key = policy.hash_bytes(document)
        stamp = wire.h("private-report", [str(home), ledger.actor(), key, items])
        if confirm is not None:
            require(confirm == stamp, "REPORT_CHANGED", 3)
            publish(home, key, document, table)
    result = dict(
        saved=confirm is not None,
        confirm=stamp,
        sha256=key,
        csv_sha256=report["csv"]["sha256"],
        rows=report["csv"]["rows"],
        bytes=len(document) + len(table),
        experiments=[
            dict(
                run=e["run"],
                execution=e["execution"],
                source=e["metrics"]["sha256"] if e["metrics"] else None,
                limited=bool(e["metrics"] and e["metrics"]["limited"]),
                warnings=e["metrics"]["warnings"] if e["metrics"] else [],
            )
            for e in report["experiments"]
        ],
    )
    if confirm is not None:
        result["directory"] = "research/reports/" + key
    return result
