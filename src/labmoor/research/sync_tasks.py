"""Offline transfer inbox. Saving an exact intent never authorizes a connection."""

from __future__ import annotations

import sqlite3
from pathlib import Path

from ..execution import codec, ledger
from ..private import Problem, Record, decode, encode, require
from . import access, object_ledger, object_reader, offline, records, segments
from . import project_scope as registrations
from . import protocol as wire
from .exposure import Catalog, code, ref

TABLE = "research_sync_intents_v1"
ACTION = "research-sync-intent-v1"
PAGE = 24
FILTERS = (
    "all",
    "pending",
    "partial",
    "saved",
    "verified",
    "analysis",
    "next",
    "issue",
    "checkpoint",
    "artifact",
    "log",
)


def saved(db: sqlite3.Connection) -> dict[str, Record]:
    if not offline.optional(db, TABLE, ACTION):
        return {}
    rows: dict[str, Record] = {}
    actor = ledger.actor()
    changes = db.execute(
        "SELECT subject,actor,outcome FROM audit WHERE operation=? ORDER BY rowid", (ACTION,)
    )
    for key, stamp, body in db.execute(
        "SELECT id,stamp,body FROM research_sync_intents_v1 ORDER BY rowid"
    ):
        value = decode(body)
        codec.fields(value, "version id prior actor at saved")
        codec.sha(key)
        codec.timestamp(value["at"])
        require(
            value["id"] == key
            and value["version"] == 1
            and type(value["saved"]) is bool
            and value["actor"] == actor
            and stamp == wire.h("sync-intent", value)
            and value["prior"] == rows.get(key, {}).get("stamp")
            and changes.fetchone() == (key, actor, stamp),
            "SYNC_HISTORY",
            5,
        )
        rows[key] = dict(stamp=stamp, saved=value["saved"], at=value["at"])
    require(changes.fetchone() is None, "SYNC_HISTORY", 5)
    return rows


def inventory(db: sqlite3.Connection) -> dict[str, Record] | None:
    try:
        inventory = saved(db)
        for key, trace in object_ledger.traces(db).items():
            inventory.setdefault(key, {})["download"] = trace.view()
        return inventory
    except (
        Problem,
        TypeError,
        ValueError,
        KeyError,
        AttributeError,
        OverflowError,
        sqlite3.DatabaseError,
    ):
        return None


def identities(entry: Record) -> dict[str, str]:
    """Only declared logical objects can acquire an intent, even before their first byte."""
    inputs = entry["submission"]["contract"]["inputs"]
    return {
        wire.h("object", [entry["submission_digest"], kind, name]): name
        for kind, names in (
            ("log", wire.LOGS),
            ("artifact", inputs["outputs"]),
            ("checkpoint", inputs["checkpoints"]),
        )
        for name in names
    }


def change(home: Path, run: str, key: str, previous: str | None, keep: bool) -> Record:
    codec.uuid(run)
    codec.sha(key)
    if previous is not None:
        codec.sha(previous)
    require(type(keep) is bool, "INVALID_REQUEST")
    cat = Catalog(home)
    with access.writer(home), records.transaction(home) as db:
        _, entry = records.load(db, run)
        name = identities(entry).get(key)
        require(name and cat.clean(name), "UNKNOWN_OBJECT", 3)
        row = saved(db).get(key, {})
        require(previous == row.get("stamp") and row.get("saved", False) != keep, "SYNC_CHANGED", 3)
        if keep:
            files = (entry["status"] or {}).get("files", [])
            remote: Record = next((item for item in files if item["name"] == name), {})
            local = entry["copies"].get(name, {})
            require(
                entry["phase"] not in ("NOT_SENT", "REJECTED")
                and not local.get("verified")
                and not remote.get("error")
                and not segments.seal_conflict(local, remote)
                and not object_ledger.load(db, run, key).checksum,
                "SYNC_UNAVAILABLE",
                3,
            )
        ledger.ensure(db, "research_sync_intents_v1")
        data = dict(
            version=1, id=key, prior=previous, actor=ledger.actor(), at=codec.now(), saved=keep
        )
        stamp = wire.h("sync-intent", data)
        db.execute("INSERT INTO research_sync_intents_v1 VALUES(?,?,?)", (key, stamp, encode(data)))
        ledger.audit(db, key, ACTION, stamp)
        return dict(saved=keep, stamp=stamp)


def _cursor_conflict(cursor: Record, sealed: Record, limit: int) -> bool:
    """Check only recorded metadata. Full content checks remain explicit."""
    codec.fields(cursor, "offset available sha256 identity verified synced_at")
    codec.sha(cursor["identity"])
    codec.sha(cursor["sha256"])
    codec.timestamp(cursor["synced_at"])
    offset, available = cursor["offset"], cursor["available"]
    require(
        type(offset) is int
        and type(available) is int
        and 0 <= offset <= available <= limit
        and type(cursor["verified"]) is bool,
        "CURSOR_CORRUPT",
        5,
    )
    conflict = segments.seal_conflict(cursor, sealed)
    require(
        not cursor["verified"]
        or (not conflict and not sealed.get("error") and offset == sealed.get("bytes")),
        "CURSOR_CORRUPT",
        5,
    )
    return conflict


def objects(cat: Catalog, entry: Record, tasks: dict[str, Record] | None) -> list[Record]:
    remote = {r["name"]: r for r in (entry["status"] or {}).get("files", [])}
    inputs = entry["submission"]["contract"]["inputs"]
    copies = entry["copies"]
    require(
        type(copies) is dict and copies.keys() <= {*wire.LOGS, *inputs["outputs"]},
        "CURSOR_CORRUPT",
        5,
    )
    # A failed read can cover multiple names. The last error belongs to the run.
    warning = entry.get("error")
    if warning not in ("OUTPUT_CHANGED", "GENERATION_CHANGED"):
        warning = None
    rows = []
    for key, name in identities(entry).items():
        src = remote.get(name, {})
        local = copies.get(name, {})
        kind = (
            "log"
            if name in wire.LOGS
            else "artifact"
            if name in inputs["outputs"]
            else "checkpoint"
        )
        intent = (tasks or {}).get(key, {})
        size = src.get("bytes")
        conflict = False
        if name in copies:
            limit = inputs["log_bytes"] if kind == "log" else inputs["artifact_bytes"]
            conflict = _cursor_conflict(local, src, limit)
        offset = local.get("offset", 0)
        available = local.get("available")
        saved_copy = local.get("verified", False)
        error = code(src.get("error"))
        analysis = None
        if kind in ("log", "artifact"):
            remaining = size - offset if size is not None and not error and not conflict else None
            analysis = dict(
                offset=offset,
                remaining=remaining,
                verified=saved_copy,
                next_bytes=min(remaining, wire.CHUNK) if remaining is not None else None,
                warning=None if saved_copy else warning,
            )
        transfer = intent.get("download") or {}
        stored = transfer.get("offset", 0)
        verified = saved_copy or bool(transfer.get("checksum"))
        offset = max(offset, stored)
        if not verified and conflict:
            error = "OUTPUT_CHANGED"
        if error or entry["phase"] in ("NOT_SENT", "REJECTED"):
            state = "UNAVAILABLE"
        elif verified:
            state = "VERIFIED"
        elif stored:
            state = "PARTIAL" if stored < size else "AWAITING_VERIFICATION"
        elif kind == "checkpoint" and src:
            state = "INDEXED"
        elif local:
            state = "PARTIAL" if size is None or offset < size else "AWAITING_VERIFICATION"
        elif src:
            state = "PENDING"
        else:
            state = "UNSEALED"
        pending = max(0, size - offset) if size is not None and not error else None
        rows.append(
            dict(
                key=key,
                kind=kind,
                name=cat.title(name),
                bytes=size,
                identity=src.get("identity"),
                sha256=src.get("sha256"),
                can_locate=kind == "checkpoint"
                and cat.clean(name)
                and bool(src.get("identity"))
                and not error,
                # Only an independently verified text cursor supplies analysis data.
                # A raw range replica may already account for every byte.
                can_collect=cat.clean(name)
                and kind in ("log", "artifact")
                and bool(src)
                and not error
                and not conflict
                and not saved_copy,
                offset=offset,
                available=available,
                pending=pending,
                verified_bytes=offset if verified else stored,
                verified=verified,
                saved_copy=saved_copy,
                analysis=analysis,
                download=transfer or None,
                can_download=tasks is not None
                and not verified
                and not error
                and cat.clean(name)
                and kind in ("checkpoint", "artifact")
                and size is not None
                and stored < size <= object_reader.LIMIT
                and entry["phase"] in records.DONE,
                can_finalize=stored > 0 and stored == size and not transfer.get("checksum"),
                can_check=stored > 0,
                state=state,
                truncated=src.get("truncated"),
                error=error,
                synced_at=transfer.get("at") or local.get("synced_at"),
                saved=bool(intent.get("saved")),
                saved_at=intent.get("at"),
                stamp=intent.get("stamp"),
                can_save=tasks is not None
                and cat.clean(name)
                and state not in ("UNAVAILABLE", "VERIFIED"),
                can_read=cat.clean(name)
                and state != "UNAVAILABLE"
                and not conflict
                and (kind == "log" or (kind == "artifact" and bool(src))),
                indexed=kind == "checkpoint" and bool(src.get("identity")) and not error,
            )
        )
    return rows


def progress(items: list[Record]) -> Record:
    verified = sum(int(r["verified"]) for r in items)
    partial = sum(r["state"] in ("PARTIAL", "AWAITING_VERIFICATION") for r in items)
    unavailable = sum(r["state"] == "UNAVAILABLE" for r in items)
    indexed = sum(int(r["state"] == "INDEXED") for r in items)
    pending = len(items) - verified - unavailable - indexed
    return dict(
        total=len(items),
        verified=verified,
        partial=partial,
        indexed=indexed,
        unavailable=unavailable,
        pending=pending,
        saved=sum(r["saved"] and not r["verified"] for r in items),
        verified_bytes=sum(r["verified_bytes"] for r in items),
        pending_bytes=sum(r["pending"] or 0 for r in items),
        unknown_sizes=sum(r["pending"] is None and r["state"] != "UNAVAILABLE" for r in items),
        complete=bool(items) and verified == len(items),
    )


def matches(item: Record, mode: str) -> bool:
    if mode == "saved":
        return bool(item["saved"] and not item["verified"])
    if mode == "verified":
        return bool(item["verified"])
    if mode == "analysis":
        analysis = item["analysis"]
        return bool(
            analysis and not analysis["verified"] and (item["download"] or {}).get("checksum")
        )
    if mode == "pending":
        return not item["verified"] and item["state"] != "UNAVAILABLE"
    if mode == "partial":
        return item["state"] in ("PARTIAL", "AWAITING_VERIFICATION")
    if mode == "issue":
        return item["state"] == "UNAVAILABLE" or bool(item["truncated"] or item["last_error"])
    return mode in ("all", item["kind"])


def listing(
    home: Path,
    mode: str,
    page: int,
    run: str | None = None,
    *,
    project_scope: str | None = None,
    project: str | None = None,
) -> Record:
    """Return bounded index facts only. Verified means recorded at last complete read."""
    from . import sync_batch
    from .views import recovery_error

    require(mode in FILTERS, "INVALID_REQUEST")
    codec.integer(page, 0, 2**31 - 1)
    if run is not None:
        codec.uuid(run)
    if project_scope is not None:
        codec.sha(project_scope)
        require(project is None, "INVALID_REQUEST")
    scoped = []
    checked: dict[str, str | None] = {}
    with offline.view(home) as db:
        cat = Catalog(home)
        if project is not None:
            project_scope = next(
                (
                    p["project_scope"]
                    for p in registrations.visible(db, cat)
                    if p["name"] == project
                ),
                None,
            )
            require(project_scope is not None, "PROJECT_CHANGED", 3)
        known = project_scope is None or project is not None
        tasks = inventory(db)
        for key in [run] if run else records.keys(db):
            plan, entry = records.load(db, key)
            identity = registrations.historical(db, cat, plan)
            if project_scope is not None and identity != project_scope:
                require(run is None, "PROJECT_CHANGED", 3)
                continue
            known = True
            error = recovery_error(db, home, plan, checked)
            for item in objects(cat, entry, tasks):
                item.update(
                    run=key,
                    attempt=plan["attempt"],
                    host=ref("node", plan["placement"]["host"]),
                    project=cat.title(plan["settings"]["project"]),
                    project_scope=identity,
                    group=cat.title(plan["settings"]["group"]),
                    last_error=code((item["download"] or {}).get("error") or entry["error"])
                    if not item["verified"]
                    else None,
                    recovery_error=error,
                    can_download=item["can_download"] and not error,
                    can_read=item["can_read"]
                    and not item["saved_copy"]
                    and not error
                    and entry["phase"] not in ("PREPARING", "IN_FLIGHT", "AMBIGUOUS"),
                    can_collect=entry["phase"] in records.DONE
                    and not error
                    and item["can_collect"],
                )
                scoped.append(item)
        if not known:
            require(
                any(p["project_scope"] == project_scope for p in registrations.visible(db, cat)),
                "PROJECT_CHANGED",
                3,
            )
    batch, advice = sync_batch.recommend(scoped) if tasks is not None else ([], None)
    rows = batch if mode == "next" else [item for item in scoped if matches(item, mode)]
    counts = {
        name: sum(matches(item, name) for item in scoped) for name in FILTERS if name != "next"
    }
    counts["next"] = len(batch)
    # Never split a proposed set across pages or attach the summary to unrelated rows.
    page_size = 3 if mode == "next" else PAGE
    limit = max(0, (len(rows) - 1) // page_size)
    current = min(page, limit)
    return dict(
        items=rows[current * page_size : (current + 1) * page_size],
        **({"recommendation": advice} if mode == "next" else {}),
        mode=mode,
        page=current,
        last=limit,
        count=len(rows),
        counts=counts,
        totals=progress(scoped),
        run=run,
        project_scope=project_scope,
        available=tasks is not None,
    )
