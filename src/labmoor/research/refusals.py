"""Local reconciliation of a narrowly proven negative v3 submit response. No SSH."""

from __future__ import annotations

import sqlite3
from pathlib import Path

from ..execution import codec, ledger
from ..inventory import Host
from ..private import Problem, Record, decode, digest, require
from ..snapshot import policy
from . import absence_evidence as evidence
from . import access, deployment, offline
from . import protocol as wire

# The two codes are exclusive to admission.check before mkdir in this worker.submit.
# Never infer the same ordering for an unreviewed Runner with the same version label.
RUNNER = "405fe7cd8fe79c846361fc0926c6fd5393b44a0c73846ed5dfdebf0defa986fc"
CODES = frozenset({"RUNNER_VRAM_LOW", "RUNNER_GPU_BUSY"})
LEGACY = "submit-refusal-v1"
FORMAT = "submit-refusal-v2"
ABSENCE = "handshake-absence-v1"
NOT_SENT = "SUBMIT_NOT_DELIVERED"
HANDSHAKE = "SSH_TRUST_AUTH_OR_CONNECTION_FAILED"
INVALID = "REFUSAL_UNPROVEN"
LIMIT = 16384


def before(entry: Record) -> Record:
    proof = entry["refusal"]
    fields = "version code prior_error prior_state call journal envelope response"
    absent = proof["version"] == ABSENCE
    sealed = proof["version"] == FORMAT
    if sealed:
        fields += " trace"
        codec.sha(proof["trace"])
    codec.fields(proof, fields + (" journals" if absent or sealed else ""))
    if absent or sealed:
        require(
            type(proof["journals"]) is list
            and (6 if absent else 3) <= len(proof["journals"]) <= 64
            and proof["journals"][2] == proof["journal"]
            and len(set(proof["journals"])) == len(proof["journals"]),
            INVALID,
            5,
        )
        for key in proof["journals"]:
            codec.uuid(key)
    if absent:
        require(
            proof["code"] == NOT_SENT and proof["prior_error"] == "RUNNER_UNAVAILABLE", INVALID, 5
        )
    else:
        require(proof["version"] in (LEGACY, FORMAT) and proof["code"] in CODES, INVALID, 5)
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
    if final and entry["refusal"]["version"] == FORMAT:
        require(len(entry["refusal"]["journals"]) == 3 + rest, INVALID, 5)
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


def launch(
    db: sqlite3.Connection, plan: Record, entry: Record, calls: list[evidence.Call]
) -> str | None:
    """Automatic review runs before the launch grant is revoked. Recovery uses new grants."""
    stamp = entry["approval"]
    sub = entry["submission"]
    key = stamp["grant"]
    raw, revoked = db.execute(
        "SELECT body,revoked FROM research_grants WHERE id=?", (key,)
    ).fetchone()
    grant = decode(raw)
    actions = ["hello", "preflight", "submit"]
    require(
        grant["actions"] == [c.intent["operation"] for c in calls] == actions
        and all(c.intent["grant"] == key and c.intent["scope"] == sub["plan"] for c in calls)
        and grant["issued"] <= stamp["at"] <= calls[0].intent["at"]
        and calls[1].finished <= entry["release_at"] <= calls[2].intent["at"]
        and calls[2].intent["at"] < sub["expires"] == min(plan["expires"], grant["expires"])
        and calls[2].finished < grant["expires"],
        INVALID,
        5,
    )
    events = [("research-authority", stamp["authority"])]
    if revoked is not None:
        codec.timestamp(revoked)
        events.append(("research-revoke", "REVOKED"))
    stamps = evidence.audit(db, key, *events)
    require(
        stamps[0][0] < calls[0].opened
        and grant["issued"] <= stamps[0][1] <= stamp["at"]
        and (
            revoked is None
            or (calls[-1].closed < stamps[-1][0] and calls[-1].finished <= revoked <= stamps[-1][1])
        ),
        INVALID,
        5,
    )
    return None if revoked is None else str(revoked)


def response(
    home: Path, host: Host | None, entry: Record, item: Record, call: evidence.Call
) -> tuple[str, str]:
    """Rebuild both wire frames. A string in a log or the last error is insufficient."""
    sub = entry["submission"]
    answer = wire.unb64(call.envelope["stdout"]["base64"], 512)
    parsed = wire.parse(answer)
    code = parsed["body"]["code"]
    require(isinstance(code, str) and "RUNNER_" + code in CODES, INVALID, 5)
    snapshot = sub["contract"]["snapshot"]
    codec.sha(snapshot)
    source = policy.stable(home / "research" / "snapshots" / snapshot, wire.SOURCE)
    manifest = sub["contract"]["inputs"]["manifest"]
    require(wire.manifest(manifest) == snapshot, INVALID, 5)
    wire.unpack(manifest, source)
    body = dict(submission=sub, source=wire.b64(source))
    msg = dict(id=parsed["id"], op="submit", body=body, v=3)
    wire.operation(msg)
    payload = deployment.header("rpc", item["target"], item["proof"]) + wire.frame(
        msg, wire.REQUEST
    )
    require(answer == wire.reply(msg, {"code": code}, ok=False), INVALID, 5)
    evidence.check(call, host, deployment.command(), payload, answer)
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
        and item["bootstrap"] == digest(deployment.command())
        and db.execute(
            "SELECT host FROM research_deployments WHERE id=?", (plan["deployment"],)
        ).fetchone()
        == (item["host"],)
        and plan["snapshot"] == plan["contract"]["snapshot"],
        INVALID,
        5,
    )
    deployment.association(plan, item)
    verification.approval(db, home, prior, item)
    verification.archive(home, item)
    verification.preflight(prior, plan["contract"])
    host = None if archived else deployment.recovery_target(home, db, item)
    previous = entry["refusal"] if archived else {}
    legacy = previous.get("version") == LEGACY
    try:
        rows = evidence.calls(home, db, item, prior, previous.get("journals"), archived=archived)
        revoked = launch(db, plan, prior, rows[:3])
        submit = rows[2]
        code, sha = response(home, host, prior, item, submit)
        history(db, entry, code, final=archived)
        statuses = evidence.status_pairs(home, db, item, plan, prior, rows[3:], code, revoked)
        for call in rows[:2] + rows[3:]:
            evidence.rpc(home, host, item, prior, call)
    except Problem as exc:
        if exc.code == evidence.INVALID:
            raise Problem(INVALID, 5) from exc
        raise
    proof = dict(
        version=LEGACY if legacy else FORMAT,
        code=code,
        prior_error=prior["error"],
        prior_state=digest(prior),
        call=digest(submit.intent),
        journal=submit.journal,
        envelope=digest(submit.envelope),
        response=sha,
    )
    if not legacy:
        proof.update(
            journals=[row.journal for row in rows],
            trace=digest([statuses, [row.stamp() for row in rows]]),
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
