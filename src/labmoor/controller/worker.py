"""Bounded local execution. Each consumer commits the claim before evaluating the first batch."""

from __future__ import annotations

import threading
from collections.abc import Iterator
from contextlib import contextmanager

from ..execution import codec
from ..private import Problem, Record, digest, encode, require
from . import continuation, executor, operations, racing, records, scheduling, series_worker, store
from .records import Scope, task_info
from .store import DB, Store, event

TIME_LIMIT = 120


def transition(db: DB, item: Record, state: str, reason: str | None = None) -> None:
    db.execute(
        "UPDATE tasks SET state=?,reason=?,updated=? WHERE id=?",
        (state, reason, codec.now(), item["id"]),
    )
    event(
        db, "worker", "TASK", project=item["project"], task=item["id"], state=state, evidence=reason
    )


def claim(service: Store) -> Record | None:
    """Skip unsatisfied dependencies. Priority falls back to original insertion order."""
    with service.transaction(write=True) as db:
        mode = store.mode(db)
        if service.stopping.is_set():
            return None
        while True:
            racing.advance(db, service, mode)
            if mode == "PAUSED":
                return None
            before = db.total_changes
            item = _take_ready(db, service.limits["project_workers"])
            if item:
                return item
            if db.total_changes == before:
                break
            # Each unsuccessful pass with writes has permanently blocked queued tasks.
            # Settle their searches and use newly freed queue space before sleeping.
        if (
            mode == "DRAINING"
            and series_worker.pending(db) is None
            and not db.execute(
                "SELECT 1 FROM tasks WHERE state IN (?,?) LIMIT 1", scheduling.ACTIVE
            ).fetchone()
        ):
            db.execute("UPDATE controller SET mode='PAUSED'")
            event(db, "worker", "SERVICE", state="PAUSED", subject=service.instance)
        return None


def _take_ready(db: DB, per_project: int = 16) -> Record | None:
    # A dependency must predate its dependent. Sweep in insertion order to propagate
    # failure through an arbitrarily deep chain even if no other work wakes the queue.
    rows = db.execute(
        "SELECT id,project,dependency,priority FROM tasks WHERE state='QUEUED' ORDER BY rowid"
    ).fetchall()
    busy = {
        row[0]
        for row in db.execute(
            "SELECT project FROM tasks WHERE state IN (?,?) GROUP BY project HAVING count(*)>=?",
            (*scheduling.ACTIVE, per_project),
        )
    }
    ready = []
    waiting = []
    for row in rows:
        if row["dependency"] is not None:
            parent = task_info(db, Scope(), row["dependency"])
            records.check_transitions(db, parent)
            require(parent["project"] == row["project"], "DEPENDENCY_MISMATCH", 5)
            if parent["state"] != "SUCCEEDED":
                if parent["state"] not in records.PENDING:
                    transition(db, dict(row), "BLOCKED", "DEPENDENCY_FAILED")
                else:
                    waiting.append(row)
                continue
        choice = scheduling.current(db, dict(row))
        if not choice["held"] and row["project"] not in busy:
            ready.append(dict(row, priority=choice["priority"]))
    for row in scheduling.order(db, ready):
        item = task_info(db, Scope(), row["id"])
        records.check_transitions(db, item)
        evidence = db.execute(
            "SELECT evidence FROM events WHERE task=? AND kind='TASK' AND state='QUEUED'",
            (item["id"],),
        ).fetchall()
        require(len(evidence) == 1 and evidence[0][0] == digest(item), "INPUT_CHANGED", 3)
        plan = records.plan_info(db, Scope(), item["plan"])
        try:
            operations.check_source(db, item["source"])
            require(plan.get("runtime") == continuation.runtime(), "RUNTIME_CHANGED", 3)
            inherited = continuation.check(db, plan) if "continuation" in plan else None
        except Problem as exc:
            if exc.code not in ("INPUT_CHANGED", "RUNTIME_CHANGED"):
                raise
            transition(db, item, "BLOCKED", exc.code)
            continue
        transition(db, item, "RUNNING")
        if inherited:
            continuation.inherit(db, item, *inherited)
        return item
    # A ready parent can become blocked during its input check. Propagate before sleeping.
    for row in waiting:
        parent = task_info(db, Scope(), row["dependency"])
        if parent["state"] == "BLOCKED":
            transition(db, dict(row), "BLOCKED", "DEPENDENCY_FAILED")
    return None


def persist(service: Store, item: Record, point: Record, checkpoint: Record) -> bool:
    """Seal the point and checkpoint together. A cancel request wins before publication."""
    with service.transaction(write=True) as db:
        key = item["id"]
        row = db.execute("SELECT state,epoch FROM tasks WHERE id=?", (key,)).fetchone()
        if row["state"] == "CANCEL_REQUESTED":
            return False
        require(
            row["state"] == "RUNNING" and point["epoch"] == row["epoch"] + 1, "STALE_ATTEMPT", 5
        )
        require(
            checkpoint["source"] == item["source"] and checkpoint["epoch"] == point["epoch"],
            "CHECKPOINT_CHANGED",
            5,
        )
        continuation.progress(db, item, point, digest(checkpoint))
        db.execute(
            "UPDATE tasks SET epoch=?,updated=?,checkpoint=?,stamp=? WHERE id=?",
            (point["epoch"], codec.now(), encode(checkpoint), digest(checkpoint), key),
        )
        if point["epoch"] == item["epochs"]:
            transition(db, item, "SUCCEEDED")
            return False
        return True


def settle(service: Store, item: Record, failure: str | None = None) -> None:
    """Confirm cancellation only when no child is left for this attempt."""
    with service.transaction(write=True) as db:
        state = db.execute("SELECT state FROM tasks WHERE id=?", (item["id"],)).fetchone()[0]
        if state == "CANCEL_REQUESTED":
            transition(db, item, "CANCELLED", "CANCELLED_BY_OPERATOR")
        else:
            require(state == "RUNNING" and failure is not None, "STALE_ATTEMPT", 5)
            transition(db, item, "FAILED", failure)


def execute(service: Store, item: Record) -> None:
    with service.transaction() as db:
        state = db.execute("SELECT state FROM tasks WHERE id=?", (item["id"],)).fetchone()[0]
        require(state in scheduling.ACTIVE, "STALE_ATTEMPT", 5)
        frame = continuation.frame_for(db, item) if "continuation" in item else None
    if state == "CANCEL_REQUESTED":
        settle(service, item)
        return
    try:
        with executor.classifier(item, frame, timeout=TIME_LIMIT) as stream:
            for point, checkpoint in stream:
                if not persist(service, item, point, checkpoint):
                    break
            else:
                raise Problem(executor.INVALID, 5)
    except Problem as exc:
        # An unconfirmed exit or a storage error requires service recovery, not a verdict.
        if exc.code not in (executor.INVALID, executor.TIMEOUT, executor.EXIT, executor.CHANGED):
            raise
        settle(service, item, exc.code)
        return
    with service.transaction() as db:
        state = db.execute("SELECT state FROM tasks WHERE id=?", (item["id"],)).fetchone()[0]
    if state != "SUCCEEDED":
        settle(service, item)


def consume(service: Store) -> None:
    try:
        while not service.stopping.is_set():
            with service.ready:
                item = claim(service)
                if item is None:
                    if not service.stopping.is_set():
                        service.ready.wait(timeout=racing.next_expiry(service))
                    continue
            execute(service, item)
            with service.ready:
                service.ready.notify_all()
    except Exception:
        # Failure to commit a result is not proof of task failure. Preserve it for recovery.
        service.shutdown(failed=True)


@contextmanager
def running(service: Store) -> Iterator[None]:
    threads: list[threading.Thread] = []
    try:
        for index in range(service.workers):
            thread = threading.Thread(target=consume, args=(service,), name=f"local-cpu-{index}")
            thread.start()
            threads.append(thread)
        thread = threading.Thread(
            target=series_worker.consume, args=(service,), name="local-measurements"
        )
        thread.start()
        threads.append(thread)
        yield
    finally:
        service.shutdown()
        for thread in threads:
            thread.join()
