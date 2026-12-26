"""Measure one cumulative, temporary local CPU history. No networking or existing roots."""

from __future__ import annotations

import argparse
import gc
import json
import sqlite3
import statistics
import sys
import tempfile
import time
import tracemalloc
from collections.abc import Callable
from functools import partial
from pathlib import Path
from typing import TYPE_CHECKING, Any
from unittest.mock import patch

if TYPE_CHECKING:
    from labmoor.controller.identity import Root
    from labmoor.controller.store import Store

SIZES = (10, 100, 1000)
REPEATS = 5
QUANTUM = 100
Record = dict[str, Any]


class CheckFailed(Exception):
    pass


def check(test: object, stage: str) -> None:
    if not test:
        raise CheckFailed(stage)


class Measured(sqlite3.Connection):
    """Count calls and VM progress only. Do not trace expanded SQL or bound values."""

    calls = 0
    ticks = 0

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.set_progress_handler(self.tick, QUANTUM)

    @staticmethod
    def tick() -> int:
        Measured.ticks += 1
        return 0

    def execute(self, *args: Any, **kwargs: Any) -> sqlite3.Cursor:
        Measured.calls += 1
        return super().execute(*args, **kwargs)


def elapsed(start: int) -> float:
    return round((time.perf_counter_ns() - start) / 1_000_000, 3)


def measure(data: Record, name: str, action: Callable[[], Any], *, repeats: int = REPEATS) -> Any:
    """Time reads separately from allocation tracking. Do not replay writes."""
    if repeats == REPEATS:
        action()
    times = []
    for _ in range(repeats):
        start = time.perf_counter_ns()
        action()
        times.append(elapsed(start))
    gc.collect()
    calls, ticks = Measured.calls, Measured.ticks
    tracemalloc.start(1)
    try:
        start = time.perf_counter_ns()
        result = action()
        recorded = elapsed(start)
        peak = tracemalloc.get_traced_memory()[1]
    finally:
        tracemalloc.stop()
    check(Measured.calls > calls, name)
    data[name] = dict(
        ms=statistics.median(times) if times else None,
        traced_ms=recorded,
        peak_bytes=peak,
        execute=Measured.calls - calls,
        ticks=Measured.ticks - ticks,
    )
    return result


def write(service: Store, action: str, **args: Any) -> Record:
    from labmoor.controller import identity, operations

    return operations.handle(service, action, dict(request=identity.new_id(), **args))


def approve(service: Store, project: str, seeds: list[int]) -> Record:
    plan = write(service, "draft", project=project, seeds=seeds, rates=[50, 100], epochs=1)["plan"]
    args = dict(plan=plan["id"], digest=plan["digest"])
    approved = write(service, "approve", **args)["plan"]
    check(approved["state"] == "APPROVED", "approval")
    return args


def run_one(service: Store, expected: str) -> None:
    from labmoor.controller import worker

    task = worker.claim(service)
    if not task or task["id"] != expected:
        raise CheckFailed("claim")
    worker.execute(service, task)


class Study:
    """Each ten-task grid has one cancellation. Retain one queued task across restarts."""

    def __init__(self, service: Store) -> None:
        self.projects = [write(service, "register", name=name)["project"]["id"] for name in "甲乙"]
        grants = [
            write(service, "grant", project=p, role="read", seconds=3600)["grant"]["id"]
            for p in self.projects
        ]
        self.reader = grants[0]
        revoked = write(service, "revoke", grant=grants[1])["grant"]
        check(revoked["revoked"] is not None, "revoke")
        self.pending = ""
        self.reference: list[str] = []
        self.evidence = ""
        self.size = 0

    def grow(self, service: Store, size: int) -> list[str]:
        if self.pending:
            run_one(service, self.pending)
        for offset in range(self.size, size, 10):
            project = self.projects[(offset // 10) % 2]
            plan = approve(service, project, list(range(offset, offset + 5)))
            tasks = [row["id"] for row in write(service, "enqueue", **plan)["tasks"]]
            check(len(set(tasks)) == 10, "grid")
            cancelled = write(service, "cancel", task=tasks[-1])["task"]
            check(cancelled["state"] == "CANCELLED", "cancel")
            for key in tasks[: 8 if offset + 10 == size else 9]:
                run_one(service, key)
            if not self.reference:
                self.reference = tasks[:8] + tasks[-1:]
        self.pending = tasks[8]
        self.size = size
        approve(service, self.projects[0], [500000 + size])
        return tasks[:8] + tasks[-1:]

    def hot(self, service: Store, selection: list[str], metrics: Record) -> Record:
        from labmoor.controller import operations, reports, store

        read = partial(operations.handle, service)
        db = service.db
        size = self.size
        expected = {"SUCCEEDED": size - size // 10 - 1, "CANCELLED": size // 10, "QUEUED": 1}
        report = measure(
            metrics,
            "report_save",
            partial(write, service, "report-save", tasks=selection),
            repeats=0,
        )["report"]
        check(report["format"] == reports.FORMAT, "report_format")
        check(report["rows"] == report["n"] == 8 and report["missing"] == 1, "snapshot")
        before = db.total_changes
        status = measure(metrics, "health", partial(read, "health", {}))
        check({k: v for k, v in status["counts"].items() if v} == expected, "counts")
        check(status["mode"] == "RUNNING", "mode")
        scoped = measure(metrics, "scoped_health", partial(read, "health", {}, self.reader))
        check(sum(scoped["counts"].values()) == 10 * ((size // 10 + 1) // 2), "scope")
        events = measure(metrics, "events", partial(read, "events", dict(latest=True, limit=20)))
        sequence = [item["seq"] for item in events["items"]]
        count = db.execute("SELECT count(*) FROM events").fetchone()[0]
        check(sequence == list(range(count - 19, count + 1)), "events")
        tasks = measure(metrics, "tasks", partial(read, "tasks", dict(limit=20)))
        check(len(tasks["items"]) == min(20, size), "tasks")
        check((tasks["next"] is not None) == (size > 20), "task_page")
        check(tasks["items"][1]["id"] == self.pending, "pending")
        plans = measure(metrics, "plans", partial(read, "plans", dict(limit=20)))
        plan_count = size // 10 + SIZES.index(size) + 1
        check(len(plans["items"]) == min(20, plan_count), "plans")
        check((plans["next"] is not None) == (plan_count > 20), "plan_page")
        comparison = measure(
            metrics, "compare", partial(read, "compare", dict(tasks=self.reference))
        )["report"]
        check(comparison["n"] == 8 and comparison["missing"] == 1, "comparison")
        if self.evidence:
            check(comparison["evidence"] == self.evidence, "changed_reference")
        self.evidence = comparison["evidence"]
        old = measure(metrics, "report", partial(read, "report", dict(report=report["id"])))
        check(old["report"] == report and len(old["tasks"]) == 9, "report")
        check(measure(metrics, "event_chain", partial(store.verify_events, db)) == count, "chain")
        check(db.total_changes == before, "read_mutation")
        ids = db.execute(
            "SELECT count(DISTINCT run),count(DISTINCT attempt),count(DISTINCT seed) FROM tasks"
        ).fetchone()
        check(tuple(ids) == (size, size, size // 2), "distinct")
        check(db.execute("SELECT count(*) FROM plans").fetchone()[0] == plan_count, "plan_count")
        points = db.execute("SELECT count(*) FROM points").fetchone()[0]
        check(points == expected["SUCCEEDED"], "points")
        return dict(counts=expected, plans=plan_count, points=points, events=count)


def restart(root: Root, pending: str, expected: Record) -> None:
    """Reopen, verify the writer and the queue, then stop cleanly. No dispatch threads."""
    from labmoor.controller import operations, store

    with store.authority(root) as service:
        status = operations.handle(service, "health", {})
        check({k: v for k, v in status["counts"].items() if v} == expected, "restart_counts")
        rows = service.db.execute("SELECT id FROM tasks WHERE state='QUEUED'").fetchall()
        check(len(rows) == 1 and rows[0][0] == pending, "restart_queue")


def run(through: int) -> Record:
    from labmoor import __version__
    from labmoor.controller import SCHEMA, identity, store, training

    stages = []
    build = identity.build()
    with (
        tempfile.TemporaryDirectory(prefix="lm-scale-") as temp,
        patch.object(sqlite3, "connect", new=partial(sqlite3.connect, factory=Measured)),
    ):
        root = store.initialize(Path(temp).resolve() / "合成")
        study = None
        for size in SIZES:
            metrics: Record = {}
            with store.authority(root) as service:
                if study is None:
                    study = Study(service)
                start = time.perf_counter_ns()
                selection = study.grow(service, size)
                growth = elapsed(start)
                data = study.hot(service, selection, metrics)
            data["sqlite_bytes"] = root.db.stat().st_size
            cold = measure(metrics, "offline", partial(store.offline, root), repeats=1)
            check(cold["service"] == "STOPPED" and cold["counts"] == data["counts"], "offline")
            check(cold["events"] == data["events"] + 1, "stop")
            measure(
                metrics, "restart", partial(restart, root, study.pending, data["counts"]), repeats=1
            )
            stages.append(dict(tasks=size, growth_ms=growth, metrics=metrics, **data))
            if size == through:
                break
    return dict(
        format="local-controller-scale-1",
        version=__version__,
        schema=SCHEMA,
        build=build,
        source=training.source(),
        platform=sys.platform,
        python=sys.version.split()[0],
        sqlite=sqlite3.sqlite_version,
        hot_repeats=REPEATS,
        vm_quantum=QUANTUM,
        stages=stages,
    )


def plans_only() -> Record:
    """Isolate per-page source reads without generating a second training history."""
    from labmoor.controller import identity, operations, store, training

    original = training.source
    reads = 0

    def observe() -> str:
        nonlocal reads
        reads += 1
        return original()

    with tempfile.TemporaryDirectory(prefix="lm-plans-") as temp:
        root = store.initialize(Path(temp).resolve() / "合成")
        with store.authority(root) as service:
            project = write(service, "register", name="分类")["project"]["id"]
            for seed in range(20):
                write(service, "draft", project=project, seeds=[seed], rates=[50], epochs=1)
            counts, times = [], []
            with patch.object(training, "source", new=observe):
                for _ in range(REPEATS + 1):
                    reads = 0
                    start = time.perf_counter_ns()
                    items = operations.handle(service, "plans", dict(limit=20))["items"]
                    times.append(elapsed(start))
                    counts.append(reads)
                    check(
                        len(items) == 20 and all(p["review_blocker"] is None for p in items),
                        "review",
                    )
            check(min(counts) >= 1, "source_not_rechecked")
    return dict(
        format="local-controller-plan-page-1",
        build=identity.build(),
        python=sys.version.split()[0],
        platform=sys.platform,
        items=20,
        source_reads=counts,
        ms=statistics.median(times[1:]),
    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--through", type=int, choices=SIZES)
    group.add_argument("--plans-only", action="store_true")
    args = parser.parse_args()
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
    try:
        result = plans_only() if args.plans_only else run(args.through)
    except Exception as exc:
        error = str(exc) if isinstance(exc, CheckFailed) else type(exc).__name__
        print(json.dumps({"failed": error}), file=sys.stderr)
        return 1
    print(json.dumps(result, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
