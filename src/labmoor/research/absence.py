"""Two decisions for a pinned, pre-protocol disconnect. Never resubmit a lost RPC."""

from __future__ import annotations

import sqlite3
from pathlib import Path

from ..execution import codec
from ..private import Problem, Record, decode, digest, encode, require
from ..scheduling import spec
from . import absence_evidence as evidence
from . import (
    absence_site,
    access,
    deployment,
    offline,
    physical,
    records,
    refusals,
    survey,
    verification,
)
from . import protocol as wire
from .absence_evidence import ensure

INVALID = evidence.INVALID

MAX_AGE = 300


def command() -> str:
    program = Path(physical.__file__).read_text(encoding="utf-8")
    program += "\n" + Path(absence_site.__file__).read_text(encoding="utf-8")
    return survey.fixed(program + "\nsite_main()\n")


def epoch(value: str) -> int:
    return int(spec.timestamp(value).timestamp())


def request(item: Record, details: Record) -> Record:
    return dict(
        operation="inspect-absence",
        args=dict(run=details["run"]),
        host=item["host"],
        binding=item["binding"],
        actions=["absence"],
        seconds=0,
        recovery=details["attempt"],
        details=details,
        scope=wire.h("inspect-absence", details),
    )


def query(item: Record, details: Record) -> Record:
    return dict(
        version=refusals.ABSENCE,
        target=item["target"],
        proof=digest(item["proof"]),
        attempt=details["attempt"],
        expires=epoch(details["submit_expires"]),
        evidence=digest(details),
    )


def answer(raw: bytes, body: Record, start: str, finish: str) -> int:
    value = decode(raw)
    when = value.get("server_time")
    ensure(
        type(when) is int
        and raw
        == encode(
            dict(version=refusals.ABSENCE, request=digest(body), absent=True, server_time=when)
        )
        + b"\n"
        and epoch(start) >= body["expires"] + 60
        and when >= body["expires"] + 60
        and epoch(start) - 15 <= when <= epoch(finish) + 15
    )
    assert isinstance(when, int)
    return when


def chain(
    home: Path, db: sqlite3.Connection, plan: Record, entry: Record, *, archived: bool = False
) -> tuple[Record, Record, list[evidence.Call], int]:
    run = plan["run"]
    prior = refusals.before(entry) if archived else entry
    ensure(
        prior["phase"] == "AMBIGUOUS"
        and prior["status"] is None
        and prior["error"] == "RUNNER_UNAVAILABLE"
        and prior["cancel"] is None
        and prior["copies"] == {}
        and len(plan["placement"]["devices"]) == 1
        and prior["submission"]["contract"]["gpu"]
        and not db.execute("SELECT 1 FROM research_segments WHERE run=?", (run,)).fetchone()
    )
    item = deployment.load(db, plan["deployment"])
    ensure(
        item["state"] == "VERIFIED"
        and item["version"] == deployment.LEGACY
        and item["target"]["runner"] == deployment.LEGACY_SHA
        and deployment.supported(item)
        and item["bootstrap"] == digest(deployment.command())
        and item["host"]
        == db.execute(
            "SELECT host FROM research_deployments WHERE id=?", (plan["deployment"],)
        ).fetchone()[0]
    )
    deployment.association(plan, item)
    verification.approval(db, home, prior, item)
    verification.archive(home, item)
    verification.preflight(prior, plan["contract"])
    verification.source(home, plan)
    refusals.history(db, entry, refusals.NOT_SENT, final=archived)
    host = None if archived else deployment.recovery_target(home, db, item)
    known = entry["refusal"]["journals"] if archived else None
    rows = evidence.calls(home, db, item, prior, known, archived=archived)
    first = next((j for j, c in enumerate(rows) if c.intent["operation"] == "absence"), len(rows))
    original = evidence.original(home, db, host, item, plan, prior, rows[:first])
    details = dict(
        run=run,
        attempt=plan["attempt"],
        state=digest(prior),
        runner=item["target"]["runner"],
        deployment=digest(item),
        submit_expires=prior["submission"]["expires"],
        launch_revoked=original["launch"]["revoked"],
        status_checked=original["status_checked"],
        evidence=digest(original),
        program=digest(command()),
    )
    checked = 0
    revoked = original["statuses"][-1]["revoked"]
    for call in rows[first:]:
        # A fresh check cannot be reused as authority for a second query. An expired,
        # previously conclusive check may be superseded in another terminal review.
        ensure(
            call.intent["operation"] == "absence"
            and epoch(call.intent["at"]) > checked + MAX_AGE
            and call.intent["at"] >= revoked
        )
        receipt = evidence.permission(home, db, [call], request(item, details))
        revoked = receipt["revoked"]
        body = query(item, details)
        response = wire.unb64(call.envelope["stdout"]["base64"], 512)
        evidence.check(call, host, command(), encode(body), response)
        answer(response, body, call.intent["at"], call.finished)
        checked = epoch(call.finished)
        details["evidence"] = digest([details["evidence"], receipt, call.stamp()])
    return item, details, rows, checked


def review(home: Path, run: str) -> tuple[Record, Record]:
    codec.uuid(run)
    try:
        with offline.view(home) as db:
            plan, entry = records.load(db, run)
            item, details, rows, checked = chain(home, db, plan, entry)
            now = epoch(codec.now())
            ensure(
                now >= epoch(details["submit_expires"]) + 60
                and now >= epoch(details["status_checked"])
                and now > checked + MAX_AGE
                and len(rows) < 64
            )
            return item, details
    except Problem:
        raise
    except (*verification.DAMAGED, sqlite3.Error) as exc:
        raise Problem(INVALID, 5) from exc


def authorize(
    db: sqlite3.Connection,
    grant: Record,
    key: str,
    attempt: str | None,
    program: str,
    payload: bytes,
) -> None:
    """One immutable site program and one request per independent terminal decision."""
    ensure(
        attempt
        and attempt == grant["recovery"]
        and grant["actions"] == ["absence"]
        and program == command()
        and not db.execute("SELECT 1 FROM research_calls WHERE grant_id=?", (key,)).fetchone()
    )
    row = db.execute("SELECT id FROM research_runs WHERE attempt=?", (attempt,)).fetchone()
    ensure(row)
    plan, entry = records.load(db, row[0])
    item = deployment.load(db, plan["deployment"])
    raw = db.execute(
        "SELECT body FROM research_decisions WHERE digest=?", (grant["authority"],)
    ).fetchone()
    ensure(raw)
    details = decode(raw[0])["review"]["request"]["details"]
    expected = request(item, details)
    evidence.mandate(db, key, grant, expected)
    ensure(
        entry["phase"] == "AMBIGUOUS"
        and entry["error"] == "RUNNER_UNAVAILABLE"
        and details["run"] == plan["run"]
        and details["attempt"] == attempt
        and details["state"] == digest(entry)
        and details["program"] == digest(program)
        and details["deployment"] == digest(item)
        and grant["scope"] == expected["scope"]
        and grant["binding"] == item["binding"]
        and grant["host"] == item["host"]
        and payload == encode(query(item, details))
    )


def inspect(home: Path, req: Record, key: str) -> Record:
    item, details = review(home, req["args"]["run"])
    ensure(encode(req) == encode(request(item, details)))
    with offline.view(home) as db:
        host = deployment.recovery_target(home, db, item)
    body = query(item, details)
    start = codec.now()
    raw = access.exchange(
        home,
        host,
        key,
        "absence",
        req["scope"],
        command(),
        encode(body),
        attempt=details["attempt"],
        timeout=35,
    )
    when = answer(raw, body, start, codec.now())
    return dict(absent=True, server_time=when, run=details["run"], released=False)


def prove(
    home: Path, db: sqlite3.Connection, plan: Record, entry: Record, *, archived: bool = False
) -> tuple[Record, Record]:
    _, details, rows, checked = chain(home, db, plan, entry, archived=archived)
    ensure(checked and (archived or 0 <= epoch(codec.now()) - checked <= MAX_AGE))
    prior = refusals.before(entry) if archived else entry
    proof = dict(
        version=refusals.ABSENCE,
        code=refusals.NOT_SENT,
        prior_error=prior["error"],
        prior_state=digest(prior),
        call=digest(rows[2].intent),
        journal=rows[2].journal,
        envelope=digest(rows[2].envelope),
        response=details["evidence"],
        journals=[row.journal for row in rows],
    )
    if archived:
        ensure(entry["refusal"] == proof)
    facts = dict(
        version=refusals.ABSENCE,
        run=plan["run"],
        attempt=plan["attempt"],
        phase=entry["phase"],
        code=refusals.NOT_SENT,
        gpu_count=1,
        submit_expires=details["submit_expires"],
        launch_revoked=details["launch_revoked"],
        status_checked=details["status_checked"],
        site_checked=rows[-1].finished,
        submission=prior["submission_digest"],
        plan=prior["submission"]["plan"],
        evidence=digest(proof),
        release="compute-only",
        remote=False,
    )
    return dict(**facts, confirm=wire.h("reconcile-absence", facts)), proof


def reconcile(home: Path, run: str, confirm: str | None) -> Record:
    codec.uuid(run)
    home = home.absolute()
    try:
        if confirm is None:
            with offline.view(home) as db:
                plan, entry = records.load(db, run)
                summary, _ = prove(home, db, plan, entry)
                return dict(summary, released=False)
        codec.sha(confirm)
        with access.writer(home), records.transaction(home) as db:
            plan, entry = records.load(db, run)
            summary, proof = prove(home, db, plan, entry)
            require(confirm == summary["confirm"], "APPROVAL_MISMATCH", 3)
            refusals.save(db, entry, proof)
            return dict(summary, phase="REJECTED", released=True)
    except Problem:
        raise
    except (*verification.DAMAGED, sqlite3.Error) as exc:
        raise Problem(INVALID, 5) from exc
