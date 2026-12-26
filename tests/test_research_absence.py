"""Expired legacy submit. Synthetic transport and clocks, no connection or live ledger."""

import errno
import os
from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from test_research_cli import call
from test_research_control import Local
from test_research_gpu_choices import GPU1, gpu, hardware

from labmoor import state, transport
from labmoor.execution import codec, ledger
from labmoor.private import Problem, decode, digest, encode
from labmoor.research import (
    absence,
    absence_evidence,
    absence_site,
    access,
    actions,
    control,
    physical,
    records,
    refusals,
    verification,
    views,
)
from labmoor.research import protocol as wire


def act(peer, op, **args):
    preview = actions.preview(peer.home, op, args)
    return actions.perform(peer.home, preview, actions.approved(preview, "terminal"))


def status(peer):
    with pytest.raises(Problem, match="RUNNER_UNAVAILABLE"):
        act(peer, "status", run=peer.run)


def held(peer):
    with records.transaction(peer.home) as db:
        plan, entry = records.load(db, peer.run)
        assert records.describe(plan, entry)["held"]
        assert entry["phase"] == "AMBIGUOUS" and "refusal" not in entry


@pytest.fixture
def lost(tmp_path, monkeypatch):
    peer = Local(tmp_path, legacy=True)
    peer.time = state.now()
    peer.site = {}
    peer.hits = []
    monkeypatch.setattr(state, "now", lambda: peer.time)
    monkeypatch.setattr(codec, "now", lambda: peer.time.isoformat())
    monkeypatch.setattr(ledger, "now", lambda: peer.time.isoformat())
    save = transport._save

    def journal(j, argv, payload, started, elapsed, result, pid):
        took = 5 if result.returncode == 255 else 0
        save(
            j,
            argv,
            payload,
            (peer.time - timedelta(seconds=took)).isoformat(),
            took * 1000,
            result,
            pid,
        )

    def receive(argv, payload, timeout, **kw):
        proc = SimpleNamespace(pid=42)
        if argv[-1] == absence.command():
            body = decode(payload)
            assert body["attempt"] == peer.attempt and body["target"] == peer.plan["target"]
            assert digest(peer.proof) == body["proof"]
            peer.hits.append("absence")
            reply = dict(
                version=refusals.ABSENCE,
                request=digest(body),
                absent=True,
                server_time=int(peer.time.timestamp()),
            )
            reply.update(peer.site)
            return proc, transport.Capture(encode(reply) + b"\n", b"", 0, "OK", sent=True)
        header, raw = payload.split(b"\n", 1)
        if decode(header)["op"] != "install":
            msg = wire.parse(raw, wire.REQUEST)
            peer.hits.append(msg["op"])
            if msg["op"] == "submit":
                peer.time += timedelta(seconds=5)
                return proc, transport.Capture(
                    b"", absence_evidence.diagnostic(peer.host), 255, refusals.HANDSHAKE
                )
            if msg["op"] == "status":
                answer = wire.reply(msg, dict(code="UNAVAILABLE"), ok=False)
                return proc, transport.Capture(answer, b"", 0, "OK", sent=True)
        return proc, peer.receive(argv, payload, timeout, **kw)[1]

    monkeypatch.setattr(transport, "_save", journal)
    monkeypatch.setattr(transport, "_run", receive)
    peer.setup()
    peer.input = hardware(peer, [gpu(utilization=0)])
    peer.environment = peer.report["environments"]["Tensor"]["result"]["fingerprint"]
    peer.device = dict(
        uuid=GPU1, driver="560.1", total_mib=8192, free_mib=7168, used_mib=1024, utilization=0
    )
    plan = control.prepare(peer.home, peer.input)
    assert plan["ready"]
    peer.run, peer.attempt = plan["run"], plan["attempt"]
    with pytest.raises(Problem, match=refusals.HANDSHAKE):
        act(peer, "launch", plan=plan["id"], confirm=records.plan_digest(plan))
    # This is the synthetic peer's separate re-verification, never a production recovery.
    state.record_path(peer.home, peer.host, "unverified").unlink()
    status(peer)
    return peer


@pytest.fixture
def expired(lost):
    lost.time += timedelta(minutes=20)
    status(lost)
    return lost


def test_two_explicit_decisions_and_archived_proof(expired, capsys):
    peer = expired
    home, run = peer.home, peer.run
    held(peer)
    with pytest.raises(Problem):
        refusals.reconcile(home, run, None)
    with pytest.raises(Problem):
        absence.reconcile(home, run, None)
    review = actions.preview(home, "inspect-absence", dict(run=run))
    with pytest.raises(Problem, match="OPERATOR_REQUIRED"):
        actions.perform(home, review, actions.approved(review, "workbench"))
    assert "absence" not in peer.hits
    with patch("labmoor.research.commands.operation.confirm") as prompt:
        answer = call(capsys, home, "inspect-absence", "--run", run)
        assert "inspect-absence " in prompt.call_args.args[1]
    assert answer["absent"] and not answer["released"]
    held(peer)
    with pytest.raises(Problem):
        act(peer, "inspect-absence", run=run)
    n = len(peer.hits)
    args = ("reconcile-absence", "--run", run)
    preview = call(capsys, home, *args)["absence"]
    assert not preview["remote"] and not preview["released"] and preview["gpu_count"] == 1
    with pytest.raises(Problem, match="APPROVAL_MISMATCH"):
        absence.reconcile(home, run, "0" * 64)
    held(peer)
    result = call(capsys, home, *args, "--confirm", preview["confirm"])["absence"]
    assert result["released"] and result["phase"] == "REJECTED"
    peer.time += timedelta(days=2)
    with records.transaction(home) as db:
        plan, entry = records.load(db, run)
        assert entry["status"] is None and entry["error"] == refusals.NOT_SENT
        assert not records.describe(plan, entry)["held"] and not records.addressable(entry)
        assert records.storage_charge(plan, entry)[0] > 0
    assert verification.verify(home, run)["ok"]
    view = views.detail(home, run)
    assert view["reconciled"] and not view["routes"] and view["error"] == refusals.NOT_SENT
    with pytest.raises(Problem):
        absence.reconcile(home, run, preview["confirm"])
    assert len(peer.hits) == n and peer.hits.count("absence") == peer.hits.count("submit") == 1


def test_post_expiry_status_cannot_be_replaced_by_passage_of_time(lost):
    for minutes in (0, 30):
        lost.time += timedelta(minutes=minutes)
        with pytest.raises(Problem):
            act(lost, "inspect-absence", run=lost.run)
    assert "absence" not in lost.hits
    held(lost)


def test_v1_site_program_source_is_frozen():
    # Stored approvals and their request bodies reference this exact program.
    assert digest(absence.command()) == (
        "1c87061b7784a15f10f0131f11277b489f26a3f5195f05e9043f4620aee59ae2"
    )


@pytest.mark.parametrize("defect", ["future", "future-audit", "past-audit", "late-status"])
def test_grant_times_must_agree_with_audits_and_latest_check(expired, defect):
    peer = expired
    peer.time += timedelta(seconds=10)
    act(peer, "inspect-absence", run=peer.run)
    preview = absence.reconcile(peer.home, peer.run, None)
    peer.time += timedelta(seconds=30)
    with records.transaction(peer.home) as db:
        last, previous = db.execute(
            "SELECT grant_id FROM research_calls ORDER BY rowid DESC LIMIT 2"
        ).fetchall()
        future = (peer.time + timedelta(seconds=60)).isoformat()
        if defect == "future":
            db.execute("UPDATE research_grants SET revoked=? WHERE id=?", (future, *last))
        elif defect == "late-status":
            db.execute("UPDATE research_grants SET revoked=? WHERE id=?", (codec.now(), *previous))
        else:
            when = future if defect == "future-audit" else "2000-01-01T00:00:00+00:00"
            db.execute(
                "UPDATE audit SET at=? WHERE subject=? AND operation='research-revoke'",
                (when, *last),
            )
    for marker in (None, preview["confirm"]):
        with pytest.raises(Problem):
            absence.reconcile(peer.home, peer.run, marker)
    held(peer)


@pytest.mark.parametrize(
    "change",
    [
        "empty",
        "generic",
        "wrong-endpoint",
        "sent",
        "stdout",
        "truncated",
        "different-payload",
        "wrong-status",
        "approval",
        "active",
        "no-outcome",
        "missing-log",
        "extra-log",
        "source",
        "grant-event",
        "call-event",
        "decision",
        "other-host",
        "time",
        "failure-result",
    ],
)
def test_any_ambiguity_stays_held(expired, change):
    peer = expired
    root = peer.home / "transport"
    files = {
        decode(p.read_bytes())["context"]["operation"]: p
        for p in root.glob("*.json")
        if peer.attempt.encode() in p.read_bytes()
    }
    path = files["status" if change == "wrong-status" else "submit"]
    env = decode(path.read_bytes())
    ctx = env["context"]
    if change == "missing-log":
        path.unlink()
    elif change == "extra-log":
        (root / (codec.identifier() + ".json")).write_bytes(encode(env))
    elif change == "source":
        next((peer.home / "research" / "snapshots").iterdir()).write_bytes(b"changed")
    elif change == "other-host":
        (peer.home / "trust").write_bytes(b"changed")
    elif change in ("approval", "active", "no-outcome", "grant-event", "call-event", "decision"):
        with records.transaction(peer.home) as db:
            if change == "approval":
                db.execute(
                    "UPDATE research_grants SET digest=? WHERE id=?", ("0" * 64, ctx["grant"])
                )
            if change == "active":
                db.execute("UPDATE research_grants SET revoked=NULL WHERE id=?", (ctx["grant"],))
            if change == "grant-event":
                db.execute(
                    "DELETE FROM audit WHERE subject=? AND operation='research-revoke'",
                    (ctx["grant"],),
                )
            if change == "call-event":
                db.execute(
                    "DELETE FROM audit WHERE subject=? AND operation='research-transport'",
                    (ctx["id"],),
                )
            if change == "no-outcome":
                db.execute("UPDATE research_calls SET outcome=NULL WHERE id=?", (ctx["id"],))
            if change == "decision":
                db.execute("DELETE FROM research_decisions")
    else:
        if change == "generic":
            env["stderr"] = absence_evidence.stream(b"Connection timed out\r\n")
        if change == "empty":
            env["stderr"] = absence_evidence.stream(b"")
        if change == "wrong-endpoint":
            env["stderr"] = absence_evidence.stream(
                absence_evidence.diagnostic(peer.host).replace(b"node.invalid", b"other.invalid")
            )
        if change == "sent":
            env["stdin_complete"] = True
        if change == "stdout":
            env["stdout"] = absence_evidence.stream(b"x")
        if change == "truncated":
            env["stderr"]["overflow"] = True
        if change == "different-payload":
            env["stdin_sha256"] = digest("other")
        if change == "wrong-status":
            answer = wire.unb64(env["stdout"]["base64"], 1024)
            env["stdout"] = absence_evidence.stream(answer.replace(b"UNAVAILABLE", b"OTHER_ERROR"))
        if change == "time":
            env["duration_ms"] = 0
        if change == "failure-result":
            env["exit_status"] = 0
        path.write_bytes(encode(env))
    with pytest.raises(Problem):
        act(peer, "inspect-absence", run=peer.run)
    assert "absence" not in peer.hits
    held(peer)


@pytest.mark.parametrize(
    "reply",
    [
        {"absent": False},
        {"absent": 1},
        {"request": "0" * 64},
        {"version": "other"},
        {"extra": "unknown"},
        {"server_time": 0},
        {"server_time": 2**32},
        {"server_time": True},
    ],
)
def test_no_inference_from_an_inconclusive_probe(expired, reply):
    peer = expired
    peer.site = reply
    with pytest.raises(Problem):
        act(peer, "inspect-absence", run=peer.run)
    assert peer.hits[-1] == "absence"
    with pytest.raises(Problem):
        absence.reconcile(peer.home, peer.run, None)
    with pytest.raises(Problem):
        act(peer, "inspect-absence", run=peer.run)
    assert peer.hits.count("absence") == 1
    held(peer)


def test_freshness_and_archived_integrity(expired):
    peer = expired
    act(peer, "inspect-absence", run=peer.run)
    previous = absence.reconcile(peer.home, peer.run, None)
    peer.time += timedelta(seconds=301)
    with pytest.raises(Problem):
        absence.reconcile(peer.home, peer.run, previous["confirm"])
    held(peer)
    act(peer, "inspect-absence", run=peer.run)
    fresh = absence.reconcile(peer.home, peer.run, None)
    assert fresh["confirm"] != previous["confirm"]
    with pytest.raises(Problem):
        absence.reconcile(peer.home, peer.run, previous["confirm"])
    absence.reconcile(peer.home, peer.run, fresh["confirm"])
    assert verification.verify(peer.home, peer.run)["ok"]
    with records.transaction(peer.home) as db:
        _, entry = records.load(db, peer.run)
        journal = entry["refusal"]["journals"][-1]
    (peer.home / "transport" / (journal + ".json")).unlink()
    assert not verification.verify(peer.home, peer.run)["ok"]


def test_no_mixed_grant_or_unbound_probe(expired):
    peer = expired
    review = actions.preview(peer.home, "inspect-absence", dict(run=peer.run))
    req = review["request"]
    for methods, attempt in [(["absence"], None), (["hello", "absence"], peer.attempt)]:
        with pytest.raises(Problem, match="RECOVERY_ONLY"):
            access.declaration(
                peer.home,
                peer.host,
                methods,
                review["issued"],
                review["expires"],
                digest("test"),
                req["scope"],
                recovery=attempt,
            )
    key = actions.consume(peer.home, review, actions.approved(review, "terminal"))
    for program, payload in [("other", b"{}"), (absence.command(), b"{}")]:
        with pytest.raises(Problem):
            access.exchange(
                peer.home,
                peer.host,
                key,
                "absence",
                req["scope"],
                program,
                payload,
                attempt=peer.attempt,
            )
    assert "absence" not in peer.hits
    access.revoke(peer.home, key)
    held(peer)


@pytest.mark.parametrize(
    "error",
    [
        None,
        PermissionError(errno.EACCES, "denied"),
        FileNotFoundError(errno.EIO, "disk"),
        NotADirectoryError(errno.ENOTDIR, "replaced"),
        OSError(errno.ELOOP, "link"),
    ],
)
def test_only_enoent_is_absent(error):
    attempt = codec.identifier()
    with patch.object(os, "stat", side_effect=error) as stat_call:
        with pytest.raises((physical.Refused, OSError)):
            absence_site.site_missing(5, attempt)
    stat_call.assert_called_once_with(attempt, dir_fd=5, follow_symlinks=False)
    with patch.object(os, "stat", side_effect=FileNotFoundError(errno.ENOENT, "missing")):
        absence_site.site_missing(5, attempt)
