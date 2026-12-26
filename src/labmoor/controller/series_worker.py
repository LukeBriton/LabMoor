"""One repeatable pure verification lane. Input is immutable once queued."""

from __future__ import annotations

from ..execution import codec
from ..private import Record, encode, require
from . import series, series_codec, series_store, store
from .store import DB, Store


def pending(db: DB) -> str | None:
    row = db.execute(
        "SELECT id FROM measurements WHERE state='QUEUED' ORDER BY rowid LIMIT 1"
    ).fetchone()
    return str(row[0]) if row else None


def take(service: Store) -> tuple[Record, bytes] | None:
    with service.transaction() as db:
        if store.mode(db) != "PAUSED" and (key := pending(db)):
            item, data, _ = series_store.snapshot(db, key)
            return item, data
    return None


def publish(service: Store, prior: Record, data: bytes, summary: Record) -> None:
    with service.transaction(write=True) as db:
        item, stored, _ = series_store.snapshot(db, prior["id"])
        require(
            item["state"] == "QUEUED"
            and encode(item) == encode(prior)
            and data == stored
            and summary["rows"] == item["rows"],
            series.CHANGED,
            5,
        )
        item.update(
            state="READY",
            updated=codec.now(),
            revision=item["revision"] + 1,
            receipt=series.receipt(item, summary),
        )
        series_store.change(db, item, "VERIFY", summary=summary)


def consume(service: Store) -> None:
    try:
        while True:
            with service.ready:
                if service.stopping.is_set():
                    return
                job = take(service)
                if job is None:
                    service.ready.wait()
                    continue
            item, data = job
            summary = series_codec.summarize(series_codec.parse(data, item["format"]))
            publish(service, item, data, summary)
            with service.ready:
                service.ready.notify_all()
    except Exception:
        # The queued input remains available for a complete startup audit.
        service.shutdown(failed=True)
