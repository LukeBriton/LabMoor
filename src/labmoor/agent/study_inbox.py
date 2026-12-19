"""Owner-only receipts for exact CPU studies. No delegation keys in the browser."""

from __future__ import annotations

import os
import sqlite3
from pathlib import Path

from ..execution import codec, ledger
from ..private import Problem, Record, require
from ..research import offline
from ..research.exposure import ref
from . import study, study_results, trial


def receipt(home: Path, db: sqlite3.Connection, key: str, handle: str, now: str) -> Record:
    require(handle == study.subject(key), "INVALID_STUDY", 3)
    data = study.load(home, key, active=False)
    history = db.execute(
        "SELECT actor,operation,outcome FROM audit WHERE subject=? ORDER BY rowid LIMIT 3",
        (handle,),
    ).fetchall()
    opened = [(ledger.actor(), study.OPEN, key)]
    closed = history == [*opened, (ledger.actor(), study.CLOSE, "CLOSED")]
    require(closed or history == opened, "STUDY_HISTORY", 5)
    status = (
        "CLOSED" if closed else "ACTIVE" if data["created"] <= now < data["expires"] else "EXPIRED"
    )
    # Older closed receipts did not retain a separate launch cutoff.
    until = data.get("launch_before")
    require(until or closed, "INVALID_STUDY", 3)
    rows = []
    for i, slot in enumerate(data["trials"], 1):
        info, entry = trial.current(db, key, dict(data, launch_before=until or data["created"]), i)
        score = None
        if entry is not None and info["next"] == "ANALYZE":
            try:
                result, _ = study_results.curve(db, entry, data["metric"])
                score = result["score"]
            except (Problem, OSError, TypeError, ValueError, KeyError):
                pass
        rows.append(
            dict(
                trial=i,
                value=info["value"],
                phase=info["phase"],
                run=slot["run"] if entry else None,
                verified=info["verified_files"],
                checks=info["checks_left"],
                score=score,
            )
        )
    cfg = data["settings"]
    return dict(
        handle=handle,
        state=status,
        host=ref("node", cfg["hosts"][0]),
        created=data["created"],
        expires=data["expires"],
        launch_before=until,
        axis=cfg["argv"][data["axis"] - 1],
        metric=data["metric"],
        items=rows,
        cpu=cfg["cpu"],
        memory_mib=cfg["memory_mib"],
        seconds=cfg["seconds"],
    )


def page(home: Path, start: int, count: int, now: str) -> Record:
    rows = []
    failures = 0
    total = 0
    if os.path.lexists(study.directory(home)):
        try:
            with offline.view(home) as db:
                total = db.execute(
                    "SELECT count(*) FROM audit WHERE operation=?", (study.OPEN,)
                ).fetchone()[0]
                for key, handle in db.execute(
                    "SELECT outcome,subject FROM audit WHERE operation=? "
                    "ORDER BY rowid DESC LIMIT ? OFFSET ?",
                    (study.OPEN, count, start),
                ):
                    try:
                        rows.append(receipt(home, db, key, handle, now))
                    except (
                        Problem,
                        OSError,
                        ValueError,
                        TypeError,
                        KeyError,
                        IndexError,
                        RecursionError,
                    ):
                        failures += 1
        except (Problem, sqlite3.Error):
            failures += 1
    return dict(rows=rows, problems=failures, total=total, more=start + count < total)


def revoke(home: Path, handle: str) -> Record:
    codec.sha(handle)
    with offline.view(home) as db:
        rows = db.execute(
            "SELECT outcome FROM audit WHERE subject=? AND actor=? AND operation=? LIMIT 2",
            (handle, ledger.actor(), study.OPEN),
        ).fetchall()
    require(len(rows) == 1 and handle == study.subject(rows[0][0]), "UNKNOWN_SHARE", 3)
    return study.close(home, rows[0][0])
