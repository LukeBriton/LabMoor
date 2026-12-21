"""Offline experiment monitoring shared by the CLI and workbench. No remote calls."""

from __future__ import annotations

import sqlite3
from pathlib import Path

from ..execution import codec
from ..private import Problem, Record
from ..scheduling import spec
from . import launch_view, measurement, offline, organization, records, segments, training
from . import protocol as wire
from .exposure import Catalog


def context(cat: Catalog, plan: Record) -> Record:
    settings = plan["settings"]
    return dict(
        description=cat.title(settings.get("description", "")),
        dataset_label=cat.title(settings.get("dataset_label", "")),
        datasets=[cat.title(r["name"]) for r in settings["references"] if r["kind"] == "dataset"],
        entry=cat.title(settings["entry"]),
    )


def duration(row: Record) -> int | None:
    """Only compare controller timestamps. Terminal entry duration uses remote events."""
    if not row["observed_at"]:
        return None
    span = spec.timestamp(row["observed_at"]) - spec.timestamp(row["created_at"])
    return int(span.total_seconds()) if span.total_seconds() >= 0 else None


def stream(
    entry: Record, name: str, raw: bytes, start: int, blocked: set[str], *, compact: bool = False
) -> Record:
    cursor = entry["copies"].get(name, {})
    sealed: Record = next(
        (f for f in (entry["status"] or {}).get("files", []) if f["name"] == name), {}
    )
    verified = bool(cursor.get("verified"))
    conflict = segments.seal_conflict(cursor, sealed)
    truncated = bool(sealed.get("truncated"))
    size = cursor.get("offset", 0)
    available = sealed.get("bytes") if sealed else cursor.get("available")
    return dict(
        source=name,
        kind="log",
        verified=verified,
        synced_at=cursor.get("synced_at"),
        offset=size,
        available=available,
        truncated=truncated,
        conflict=conflict,
        **training.logs(
            b"" if conflict else raw, start, verified, blocked, compact=compact, truncated=truncated
        ),
    )


def read(
    db: sqlite3.Connection, entry: Record, name: str, blocked: set[str], *, compact: bool
) -> Record:
    cursor = entry["copies"].get(name, {})
    start = max(0, cursor.get("offset", 0) - (65536 if compact else training.WINDOW))
    raw = segments.inspect(db, entry, name, start=start).data
    return stream(entry, name, raw, start, blocked, compact=compact)


def heartbeat(db: sqlite3.Connection, cat: Catalog, entry: Record) -> Record | None:
    """Keep the dashboard small. Never read a terminal collection on the listing path."""
    if entry["phase"] not in records.HELD:
        return None
    fallback = None
    for name in wire.LOGS:
        if not entry["copies"].get(name, {}).get("offset"):
            continue
        try:
            data = read(db, entry, name, cat.blocked, compact=True)
        except Problem:
            # A damaged log must not hide other runs or disable recovery.
            continue
        if data["count"]:
            seen = {k: data[k] for k in ("source", "synced_at", "latest", "scalars", "progress")}
            if data["scalars"]:
                return seen
            if fallback is None or (data["progress"] and not fallback["progress"]):
                fallback = seen
    return fallback


def artifact(entry: Record, name: str, raw: bytes, blocked: set[str]) -> Record | None:
    cursor = entry["copies"].get(name, {})
    if not cursor.get("verified") or not name.endswith((".json", ".csv")):
        return None
    data = training.report(raw, blocked, csv=name.endswith(".csv"))
    if not data:
        return None
    return dict(
        **data,
        kind="report",
        source=name,
        verified=True,
        synced_at=cursor["synced_at"],
        offset=cursor["offset"],
        available=cursor["available"],
        truncated=False,
        conflict=False,
    )


def inspect(home: Path, run: str, *, history: bool = False) -> Record:
    """Summarize the exact locally held Attempt without opening a remote grant."""
    codec.uuid(run)
    cat = Catalog(home)
    with offline.view(home) as db:
        plan, entry = records.load(db, run)
        row = records.describe(plan, entry)
        detail = context(cat, plan)
        notes = organization.lookup(organization.read(db, cat), "run", run)
        sources = [read(db, entry, name, cat.blocked, compact=False) for name in wire.LOGS]
        for name in plan["contract"]["inputs"]["outputs"]:
            cursor = entry["copies"].get(name)
            if (
                not name.endswith((".json", ".csv"))
                or not cat.clean(name)
                or not cursor
                or not cursor["verified"]
                or cursor["offset"] > measurement.LIMIT
            ):
                continue
            raw = segments.inspect(db, entry, name).data
            if result := artifact(entry, name, raw, cat.blocked):
                sources.append(result)
        if not history:
            for source in sources:
                del source["rows"]
        return dict(
            run=run,
            attempt=row["attempt"],
            project=cat.title(row["project"]),
            group=cat.title(row["group"]),
            context=detail,
            note=notes["note"],
            placement=cat.placement(row["placement"]),
            execution=row["execution"],
            observation=row["observation"],
            observed_at=row["observed_at"],
            submitted_at=row["created_at"],
            observed_seconds=duration(row),
            **launch_view.milestones((entry["status"] or {}).get("events", [])),
            sources=sources,
            network=False,
        )


def line(view: Record) -> str:
    """Compact per-round output on the CLI, without raw log fragments."""
    fields = [view["execution"], view["observation"]]
    ctx = view["context"]
    title = ctx["description"] or view["note"] or view["group"]
    fields.append(title)
    if dataset := ctx["dataset_label"] or ", ".join(ctx["datasets"]):
        fields.append(dataset)
    if view["observed_seconds"] is not None:
        fields.append(f"since submission {view['observed_seconds']}s")
    for source in view["sources"]:
        if not source["count"]:
            continue
        sample = source["latest"]
        fields.append(source["source"])
        if sample.get("stage"):
            fields.append(sample["stage"])
        if sample.get("elapsed_seconds") is not None:
            fields.append(f"script {sample['elapsed_seconds']:.6g}s")
        if counter := source["progress"]:
            total = f"/{counter['total']}" if counter["total"] else ""
            fields.append(f"{counter['unit']} {counter['value']}{total}")
        fields.extend(f"{k}={v:.6g}" for k, v in list(sample["metrics"].items())[:10])
    return " · ".join(fields)
