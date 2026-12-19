"""An explicit one-object lease. A ticket advances by at most one bounded connection."""

from __future__ import annotations

import sqlite3
import time
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from .. import state
from ..execution import codec
from ..private import Problem, Record, decode, digest, encode, require
from . import (
    access,
    checkpoint_claim,
    deployment,
    object_audit,
    object_files,
    object_ledger,
    object_reader,
    object_wire,
    records,
)
from . import protocol as wire
from .exposure import Catalog
from .object_ledger import Trace

ROUNDS = 16
SECONDS = 180


def selected(db: sqlite3.Connection, run: str, key: str) -> tuple[Record, Record, Record, Trace]:
    trace = object_ledger.load(db, run, key)
    plan, entry = records.load(db, run)
    require(entry["phase"] in records.DONE and entry["status"], "NOT_TERMINAL", 3)
    install = deployment.load(db, plan["deployment"])
    deployment.association(plan, install)
    for item in entry["status"]["files"]:
        if wire.h("object", [entry["submission_digest"], item["kind"], item["name"]]) != key:
            continue
        require(
            item["kind"] in ("checkpoint", "artifact")
            and not item["error"]
            and 0 < item["bytes"] <= object_reader.LIMIT,
            "OBJECT_UNAVAILABLE",
            3,
        )
        if trace.parts:
            req = trace.parts[0]["request"]
            require(
                trace.item == item
                and req["ref"] == wire.reference(entry["submission"])
                and req["events"] == digest(entry["status"]["events"])
                and req["target"] == install["target"]
                and req["proof"] == digest(install["proof"]),
                "OBJECT_HISTORY",
                5,
            )
        return install, entry, item, trace
    raise Problem("UNKNOWN_OBJECT", 3)


def review(home: Path, args: Record) -> tuple[Record, Record]:
    codec.fields(args, "run key")
    with records.browse(home) as db:
        install, entry, item, trace = selected(db, args["run"], args["key"])
        deployment.recovery_target(home, db, install)
        checkpoint_claim.expected(db, entry, item)
    require(Catalog(home).clean(item["name"]), "PRIVATE_INPUT", 3)
    require(
        not trace.checksum and not entry["copies"].get(item["name"], {}).get("verified"),
        "ALREADY_VERIFIED",
        3,
    )
    size = item["bytes"]
    remaining = size - trace.offset
    require(remaining > 0, "LOCAL_FINALIZE_REQUIRED", 3)
    object_files.available(home, trace.key, size, trace.offset)
    chunk = object_reader.RANGE
    request = object_wire.request(install, entry, item, trace.offset, trace.source)
    window = dict(
        rounds=min(ROUNDS, (remaining + chunk - 1) // chunk),
        interval=0,
        seconds=SECONDS,
        chunk=chunk,
        bytes=min(remaining, ROUNDS * chunk),
    )
    details = dict(
        run=trace.run,
        attempt=entry["submission"]["attempt"],
        key=trace.key,
        state=digest(entry),
        prior=trace.prior,
        source=trace.source,
        offset=trace.offset,
        item=item,
        window=window,
        submission=entry["submission_digest"],
        proof=request["proof"],
        events=request["events"],
        version=object_reader.VERSION,
        command=digest(object_wire.command()),
    )
    return install, details


def publish(home: Path, trace: Trace, item: Record, reference: str | None) -> str:
    require(trace.offset == item["bytes"] and not trace.checksum, "INCOMPLETE_DOWNLOAD", 3)
    if trace.sealed is None:
        sealed = object_files.assemble(home, trace.key, item, trace.parts, reference=reference)
        with records.transaction(home) as db:
            object_ledger.save(db, trace, "SEALED", sealed)
    else:
        trace.verify(home)
        sealed = trace.sealed
        checkpoint_claim.compare(reference, sealed["sha256"])
    object_files.release(home, trace.key, trace.offset, sealed)
    checksum = str(sealed["sha256"])
    with records.transaction(home) as db:
        object_ledger.save(db, trace, "VERIFIED", dict(sha256=checksum))
    return checksum


def local(home: Path, run: str, key: str, *, finish: bool) -> Record:
    """Independent local recheck or recovery of a fully persisted range set. Never opens SSH."""
    with access.writer(home):
        with records.browse(home) as db:
            _, entry, item, trace = selected(db, run, key)
            reference = checkpoint_claim.expected(db, entry, item)
        require(trace.parts, "INCOMPLETE_DOWNLOAD", 3)
        if finish:
            publish(home, trace, item, reference)
        else:
            trace.verify(home)
            if trace.checksum:
                checkpoint_claim.compare(reference, trace.checksum)
        return dict(
            key=key,
            run=run,
            verified=bool(trace.checksum),
            metrics_matched=bool(trace.checksum and reference),
            bytes=trace.offset,
            sha256=trace.checksum,
            location="research/downloads/" + key + "/verified.bin" if trace.checksum else None,
        )


@dataclass
class Download:
    grant: str
    scope: str
    expected: str
    ticket: str
    run: str
    key: str
    prior: str | None
    until: datetime
    deadline: float
    rounds: int
    budget: int
    offset: int
    size: int
    command: str
    count: int = 0
    total: int = 0

    def expired(self) -> bool:
        return state.now() >= self.until or time.monotonic() >= self.deadline

    def view(self, outcome: str) -> Record:
        return dict(
            run=self.run,
            key=self.key,
            mode="download",
            completed=self.count,
            bytes=self.total,
            offset=self.offset,
            size=self.size,
            rounds=self.rounds,
            ticket=self.ticket if outcome == "CONTINUE" else None,
            interval=0,
            expires=self.until.isoformat(),
            outcome=outcome,
        )

    def note(self, home: Path, action: str, error: str | None = None) -> None:
        with access.writer(home), records.transaction(home) as db:
            trace = object_ledger.load(db, self.run, self.key)
            if trace.prior == self.prior and not trace.checksum:
                data = (
                    dict(error=error if error and wire.CODE.fullmatch(error) else "LOCAL_ERROR")
                    if error
                    else {}
                )
                object_ledger.save(db, trace, action, data)
                self.prior = trace.prior

    def advance(self, home: Path) -> str:
        require(not self.expired() and self.count < self.rounds, "SERIES_EXPIRED", 3)
        with access.writer(home):
            with records.browse(home) as db:
                install, entry, item, trace = selected(db, self.run, self.key)
                require(
                    trace.prior == self.prior
                    and self.expected == digest(entry)
                    and trace.offset == self.offset
                    and item["bytes"] == self.size,
                    "REVIEW_REQUIRED",
                    3,
                )
                host = deployment.recovery_target(home, db, install)
                attempt = entry["submission"]["attempt"]
                grant = access.check(
                    db, home, host, self.grant, "download", self.scope, attempt, 90
                )
                require(
                    grant["recovery"] == attempt and grant["actions"] == ["download"],
                    "APPROVAL_MISMATCH",
                    3,
                )
                calls = db.execute(
                    "SELECT intent,outcome FROM research_calls WHERE grant_id=? "
                    "ORDER BY rowid LIMIT 17",
                    (self.grant,),
                ).fetchall()
                require(
                    len(calls) == self.count
                    and all(
                        outcome == "TRANSPORT_OK" and digest(decode(raw)) == part["call"]
                        for (raw, outcome), part in zip(
                            calls, trace.parts[len(trace.parts) - self.count :], strict=True
                        )
                    ),
                    "SERIES_CLOSED",
                    3,
                )
            req = object_wire.request(install, entry, item, trace.offset, trace.source)
            command = object_wire.command()
            require(
                digest(command) == self.command and self.total + req["length"] <= self.budget,
                "APPROVAL_MISMATCH",
                3,
            )
            if not self.count:
                trace.verify(home)
            object_files.available(home, self.key, self.size, trace.offset)
            require(not self.expired(), "SERIES_EXPIRED", 3)
            raw = access.exchange(
                home,
                host,
                self.grant,
                "download",
                self.scope,
                command,
                encode(req) + b"\n",
                attempt=attempt,
                timeout=90,
                object_limit=req["length"] + object_reader.HEADER,
            )
            meta, _ = object_wire.response(req, raw)
            del raw, _
            require(not self.expired(), "SERIES_EXPIRED", 3)
            with records.transaction(home) as db:
                access.check(db, home, host, self.grant, "download", self.scope, attempt)
                row = db.execute(
                    "SELECT intent,outcome FROM research_calls WHERE grant_id=? "
                    "ORDER BY rowid DESC LIMIT 1",
                    (self.grant,),
                ).fetchone()
                require(row and row[1] == "TRANSPORT_OK", "TRANSPORT_EVIDENCE", 5)
                intent = decode(row[0])
                part = dict(id=intent["id"], call=digest(intent), request=req, response=meta)
                object_audit.authorized(db, part)
                object_files.block(home, part)
                object_ledger.save(db, trace, "RANGE", part)
            self.count += 1
            self.total += req["length"]
            self.offset, self.prior = trace.offset, trace.prior
            if trace.offset == self.size:
                try:
                    with records.browse(home) as db:
                        reference = checkpoint_claim.expected(db, entry, item)
                    publish(home, trace, item, reference)
                finally:
                    self.prior = trace.prior
                return "VERIFIED"
            return "LIMIT" if self.count == self.rounds else "CONTINUE"
