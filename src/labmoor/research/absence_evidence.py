"""Local replay of a single original submit, status attempts, and site inspections."""

from __future__ import annotations

import os
import re
import sqlite3
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path

from .. import transport
from ..execution import codec, ledger
from ..inventory import Host
from ..private import Record, decode, digest, encode, require
from ..scheduling import spec
from ..snapshot import policy
from . import deployment, refusals
from . import protocol as wire

INVALID = "ABSENCE_UNPROVEN"


def ensure(ok: object) -> None:
    require(ok, INVALID, 5)


@dataclass(frozen=True)
class Call:
    intent: Record
    result: str
    size: int | None
    finished: str
    journal: str
    envelope: Record
    opened: int
    closed: int

    def stamp(self) -> str:
        return digest(
            [self.intent, self.result, self.size, self.finished, self.journal, self.envelope]
        )


def audit(db: sqlite3.Connection, key: str, *rows: tuple[str, str]) -> list[tuple[int, str]]:
    found = db.execute(
        "SELECT rowid,at,actor,operation,outcome FROM audit WHERE subject=? ORDER BY rowid", (key,)
    ).fetchall()
    actor = ledger.actor()
    ensure([row[2:] for row in found] == [(actor, name, value) for name, value in rows])
    stamps = [(row[0], row[1]) for row in found]
    previous = ""
    now = codec.now()
    for _, at in stamps:
        codec.timestamp(at)
        ensure(previous <= at <= now)
        previous = at
    return stamps


def find(home: Path, attempt: str, ids: set[str]) -> dict[str, str]:
    """Transport filenames are independent UUIDs. Inspect bounded records in one pass."""
    root = home / "transport"
    policy.tree(root)
    marker = attempt.encode("ascii")
    found: dict[str, str] = {}
    with os.scandir(root) as paths:
        for path in paths:
            if not re.fullmatch(r"[a-f0-9-]{36}\.json", path.name):
                continue
            if path.stat(follow_symlinks=False).st_size > refusals.LIMIT:
                continue
            raw = policy.stable(root / path.name, refusals.LIMIT)
            if marker not in raw:
                continue
            ctx = decode(raw)["context"]
            if ctx.get("attempt") == attempt:
                key = ctx["id"]
                ensure(key in ids and key not in found)
                found[key] = path.name[:-5]
    ensure(set(found) == ids)
    return found


def calls(
    home: Path,
    db: sqlite3.Connection,
    item: Record,
    entry: Record,
    known: list[str] | None,
    *,
    archived: bool,
) -> list[Call]:
    attempt = entry["submission"]["attempt"]
    rows = db.execute(
        "SELECT * FROM research_calls WHERE grant_id=? OR instr(intent,?)>0 "
        "ORDER BY rowid LIMIT 65",
        (entry["approval"]["grant"], attempt.encode("ascii")),
    ).fetchall()
    ensure(3 <= len(rows) <= 64)
    keys = {row[0] for row in rows}
    ensure(len(keys) == len(rows))
    if known is None:
        found = find(home, attempt, keys)
        known = [found[row[0]] for row in rows]
    ensure(len(rows) == len(known))
    root = home / "transport"
    policy.tree(root)
    result: list[Call] = []
    previous = entry["approval"]["at"]
    for (key, host, grant, raw, outcome, size, end), journal in zip(rows, known, strict=True):
        intent = decode(raw)
        codec.fields(
            intent,
            "id host operation grant at binding scope attempt timeout argv "
            "stdin sent_bytes response_limit stderr_limit",
        )
        codec.timestamp(intent["at"])
        codec.timestamp(end)
        codec.sha(intent["stdin"])
        codec.sha(intent["argv"])
        op = intent["operation"]
        ensure(
            encode(intent) == raw
            and key == intent["id"]
            and re.fullmatch("[0-9a-f]{32}", key)
            and host == intent["host"] == item["host"]
            and intent["binding"] == item["binding"]
            and grant == intent["grant"]
            and intent["attempt"] == attempt
            and previous <= intent["at"] <= end
            and intent["timeout"] == (90 if op == "submit" else 35)
            and intent["response_limit"] == (transport.RESEARCH_OUT if op == "submit" else 65536)
            and intent["stderr_limit"] == 8192
        )
        previous = end
        opened, closed = audit(
            db, key, ("research-" + op, digest(intent)), ("research-transport", outcome)
        )
        ensure(intent["at"] <= opened[1] <= end <= closed[1])
        if result:
            ensure(result[-1].closed < opened[0])
        codec.uuid(journal)
        raw_envelope = policy.stable(root / (journal + ".json"), refusals.LIMIT)
        env = decode(raw_envelope)
        ensure(encode(env) == raw_envelope and encode(env["context"]) == raw)
        result.append(Call(intent, outcome, size, end, journal, env, opened[0], closed[0]))
    fences(db, entry, result, archived=archived)
    return result


def fences(db: sqlite3.Connection, prior: Record, rows: list[Call], *, archived: bool) -> None:
    """Compare audit order as well as UTC seconds, including multiple calls in one second."""
    run = prior["submission"]["run"]
    events = db.execute(
        "SELECT rowid,at,operation FROM audit WHERE subject=? AND operation IN "
        "('research-reserve','research-send-fence','research-submit-uncertain',"
        "'research-reconcile-refusal') ORDER BY rowid",
        (run,),
    ).fetchall()
    expected = ["research-reserve", "research-send-fence", "research-submit-uncertain"]
    if archived:
        expected.append("research-reconcile-refusal")
    ensure([event[2] for event in events] == expected)
    for _, at, _ in events:
        codec.timestamp(at)
    reserve, send, failed = events[:3]
    ensure(
        reserve[0] < rows[0].opened
        and prior["approval"]["at"] <= reserve[1] <= rows[0].intent["at"]
        and rows[1].closed < send[0] < rows[2].opened
        and prior["release_at"] <= send[1] <= rows[2].intent["at"]
        and rows[2].closed < failed[0]
        and rows[2].finished <= failed[1] <= codec.now()
    )
    if len(rows) > 3:
        ensure(failed[0] < rows[3].opened and failed[1] <= rows[3].intent["at"])
    if archived:
        ensure(
            rows[-1].closed < events[-1][0] and rows[-1].finished <= events[-1][1] <= codec.now()
        )


def mandate(
    db: sqlite3.Connection, key: str, grant: Record, expected: Record, *, terminal: bool = True
) -> tuple[int, str]:
    row = db.execute(
        "SELECT id,body FROM research_decisions WHERE digest=?", (grant["authority"],)
    ).fetchone()
    ensure(row)
    ident, raw = row
    body = decode(raw)
    review = body["review"]
    channel = body["channel"]
    codec.uuid(ident)
    for stamp in (review["issued"], review["expires"], grant["issued"], grant["expires"]):
        codec.timestamp(stamp)
    ensure(
        digest(body) == grant["authority"]
        and encode(body) == raw
        and ident == review["id"]
        and (channel == "terminal" or (not terminal and channel == "workbench"))
        and body["source"] == digest(dict(id=ident, channel=channel))
        and body["until"] == grant["expires"]
        and review["operator"] == grant["operator"] == ledger.actor()
        and review["home"] == grant["home"]
        and review["issued"] <= grant["issued"] < review["expires"]
        and spec.timestamp(review["expires"])
        <= spec.timestamp(review["issued"]) + timedelta(seconds=90)
        and encode(review["request"]) == encode(expected)
    )
    ensure(re.fullmatch("[a-f0-9]{32}", key))
    (decision,) = audit(db, ident, ("research-decision", digest(body)))
    ensure(grant["issued"] <= decision[1] < grant["expires"])
    return decision


def permission(
    home: Path,
    db: sqlite3.Connection,
    group: list[Call],
    expected: Record,
    *,
    terminal: bool = True,
) -> Record:
    """Every call belongs to one closed grant. Site inspections require a terminal."""
    key = group[0].intent["grant"]
    row = db.execute(
        "SELECT digest,body,revoked FROM research_grants WHERE id=?", (key,)
    ).fetchone()
    ensure(row)
    checksum, raw, revoked = row
    grant = decode(raw)
    codec.timestamp(revoked)
    ensure(
        digest(grant) == checksum
        and encode(grant) == raw
        and grant["home"] == str(home.absolute())
        and grant["policy"] == "research-v1"
        and "via" not in grant
        and all(
            grant[k] == expected[k] for k in ("scope", "recovery", "actions", "host", "binding")
        )
        and grant["issued"] <= group[0].intent["at"] <= group[-1].finished <= revoked
        and group[-1].finished < grant["expires"]
        and [c.intent["operation"] for c in group] == expected["actions"]
        and all(c.intent["scope"] == grant["scope"] and c.intent["grant"] == key for c in group)
        and db.execute(
            "SELECT id FROM research_calls WHERE grant_id=? ORDER BY rowid", (key,)
        ).fetchall()
        == [(c.intent["id"],) for c in group]
    )
    decision = mandate(db, key, grant, expected, terminal=terminal)
    opened, closed = audit(
        db, key, ("research-authority", checksum), ("research-revoke", "REVOKED")
    )
    ensure(
        decision[0] < opened[0] < group[0].opened
        and decision[1] <= opened[1] <= group[0].intent["at"]
        and group[-1].closed < closed[0]
        and revoked <= closed[1]
    )
    return dict(key=key, digest=checksum, revoked=revoked, expires=grant["expires"])


def stream(raw: bytes) -> Record:
    return dict(bytes=len(raw), sha256=policy.hash_bytes(raw), overflow=False, base64=wire.b64(raw))


def diagnostic(host: Host) -> bytes:
    return (
        "Connection timed out during banner exchange\r\n"
        f"Connection to {host.address} port {host.port} timed out\r\n"
    ).encode("ascii")


def check(
    call: Call,
    host: Host | None,
    command: str,
    payload: bytes,
    answer: bytes,
    *,
    lost_submit: bool = False,
) -> None:
    """Only the lost submit lacks an echoed RPC id. Never invent it or infer sent bytes."""
    i, env = call.intent, call.envelope
    start = datetime.fromisoformat(env["started_at"])
    duration = env["duration_ms"]
    ensure(
        start.tzinfo == UTC
        and start.isoformat() == env["started_at"]
        and spec.timestamp(i["at"]) <= start
        and type(duration) is int
        and 0 <= duration <= 1000 * (i["timeout"] + 2)
        and abs(
            (
                start + timedelta(milliseconds=duration) - spec.timestamp(call.finished)
            ).total_seconds()
        )
        <= 3
        and type(env["version"]) is int
        and env["version"] == 1
        and type(env["client_pid"]) is int
        and env["client_pid"] > 0
        and env["launched"] is True
        and type(env["exit_status"]) is int
        and env["argv_sha256"] == i["argv"]
        and env["command_bytes"] == len(command.encode())
        and env["command_sha256"] == policy.hash_bytes(command.encode())
        and env["stdin_bytes"] == len(payload) == i["sent_bytes"]
        and env["stdin_sha256"] == i["stdin"]
        and encode(env["stdout"]) == encode(stream(answer))
    )
    if host is not None:
        ensure(i["argv"] == digest([*transport.client_args(host), command]))
    if lost_submit:
        # Archived replay binds the previously reviewed endpoint through the entire sealed envelope.
        stderr = wire.unb64(env["stderr"]["base64"], 1024)
        ensure(
            i["operation"] == "submit"
            and call.result == env["outcome"] == refusals.HANDSHAKE
            and call.size is None
            and env["exit_status"] == 255
            and answer == b""
            and env["stdin_complete"] is False
            and 4000 <= duration <= 12000
            and encode(env["stderr"]) == encode(stream(stderr))
            and re.fullmatch(
                rb"Connection timed out during banner exchange\r\n"
                rb"Connection to [^\r\n ]+ port [0-9]{1,5} timed out\r\n",
                stderr,
            )
            and (host is None or stderr == diagnostic(host))
        )
    else:
        ensure(
            call.result == "TRANSPORT_OK"
            and env["outcome"] == "OK"
            and env["exit_status"] == 0
            and type(call.size) is int
            and call.size == len(answer)
            and env["stdin_complete"] is True
            and i["stdin"] == policy.hash_bytes(payload)
            and encode(env["stderr"]) == encode(stream(b""))
        )


def rpc(home: Path, host: Host | None, item: Record, entry: Record, call: Call) -> None:
    sub = entry["submission"]
    op = call.intent["operation"]
    if op == "submit":
        key = sub["contract"]["snapshot"]
        codec.sha(key)
        source = policy.stable(home / "research" / "snapshots" / key, wire.SOURCE)
        wire.unpack(sub["contract"]["inputs"]["manifest"], source)
        body = dict(submission=sub, source=wire.b64(source))
        # All valid RPC ids have the same length; this placeholder is used for size only.
        msg = dict(id="0" * 32, op=op, v=3, body=body)
        answer = b""
    else:
        answer = wire.unb64(call.envelope["stdout"]["base64"], 8192)
        ident = wire.parse(answer)["id"]
        if op == "hello":
            msg = dict(id=ident, op=op, versions=[3])
            expected = deployment.hello(item)
        elif op == "preflight":
            msg = dict(id=ident, op=op, v=3, body=dict(contract=sub["contract"]))
            expected = entry["preflight"]
        else:
            ensure(op == "status")
            msg = dict(id=ident, op=op, v=3, body=dict(ref=wire.reference(sub)))
            expected = dict(code="UNAVAILABLE")
        ensure(answer == wire.reply(msg, expected, ok=op != "status"))
    wire.operation(msg)
    payload = deployment.header("rpc", item["target"], item["proof"]) + wire.frame(
        msg, wire.REQUEST if op == "submit" else wire.CONTROL
    )
    check(call, host, deployment.command(), payload, answer, lost_submit=op == "submit")


def status_pairs(
    home: Path,
    db: sqlite3.Connection,
    item: Record,
    plan: Record,
    prior: Record,
    rows: list[Call],
    first_error: str,
    revoked: str | None,
) -> list[Record]:
    """Match every state failure to a complete, separately approved status exchange."""
    run = plan["run"]
    sub = prior["submission"]
    ensure(len(rows) % 2 == 0)
    statuses = []
    for idx in range(0, len(rows), 2):
        ensure(revoked is not None and revoked <= rows[idx].intent["at"])
        prev = dict(prior, error=first_error) if idx == 0 else prior
        request = dict(
            host=item["host"],
            binding=item["binding"],
            operation="status",
            args=dict(run=run),
            actions=["hello", "status"],
            scope=wire.h("recovery", wire.reference(sub)),
            recovery=sub["attempt"],
            seconds=0,
            details=dict(
                state=digest(prev),
                submission=prior["submission_digest"],
                run=run,
                project=plan["settings"]["project"],
                placement=plan["placement"],
            ),
        )
        receipt = permission(
            home, db, rows[idx : idx + 2], request, terminal=first_error == refusals.HANDSHAKE
        )
        statuses.append(receipt)
        revoked = receipt["revoked"]
    failures = db.execute(
        "SELECT rowid,at FROM audit WHERE subject=? AND operation='research-status-uncertain' "
        "ORDER BY rowid",
        (run,),
    ).fetchall()
    ensure(len(failures) == len(statuses))
    for idx, (order, at) in enumerate(failures):
        call = rows[2 * idx + 1]
        codec.timestamp(at)
        ensure(call.closed < order and call.finished <= at <= statuses[idx]["revoked"])
        if idx + 1 < len(statuses):
            ensure(order < rows[2 * idx + 2].opened)
    return statuses


def original(
    home: Path,
    db: sqlite3.Connection,
    host: Host | None,
    item: Record,
    plan: Record,
    prior: Record,
    rows: list[Call],
) -> Record:
    """Verify every launch and status pair before accepting any site proof."""
    sub = prior["submission"]
    ensure(len(rows) >= 5 and len(rows) % 2 == 1)
    shared = dict(host=item["host"], binding=item["binding"])
    request = dict(
        **shared,
        operation="launch",
        args=dict(plan=plan["id"], confirm=sub["plan"]),
        details=dict(plan=plan),
        scope=sub["plan"],
        recovery=None,
        actions=["hello", "preflight", "submit"],
        seconds=plan["settings"]["seconds"],
    )
    launch = permission(home, db, rows[:3], request)
    ensure(
        launch["key"] == prior["approval"]["grant"]
        and launch["digest"] == prior["approval"]["authority"]
        and sub["expires"] == min(plan["expires"], launch["expires"])
        and rows[1].finished <= prior["release_at"] <= rows[2].intent["at"]
        and rows[2].finished < sub["expires"]
    )
    statuses = status_pairs(
        home, db, item, plan, prior, rows[3:], refusals.HANDSHAKE, launch["revoked"]
    )
    ensure(rows[-2].intent["at"] > max(launch["revoked"], sub["expires"]))
    for call in rows:
        rpc(home, host, item, prior, call)
    return dict(
        launch=launch,
        statuses=statuses,
        calls=[c.stamp() for c in rows],
        status_checked=rows[-1].finished,
        submission=prior["submission_digest"],
        original=digest(prior),
    )
