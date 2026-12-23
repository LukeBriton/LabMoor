"""Local reconciliation of a narrowly proven negative v3 submit response. No SSH."""

from __future__ import annotations

import os
import re
import sqlite3
from pathlib import Path

from .. import transport
from ..execution import codec, ledger
from ..private import Problem, Record, decode, digest, encode, require
from ..snapshot import policy
from . import access, deployment, offline
from . import protocol as wire

# The two codes are exclusive to admission.check before mkdir in this worker.submit.
# Never infer the same ordering for an unreviewed Runner with the same version label.
RUNNER = "405fe7cd8fe79c846361fc0926c6fd5393b44a0c73846ed5dfdebf0defa986fc"
CODES = frozenset({"RUNNER_VRAM_LOW", "RUNNER_GPU_BUSY"})
FORMAT = "submit-refusal-v1"
ABSENCE = "handshake-absence-v1"
NOT_SENT = "SUBMIT_NOT_DELIVERED"
HANDSHAKE = "SSH_TRUST_AUTH_OR_CONNECTION_FAILED"
INVALID = "REFUSAL_UNPROVEN"
LIMIT = 16384


def before(entry: Record) -> Record:
    proof = entry["refusal"]
    fields = "version code prior_error prior_state call journal envelope response"
    absent = proof["version"] == ABSENCE
    codec.fields(proof, fields + (" journals" if absent else ""))
    if absent:
        require(
            proof["code"] == NOT_SENT
            and proof["prior_error"] == "RUNNER_UNAVAILABLE"
            and type(proof["journals"]) is list
            and 6 <= len(proof["journals"]) <= 64
            and proof["journals"][2] == proof["journal"]
            and len(set(proof["journals"])) == len(proof["journals"]),
            INVALID,
            5,
        )
        for key in proof["journals"]:
            codec.uuid(key)
    else:
        require(proof["version"] == FORMAT and proof["code"] in CODES, INVALID, 5)
    codec.uuid(proof["journal"])
    for k in ("prior_state", "call", "envelope", "response"):
        codec.sha(proof[k])
    require(
        proof["code"] == entry["error"]
        and entry["phase"] == "REJECTED"
        and entry["status"] is None
        and entry["cancel"] is None
        and entry["copies"] == {}
        and entry["preflight"] is not None,
        INVALID,
        5,
    )
    prior = dict(entry, phase="AMBIGUOUS", error=proof["prior_error"])
    del prior["refusal"]
    require(digest(prior) == proof["prior_state"], INVALID, 5)
    return prior


def history(db: sqlite3.Connection, entry: Record, code: str, *, final: bool) -> None:
    """The first uncertain state records the original error, even after later status failures."""
    actor = ledger.actor()
    prior = before(entry) if final else entry
    run = prior["submission"]["run"]
    first = HANDSHAKE if code == NOT_SENT else code
    rows = list(
        db.execute(
            "SELECT actor,operation,outcome FROM audit WHERE subject=? AND operation IN "
            "('research-submit-uncertain','research-status-uncertain','research-state',"
            "'research-reconcile-refusal','research-submit','research-status','research-read',"
            "'research-cancel','research-read-uncertain','research-cancel-uncertain') "
            "ORDER BY rowid",
            (run,),
        )
    )
    # The reservation predates the send fence, including its timestamp.
    reserved = dict(prior, phase="PREPARING", preflight=None, error=None)
    del reserved["release_at"]
    expected = [
        (actor, "research-state", digest(reserved)),
        (actor, "research-state", digest(dict(prior, phase="IN_FLIGHT", error=None))),
        (actor, "research-submit-uncertain", "AMBIGUOUS"),
        (actor, "research-state", digest(dict(prior, error=first))),
    ]
    rest = len(rows) - len(expected) - (2 if final else 0)
    require(rest >= 0 and rest % 2 == 0, INVALID, 5)
    for _ in range(rest // 2):
        expected.extend(
            [
                (actor, "research-status-uncertain", "AMBIGUOUS"),
                (actor, "research-state", digest(dict(prior, error="RUNNER_UNAVAILABLE"))),
            ]
        )
    require(expected[-1][2] == digest(prior), INVALID, 5)
    if final:
        expected.extend(
            [
                (actor, "research-reconcile-refusal", "REJECTED"),
                (actor, "research-state", digest(entry)),
            ]
        )
    require(rows == expected, INVALID, 5)


def call(db: sqlite3.Connection, entry: Record, item: Record) -> tuple[Record, int]:
    sub = entry["submission"]
    grant = entry["approval"]["grant"]
    calls = []
    for key, host, grant_id, raw, result, size, finished in db.execute(
        "SELECT * FROM research_calls WHERE grant_id=? OR instr(intent,?)>0 ORDER BY rowid",
        (grant, sub["attempt"].encode("ascii")),
    ):
        data = decode(raw)
        if grant_id != grant:
            require(
                data["operation"] in ("hello", "status")
                and data["grant"] == grant_id
                and data["attempt"] == sub["attempt"],
                INVALID,
                5,
            )
            continue
        require(
            encode(data) == raw
            and key == data["id"]
            and re.fullmatch("[0-9a-f]{32}", key)
            and grant_id == data["grant"]
            and data["attempt"] == sub["attempt"]
            and data["scope"] == sub["plan"]
            and data["binding"] == item["binding"]
            and host == data["host"] == item["host"]
            and result == "TRANSPORT_OK"
            and type(size) is int
            and size > 0
            and entry["approval"]["at"] <= data["at"] <= finished,
            INVALID,
            5,
        )
        require(
            list(
                db.execute(
                    "SELECT actor,operation,outcome FROM audit WHERE subject=? ORDER BY rowid",
                    (key,),
                )
            )
            == [
                (ledger.actor(), "research-" + data["operation"], digest(data)),
                (ledger.actor(), "research-transport", "TRANSPORT_OK"),
            ],
            INVALID,
            5,
        )
        calls.append((data, size))
    require([v["operation"] for v, _ in calls] == ["hello", "preflight", "submit"], INVALID, 5)
    intent, received = calls[-1]
    require(
        entry["release_at"] <= intent["at"] < sub["expires"]
        and intent["timeout"] == 90
        and intent["response_limit"] == transport.RESEARCH_OUT
        and intent["stderr_limit"] == 8192
        and 0 < received <= 512,
        INVALID,
        5,
    )
    return intent, received


def journal(home: Path, intent: Record, known: str | None) -> tuple[str, Record]:
    """The original transport assigns UUIDs independently of the RPC and invocation IDs."""
    root = home / "transport"
    policy.tree(root)
    if known is not None:
        codec.uuid(known)
        data = policy.stable(root / (known + ".json"), LIMIT)
        value = decode(data)
        require(encode(value) == data and value["context"] == intent, INVALID, 5)
        return known, value
    found = None
    match = intent["id"].encode("ascii")
    with os.scandir(root) as entries:
        for path in entries:
            if not re.fullmatch(r"[a-f0-9-]{36}\.json", path.name):
                continue
            if path.stat(follow_symlinks=False).st_size > LIMIT:
                continue
            raw = policy.stable(root / path.name, LIMIT)
            if match not in raw:
                continue
            envelope = decode(raw)
            if envelope["context"].get("id") != intent["id"]:
                continue
            require(
                found is None and envelope["context"] == intent and raw == encode(envelope),
                INVALID,
                5,
            )
            key = path.name[:-5]
            codec.uuid(key)
            found = key, envelope
    if found is None:
        raise Problem(INVALID, 5)
    return found


def response(
    home: Path, entry: Record, item: Record, intent: Record, size: int, envelope: Record
) -> tuple[str, str]:
    """Rebuild both wire frames. No acceptance based on a string in a log or last error."""
    sub = entry["submission"]
    command = deployment.command()
    answer = wire.unb64(envelope["stdout"]["base64"], 512)
    parsed = wire.parse(answer)
    msg = dict(id=parsed["id"], op="submit", body={}, v=3)
    wire.operation(msg)
    code = parsed["body"]["code"]
    require(isinstance(code, str) and "RUNNER_" + code in CODES, INVALID, 5)
    snapshot = sub["contract"]["snapshot"]
    codec.sha(snapshot)
    source = policy.stable(home / "research" / "snapshots" / snapshot, wire.SOURCE)
    manifest = sub["contract"]["inputs"]["manifest"]
    require(wire.manifest(manifest) == snapshot, INVALID, 5)
    wire.unpack(manifest, source)
    msg["body"] = dict(submission=sub, source=wire.b64(source))
    payload = deployment.header("rpc", item["target"], item["proof"]) + wire.frame(
        msg, wire.REQUEST
    )
    require(
        envelope["version"] == 1
        and envelope["argv_sha256"] == intent["argv"]
        and envelope["command_bytes"] == len(command.encode())
        and envelope["command_sha256"] == policy.hash_bytes(command.encode())
        and envelope["stdin_bytes"] == len(payload) == intent["sent_bytes"]
        and envelope["stdin_sha256"] == policy.hash_bytes(payload) == intent["stdin"]
        and envelope["stdin_complete"] is True
        and envelope["launched"] is True
        and type(envelope["client_pid"]) is int
        and envelope["client_pid"] > 0
        and type(envelope["exit_status"]) is int
        and envelope["exit_status"] == 0
        and envelope["outcome"] == "OK"
        and size == len(answer)
        and envelope["stdout"]
        == dict(
            bytes=size, overflow=False, base64=wire.b64(answer), sha256=policy.hash_bytes(answer)
        )
        and envelope["stderr"]
        == dict(bytes=0, overflow=False, base64="", sha256=policy.hash_bytes(b""))
        and answer == wire.reply(msg, {"code": code}, ok=False),
        INVALID,
        5,
    )
    return "RUNNER_" + code, policy.hash_bytes(answer)


def prove(
    home: Path, db: sqlite3.Connection, plan: Record, entry: Record, *, archived: bool = False
) -> Record:
    from . import verification

    run = plan["run"]
    prior = before(entry) if archived else entry
    require(
        prior["phase"] == "AMBIGUOUS"
        and prior["status"] is None
        and not prior["copies"]
        and prior["cancel"] is None
        and plan["placement"]["devices"]
        and prior["submission"]["contract"]["gpu"]
        and not db.execute("SELECT 1 FROM research_segments WHERE run=?", (run,)).fetchone(),
        INVALID,
        5,
    )
    item = deployment.load(db, plan["deployment"])
    require(
        item["state"] == "VERIFIED"
        and item["version"] == "research-3.4"
        and item["target"]["runner"] == RUNNER
        and deployment.supported(item)
        and item["bootstrap"] == digest(deployment.command()),
        INVALID,
        5,
    )
    deployment.association(plan, item)
    verification.approval(db, home, prior, item)
    verification.archive(home, item)
    verification.preflight(prior, plan["contract"])
    intent, size = call(db, prior, item)
    if not archived:
        host = deployment.recovery_target(home, db, item)
        require(
            digest([*transport.client_args(host), deployment.command()]) == intent["argv"],
            INVALID,
            5,
        )
    known = entry["refusal"]["journal"] if archived else None
    key, envelope = journal(home, intent, known)
    code, sha = response(home, prior, item, intent, size, envelope)
    history(db, entry, code, final=archived)
    proof = dict(
        version=FORMAT,
        code=code,
        prior_error=prior["error"],
        prior_state=digest(prior),
        call=digest(intent),
        journal=key,
        envelope=digest(envelope),
        response=sha,
    )
    if archived:
        require(entry["refusal"] == proof, INVALID, 5)
    return proof


def review(home: Path, db: sqlite3.Connection, run: str) -> tuple[Record, Record, Record]:
    from . import records

    plan, entry = records.load(db, run)
    proof = prove(home, db, plan, entry)
    facts = dict(
        version=FORMAT,
        run=run,
        attempt=plan["attempt"],
        phase=entry["phase"],
        code=proof["code"],
        gpu_count=len(plan["placement"]["devices"]),
        submission=entry["submission_digest"],
        plan=entry["submission"]["plan"],
        evidence=digest(proof),
        release="compute-only",
        remote=False,
    )
    return dict(**facts, confirm=wire.h("reconcile-refusal", facts)), entry, proof


def save(db: sqlite3.Connection, entry: Record, proof: Record) -> None:
    from . import records

    entry.update(phase="REJECTED", error=proof["code"], refusal=proof)
    records.save(db, entry, "reconcile-refusal")


def automatic(home: Path, run: str, code: str) -> None:
    """Called inside the existing launch writer lock, after the durable uncertain record."""
    if code not in CODES:
        return
    from . import records, verification

    try:
        with records.transaction(home) as db:
            _, entry, proof = review(home, db, run)
            require(proof["code"] == code, INVALID, 5)
            save(db, entry, proof)
    except (*verification.DAMAGED, sqlite3.Error):
        # Keep the original error and reservation. Missing proof is never a release.
        return


def reconcile(home: Path, run: str, confirm: str | None) -> Record:
    """Preview, or consume exactly the reviewed local evidence under the controller lock."""
    from . import records, verification

    codec.uuid(run)
    home = home.absolute()
    try:
        if confirm is None:
            with offline.view(home) as db:
                summary, _, _ = review(home, db, run)
                return dict(summary, released=False)
        codec.sha(confirm)
        with access.writer(home), records.transaction(home) as db:
            summary, entry, proof = review(home, db, run)
            require(confirm == summary["confirm"], "APPROVAL_MISMATCH", 3)
            save(db, entry, proof)
            return dict(summary, phase="REJECTED", released=True)
    except Problem:
        raise
    except (*verification.DAMAGED, sqlite3.Error) as exc:
        raise Problem(INVALID, 5) from exc
