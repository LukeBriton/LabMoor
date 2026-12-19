"""Local CLI only. Bind an exact preview to selected records without publishing anything."""

from __future__ import annotations

import os
import re
import sqlite3
from datetime import UTC, datetime, timedelta
from pathlib import Path

from .. import state
from ..execution import codec
from ..private import Record, digest, encode, require
from ..research import access, limits, measurement, offline, records, segments, telemetry
from ..snapshot import policy
from . import briefs

REVIEW = timedelta(minutes=5)


def report(db: sqlite3.Connection, entry: Record, include: bool) -> tuple[str, Record]:
    if not include:
        return "OMITTED", {}
    if entry["phase"] != "SUCCEEDED":
        return "NOT_SUCCESSFUL", {}
    reports = []
    for name in entry["submission"]["contract"]["inputs"]["outputs"]:
        cursor = entry["copies"].get(name)
        if (
            not name.endswith(".json")
            or not cursor
            or not cursor["verified"]
            or cursor["offset"] > measurement.LIMIT
        ):
            continue
        source = segments.inspect(db, entry, name)
        report = telemetry.metric(source.data)
        if not report or report["origin"] != "summary":
            continue
        if report["warnings"]:
            return "CONFLICT", {}
        summary = {
            key: v
            for key, v in report["values"].items()
            if key in briefs.FIELDS and briefs.number(key, v)
        }
        if summary:
            reports.append(dict(source=name, values=report["values"], scores=summary))
    if len(reports) != 1:
        return ("MULTIPLE" if reports else "MISSING"), {}
    return "REPORTED", reports[0]


def selected(db: sqlite3.Connection, entry: Record, include: bool) -> tuple[str, Record]:
    status, data = report(db, entry, include)
    return status, data.get("scores", {})


def snapshot(home: Path, keys: list[str], scores: bool, start: datetime) -> Record:
    require(
        type(scores) is bool and type(keys) is list and 1 <= len(keys) <= briefs.LIMIT,
        "INVALID_BRIEF",
    )
    for key in keys:
        codec.uuid(key)
    require(len(set(keys)) == len(keys), "DUPLICATE_RUN")
    items = []
    scope = []
    with offline.view(home) as db:
        for index, key in enumerate(keys, 1):
            plan, entry = records.load(db, key)
            details = records.describe(plan, entry)
            scope.append([key, records.plan_digest(plan), digest(entry)])
            status = entry["status"] or {}
            files = status.get("files", [])
            verified = 0
            for name, cursor in entry["copies"].items():
                if cursor["verified"]:
                    segments.inspect(db, entry, name, stop=0)
                    verified += 1
            choice, values = selected(db, entry, scores)
            items.append(
                dict(
                    index=index,
                    phase=entry["phase"],
                    execution=details["execution"],
                    observed_at=details["observed_at"],
                    reconcile=limits.uncertain(entry, start.isoformat()),
                    verified_files=verified,
                    remote_checkpoints=sum(
                        f["kind"] == "checkpoint" and not f["error"] for f in files
                    ),
                    unavailable=sum(bool(f["error"]) for f in files),
                    score_status=choice,
                    scores=values,
                )
            )
    return dict(
        version=1,
        owner=briefs.owner(home),
        scope=digest([scores, scope]),
        created=start.isoformat(),
        expires=(start + briefs.TTL).isoformat(),
        items=items,
    )


def review(home: Path, keys: list[str], scores: bool, confirm: str | None) -> Record:
    start = state.now()
    if confirm is not None:
        require(re.fullmatch(r"\d{10}\.[0-9a-f]{64}", confirm), "REVIEW_REQUIRED", 3)
        start = datetime.fromtimestamp(int(confirm[:10]), UTC)
        require(start <= state.now() < start + REVIEW, "APPROVAL_EXPIRED", 3)
    data = snapshot(home, keys, scores, start)
    view = briefs.visible(data, home)
    stamp = str(int(start.timestamp())) + "." + digest(["brief-review", data])
    if confirm is None:
        return dict(
            saved=False,
            preview=view,
            confirm=stamp,
            review_until=(start + REVIEW).isoformat(),
            warning="REVIEW_BEFORE_SHARING_WITH_MODEL",
        )
    require(confirm == stamp, "REVIEW_REQUIRED", 3)
    key = digest(data)
    with access.writer(home):
        require(start <= state.now() < start + REVIEW, "APPROVAL_EXPIRED", 3)
        current = snapshot(home, keys, scores, start)
        require(digest(current) == key, "REVIEW_REQUIRED", 3)
        folder = policy.folder(home.absolute(), "research", "briefs")
        require(not os.path.lexists(folder / (key + ".closed")), "BRIEF_CLOSED", 3)
        raw = encode(data)
        require(len(raw) <= briefs.MAX_BYTES, "FILE_LIMIT", 5)
        require(start <= state.now() < start + REVIEW, "APPROVAL_EXPIRED", 3)
        policy.publish(folder / (key + ".json"), raw)
        require(briefs.load(home, key) == view, "INVALID_BRIEF", 3)
    return dict(saved=True, brief=key, expires=data["expires"])


def revoke(home: Path, key: str) -> Record:
    codec.sha(key)
    with access.writer(home):
        folder = briefs.folder(home)
        policy.tree(folder)
        closed = folder / (key + ".closed")
        if not os.path.lexists(closed):
            policy.plain(folder / (key + ".json"))
            policy.publish(closed, encode(dict(closed=codec.now())))
    return dict(closed=True)
