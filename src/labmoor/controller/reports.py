"""Immutable local CPU study snapshots. No model execution or live data on historical reads."""

from __future__ import annotations

import csv
import io
import math
from pathlib import Path

from .. import __version__
from ..execution import codec
from ..private import Problem, Record, decode, digest, encode, require
from ..snapshot import policy
from . import TARGET, analysis, continuation, identity, records, store, training
from .identity import OPERATOR, fields, identifier, number
from .records import Scope
from .store import DB

FORMAT = "local-report-1"
JSON_FILE = "report.json"
CSV_FILE = "measurements.csv"
MAX_REPORTS = 256
MAX_BYTES = 2 * 1024**2
MAX_CSV = 1024**2
MAX_TOTAL = 64 * 1024**2
CHANGED = "REPORT_CHANGED"
DEFINITIONS = {
    "epoch": "Completed epochs, starting at 1, including any inherited prefix.",
    "lr": "Learning rate per mini-batch, equal to rate / 1000.",
    "samples": "Cumulative training examples processed, including repeated visits.",
    "loss": "Mean training binary cross-entropy in nats after this epoch.",
    "val_loss": "Mean validation binary cross-entropy in nats after this epoch.",
    "accuracy": "Validation fraction correct at probability threshold 0.5.",
    "f1": "Unweighted mean of positive and negative class F1 on validation.",
    "uar": "Unweighted mean of positive and negative class recall on validation.",
}
PARAMETERS = ("id", "run", "attempt", "seed", "rate", "epochs")
MEASURES = ("epoch", "lr", "samples", *analysis.MEASURES)


def _operator(scope: Scope, args: Record) -> None:
    require(scope == Scope(), "PERMISSION_DENIED", 3)
    require(type(args) is dict, "INVALID_REQUEST")


def _key(tasks: list[str]) -> str:
    # Terminal tasks do not change. Equivalent selections identify one snapshot.
    return digest([FORMAT, sorted(tasks)])[:32]


def _metadata(name: str, data: bytes) -> Record:
    return dict(file=name, bytes=len(data), sha256=policy.hash_bytes(data))


def _csv(inputs: Record) -> bytes:
    stream = io.StringIO(newline="")
    writer = csv.writer(stream, lineterminator="\r\n")
    writer.writerow(["task", *PARAMETERS[1:], *MEASURES])
    for task in inputs["tasks"]:
        fixed = [task[k] for k in PARAMETERS]
        for point in inputs["history"][task["id"]]:
            writer.writerow([*fixed, *(point[k] for k in MEASURES)])
    data = stream.getvalue().encode("ascii")
    require(len(data) <= MAX_CSV, "REPORT_LIMIT", 3)
    return data


def _check_points(task: Record, points: list[Record]) -> None:
    require(
        len(points) == task["epoch"] and (points[-1] if points else None) == task["metrics"],
        "METRICS_GAP",
        5,
    )
    for epoch, point in enumerate(points, 1):
        loss_bound = training.DIMENSIONS * (1 + epoch * (training.TRAIN_SIZE // training.BATCH)) + 1
        require(
            set(point) == set(MEASURES)
            and type(point["epoch"]) is int
            and point["epoch"] == epoch
            and type(point["samples"]) is int
            and point["samples"] == epoch * training.TRAIN_SIZE
            and type(point["lr"]) in (int, float)
            and point["lr"] == task["rate"] / 1000
            and all(
                type(point[k]) in (int, float)
                and 0 <= point[k] <= (loss_bound if k in ("loss", "val_loss") else 1)
                and math.isfinite(point[k])
                for k in analysis.MEASURES
            ),
            "METRICS_CHANGED",
            5,
        )


def _check_project(db: DB, scope: Scope, task: Record) -> None:
    project = records.project_info(db, scope, task["project"])
    source = db.execute(
        "SELECT content FROM sources WHERE id=? AND length(content) BETWEEN 1 AND ?",
        (project["source"], 128 * 1024),
    ).fetchone()
    require(
        source
        and type(source[0]) is bytes
        and policy.hash_bytes(source[0]) == project["source"] == task["source"]
        and db.execute(
            "SELECT count(*) FROM events WHERE kind='PROJECT' AND actor=? AND project=? "
            "AND evidence=?",
            (OPERATOR, project["id"], digest(project)),
        ).fetchone()[0]
        == 1,
        "INPUT_CHANGED",
        5,
    )


def _plan(db: DB, scope: Scope, key: str) -> Record:
    plan = records.plan_info(db, scope, key)
    approval = db.execute(
        "SELECT actor,evidence FROM events WHERE kind='APPROVED' AND project=? "
        "AND subject=? ORDER BY seq DESC LIMIT 1",
        (plan["project"], key),
    ).fetchone()
    require(
        approval
        and approval["actor"] == OPERATOR
        and approval["evidence"] == digest([plan["digest"], plan["expires"]])
        and db.execute(
            "SELECT count(*) FROM events WHERE kind='CONSUMED' AND project=? "
            "AND subject=? AND evidence=?",
            (plan["project"], key, plan["digest"]),
        ).fetchone()[0]
        == 1,
        "INPUT_CHANGED",
        5,
    )
    if "continuation" in plan:
        continuation.check(db, plan, live=False)
    if "runtime" in plan:
        codec.sha(plan["runtime"])
    # Exclude the drafting actor and any future fields until separately reviewed.
    exported = (
        "id project source created seeds rates epochs priority after target state "
        "expires digest runtime continuation"
    ).split()
    return {k: plan[k] for k in exported if k in plan}


def _frame(raw: bytes) -> Record:
    """Validate inert checkpoint data even when the installed source has changed."""
    frame = decode(raw)
    require(
        encode(frame) == raw
        and set(frame) == {"format", "source", "seed", "rate", "epoch", "weights", "digest"}
        and frame["format"] == training.FORMAT
        and type(frame["weights"]) is list
        and len(frame["weights"]) == training.DIMENSIONS
        and all(type(v) is float and math.isfinite(v) for v in frame["weights"])
        and frame["digest"] == digest({k: v for k, v in frame.items() if k != "digest"}),
        "CHECKPOINT_CHANGED",
        5,
    )
    return frame


def _inputs(db: DB, scope: Scope, tasks: list[Record]) -> Record:
    _check_project(db, scope, tasks[0])
    plans: dict[str, Record] = {}
    history = {}
    checkpoints = {}
    for task in tasks:
        key = task["id"]
        codec.timestamp(task["created"])
        codec.timestamp(task["updated"])
        if task["plan"] not in plans:
            plans[task["plan"]] = _plan(db, scope, task["plan"])
        points = records.history(db, task)
        _check_points(task, points)
        if lineage := task.get("continuation"):
            inherited = db.execute(
                "SELECT subject,evidence FROM events WHERE task=? AND kind='INHERITED'",
                (key,),
            ).fetchall()
            require(
                (not points and not inherited)
                or (
                    len(inherited) == 1
                    and tuple(inherited[0]) == (lineage["task"], digest(lineage))
                    and digest(points[: lineage["epoch"]]) == lineage["series"]
                ),
                "CONTINUATION_CHANGED",
                5,
            )
        history[key] = points
        checkpoint, stamp = db.execute(
            "SELECT checkpoint,stamp FROM tasks WHERE id=?", (key,)
        ).fetchone()
        checkpoints[key] = _frame(checkpoint) if checkpoint is not None else None
        plan = plans[task["plan"]]
        task.update(
            plan_sha256=plan["digest"],
            history_sha256=digest(points),
            checkpoint=stamp,
            continuation=plan.get("continuation"),
            runtime=plan.get("runtime"),
        )
    return dict(tasks=tasks, plans=plans, history=history, checkpoints=checkpoints)


def _summary(doc: Record, stamp: str) -> Record:
    comparison = doc["comparison"]
    return dict(
        id=doc["id"],
        project=doc["project"],
        created=doc["created"],
        format=doc["format"],
        sha256=stamp,
        input_sha256=doc["input_sha256"],
        csv_sha256=doc["csv"]["sha256"],
        rows=doc["csv"]["rows"],
        total=comparison["total"],
        n=comparison["n"],
        missing=comparison["missing"],
        warnings=doc["warnings"],
    )


def _load(db: DB, key: str) -> tuple[Record, Record]:
    row = db.execute(
        "SELECT project,created,stamp,CASE WHEN typeof(body)='blob' "
        "AND length(body) BETWEEN 1 AND ? THEN body END AS raw FROM reports WHERE id=?",
        (MAX_BYTES, identifier(key)),
    ).fetchone()
    require(row, "UNKNOWN_REPORT", 3)
    raw, stamp = row["raw"], row["stamp"]
    events = db.execute(
        "SELECT * FROM events WHERE kind='REPORT' AND subject=? LIMIT 2", (key,)
    ).fetchall()
    require(raw and policy.hash_bytes(raw) == stamp and len(events) == 1, CHANGED, 5)
    event = events[0]
    prior = db.execute("SELECT stamp FROM events WHERE seq=?", (event["seq"] - 1,)).fetchone()
    require(
        prior
        and event["stamp"] == digest([prior[0], *event[:-1]])
        and event["actor"] == OPERATOR
        and event["evidence"] == stamp
        and event["project"] == row["project"]
        and event["task"] is None
        and event["state"] is None,
        CHANGED,
        5,
    )
    doc = decode(raw, CHANGED)
    codec.timestamp(row["created"])
    require(
        encode(doc) == raw
        and doc["format"] == FORMAT
        and doc["target"] == TARGET
        and doc["id"] == key == _key([task["id"] for task in doc["inputs"]["tasks"]])
        and doc["project"] == row["project"] == doc["comparison"]["project"]
        and doc["created"] == row["created"]
        and doc["input_sha256"] == digest(doc["inputs"]),
        CHANGED,
        5,
    )
    return _summary(doc, stamp), doc


def save(db: DB, scope: Scope, args: Record) -> Record:
    """Capture only terminal, verified records in the caller's decision transaction."""
    _operator(scope, args)
    fields(args, "tasks")
    keys = args["tasks"]
    require(type(keys) is list and 1 <= len(keys) <= 16, "INVALID_REQUEST")
    keys = sorted(identifier(k) for k in keys)
    store.verify_events(db)
    try:
        tasks = [records.task_info(db, scope, key) for key in keys]
        require(
            all(task["state"] not in records.PENDING for task in tasks),
            "REPORT_REQUIRES_TERMINAL",
            3,
        )
        comparison = analysis.compare(tasks)
        inputs = _inputs(db, scope, tasks)
    except (TypeError, KeyError, ValueError, AttributeError, RecursionError, OverflowError):
        raise Problem("INPUT_CHANGED", 5) from None
    proof = digest(inputs)
    key = _key(keys)
    if db.execute("SELECT 1 FROM reports WHERE id=?", (key,)).fetchone():
        summary, _ = _load(db, key)
        require(summary["input_sha256"] == proof, CHANGED, 5)
        return dict(report=summary)
    project = comparison["project"]
    table = _csv(inputs)
    created = codec.now()
    warnings = list(comparison["warnings"])
    if any(task["runtime"] is None for task in tasks):
        warnings.append("LEGACY_EVIDENCE")
    doc = dict(
        format=FORMAT,
        id=key,
        created=created,
        project=project,
        target=TARGET,
        writer=dict(version=__version__, build=identity.build()),
        definitions=DEFINITIONS,
        warnings=warnings,
        inputs=inputs,
        input_sha256=proof,
        comparison=comparison,
        csv=dict(_metadata(CSV_FILE, table), rows=sum(t["epoch"] for t in tasks)),
    )
    raw = encode(doc)
    count, size = _usage(db)
    require(
        count < MAX_REPORTS and len(raw) <= MAX_BYTES and size + len(raw) <= MAX_TOTAL,
        "REPORT_LIMIT",
        3,
    )
    stamp = policy.hash_bytes(raw)
    db.execute("INSERT INTO reports VALUES(?,?,?,?,?)", (key, project, created, raw, stamp))
    store.event(db, OPERATOR, "REPORT", project=project, subject=key, evidence=stamp)
    return dict(report=_summary(doc, stamp))


def read(db: DB, scope: Scope, action: str, args: Record) -> Record:
    _operator(scope, args)
    if action == "reports":
        fields(args, "", "project before limit")
        _usage(db)
        project = scope.select(args.get("project"))
        before = number(args.get("before", 2**53 - 1), 1, 2**53 - 1)
        limit = number(args.get("limit", 20), 1, 50)
        rows = db.execute(
            "SELECT rowid,id FROM reports WHERE rowid<? AND (? IS NULL OR project=?) "
            "ORDER BY rowid DESC LIMIT ?",
            (before, project, project, limit + 1),
        ).fetchall()
        return dict(
            items=[_load(db, row["id"])[0] for row in rows[:limit]],
            next=rows[limit - 1]["rowid"] if len(rows) > limit else None,
        )
    if action == "report":
        fields(args, "report")
        summary, doc = _load(db, args["report"])
        return dict(
            report=summary,
            comparison=doc["comparison"],
            definitions=doc["definitions"],
            tasks=doc["inputs"]["tasks"],
        )
    if action == "report-series":
        fields(args, "report task", "after limit")
        summary, doc = _load(db, args["report"])
        key = identifier(args["task"])
        points = doc["inputs"]["history"].get(key)
        require(points is not None, "UNKNOWN_TASK", 3)
        after = number(args.get("after", 0), 0, len(points))
        limit = number(args.get("limit", 20), 1, 50)
        end = after + limit
        return dict(
            report=summary["id"],
            task=key,
            points=points[after:end],
            next=end if end < len(points) else None,
        )
    raise Problem("UNSUPPORTED_OPERATION")


def _existing(path: Path, files: dict[str, bytes], *, complete: bool) -> None:
    seen = set()
    for item in path.iterdir():
        require(item.name in files, "REPORT_FILE_CHANGED", 5)
        identity.private(item)
        expected = files[item.name]
        require(
            policy.plain(item).st_size == len(expected)
            and policy.stable(item, len(expected)) == expected,
            "REPORT_FILE_CHANGED",
            5,
        )
        seen.add(item.name)
    require(not complete or seen == files.keys(), "REPORT_FILE_CHANGED", 5)


def export(db: DB, root: identity.Root, scope: Scope, args: Record) -> Record:
    _operator(scope, args)
    fields(args, "report")
    summary, doc = _load(db, args["report"])
    raw, table = encode(doc), _csv(doc["inputs"])
    csv_meta = _metadata(CSV_FILE, table)
    require(all(doc["csv"][k] == v for k, v in csv_meta.items()), CHANGED, 5)
    store.check(db, root)
    identity.private(root.home, directory=True)
    folder = policy.folder(root.home, "reports")
    identity.private(folder, directory=True)
    path = policy.folder(folder, summary["sha256"])
    identity.private(path, directory=True)
    files = {CSV_FILE: table, JSON_FILE: raw}
    _existing(path, files, complete=False)
    for name, payload in files.items():
        policy.publish(path / name, payload)
    _existing(path, files, complete=True)
    return dict(
        report=summary,
        directory=path.relative_to(root.home).as_posix(),
        json=_metadata(JSON_FILE, raw),
        csv=csv_meta,
    )


def _usage(db: DB) -> tuple[int, int]:
    count, size = db.execute(
        "SELECT count(*),coalesce(sum(length(body)),0) FROM reports"
    ).fetchone()
    require(
        count <= MAX_REPORTS
        and size <= MAX_TOTAL
        and count == db.execute("SELECT count(*) FROM events WHERE kind='REPORT'").fetchone()[0],
        CHANGED,
        5,
    )
    return count, size


def verify(db: DB) -> None:
    """Audit every frozen report and reject dropped or orphaned evidence."""
    _usage(db)
    for row in db.execute("SELECT id FROM reports"):
        _, doc = _load(db, row[0])
        inputs = doc["inputs"]
        table = _csv(inputs)
        require(
            doc["csv"]
            == dict(_metadata(CSV_FILE, table), rows=sum(map(len, inputs["history"].values()))),
            CHANGED,
            5,
        )
