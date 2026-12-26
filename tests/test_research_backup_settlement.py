"""Closed local permissions and transports are distinct from remote job states."""

from unittest.mock import patch

import pytest
from test_research_backup import revoke, saved
from test_research_control import peer as peer
from test_research_download import Output
from test_research_reading import advance, begin
from test_research_routes import register, review, send
from test_research_verification import offline_state

from labmoor import transport
from labmoor.execution import codec, ledger
from labmoor.private import Problem, decode, digest, encode
from labmoor.research import access, backup, backup_settlement, control, records, verification


@pytest.mark.parametrize(
    "damage",
    [
        "DELETE FROM research_grants",
        "DELETE FROM research_calls",
        "DELETE FROM audit WHERE operation='research-authority'",
        "DELETE FROM audit WHERE operation='research-revoke'",
        "DELETE FROM audit WHERE operation='research-install' AND length(subject)=32",
        "DELETE FROM audit WHERE operation='research-transport'",
        "DELETE FROM research_calls WHERE id=(SELECT id FROM research_calls LIMIT 1)",
        "UPDATE research_grants SET revoked='2099-01-01T00:00:00+00:00'",
        "UPDATE research_grants SET revoked='2000-01-01T00:00:00+00:00'",
        "UPDATE research_grants SET digest=id",
        "UPDATE research_grants SET body=x'00'",
        "UPDATE research_calls SET finished='invalid'",
        "UPDATE research_calls SET outcome=NULL",
        "UPDATE research_calls SET received=NULL",
        "UPDATE research_calls SET host='different'",
        "UPDATE research_calls SET grant_id='other'",
        "UPDATE research_calls SET intent=x'00'",
        "UPDATE audit SET at='2099-01-01T00:00:00+00:00' WHERE operation='research-transport'",
        "UPDATE audit SET outcome='OTHER' WHERE operation='research-revoke'",
        "UPDATE audit SET outcome='OTHER' WHERE operation='research-transport'",
        "UPDATE audit SET rowid=-1 WHERE operation='research-authority' AND "
        "subject=(SELECT id FROM research_grants ORDER BY rowid DESC LIMIT 1)",
        "UPDATE audit SET rowid=(SELECT MAX(rowid)+1 FROM audit) WHERE "
        "operation='research-install' AND length(subject)=32",
        "UPDATE audit SET rowid=-1 WHERE operation='research-revoke' AND "
        "subject=(SELECT id FROM research_grants ORDER BY rowid LIMIT 1)",
        "INSERT INTO audit SELECT * FROM audit WHERE operation='research-authority' LIMIT 1",
        "INSERT INTO audit SELECT * FROM audit WHERE operation='research-transport' LIMIT 1",
        "INSERT INTO audit SELECT at,actor,subject,operation,'bad' FROM audit "
        "WHERE operation='research-hello' LIMIT 1",
    ],
)
def test_export_refuses_incomplete_authority_or_transport_evidence(peer, damage):
    peer.prepare()
    home = peer.home
    revoke(home)
    before = backup.prepare(home, None)
    with records.transaction(home) as db:
        assert db.execute(damage).rowcount > 0
    # Confirmation normally acquires both local locks, creating them on first use.
    with access.local_lock(home, "workbench"):
        pass
    damaged = offline_state(home)
    with (
        patch.object(transport, "_run", side_effect=AssertionError),
        patch.object(backup.archive, "publish", side_effect=AssertionError),
    ):
        for confirm in (None, before["confirm"]):
            with pytest.raises(Problem, match="AUTHORITY_UNSETTLED"):
                backup.prepare(home, confirm)
    assert damaged == offline_state(home)


def test_existing_archive_check_remains_independent_of_current_calls(peer):
    peer.prepare()
    revoke(peer.home)
    key = saved(peer.home)
    with records.transaction(peer.home) as db:
        db.execute("DELETE FROM research_calls")
    result = backup.verify(peer.home, key)
    assert result["verified"] and not result["includes_transport"] and not result["restore"]
    with pytest.raises(Problem, match="AUTHORITY_UNSETTLED"):
        backup.prepare(peer.home, None)


@pytest.mark.parametrize("field", ["binding", "scope", "grant"])
def test_matching_intent_audit_cannot_replace_the_original_approval(peer, field):
    peer.prepare()
    revoke(peer.home)
    with records.transaction(peer.home) as db:
        key, raw = db.execute("SELECT id,intent FROM research_calls LIMIT 1").fetchone()
        intent = decode(raw)
        intent[field] = "0" * len(intent[field])
        db.execute("UPDATE research_calls SET intent=? WHERE id=?", (encode(intent), key))
        db.execute(
            "UPDATE audit SET outcome=? WHERE subject=? AND operation=?",
            (digest(intent), key, "research-" + intent["operation"]),
        )
    with pytest.raises(Problem, match="AUTHORITY_UNSETTLED"):
        backup.prepare(peer.home, None)


def test_checks_old_invocations_without_per_call_queries(peer):
    peer.prepare()
    home = peer.home
    with records.transaction(home) as db:
        host, grant, raw = db.execute(
            "SELECT host,grant_id,intent FROM research_calls ORDER BY rowid DESC LIMIT 1"
        ).fetchone()
        hello = decode(raw)
        assert hello["operation"] == "hello"
        for _ in range(128):
            key = codec.identifier().replace("-", "")
            intent = dict(hello, id=key, at=codec.now())
            ledger.audit(db, key, "research-hello", digest(intent))
            db.execute(
                "INSERT INTO research_calls VALUES (?,?,?,?,?,NULL,?)",
                (key, host, grant, encode(intent), "SSH_TIMEOUT", codec.now()),
            )
            ledger.audit(db, key, "research-transport", "SSH_TIMEOUT")
    revoke(home)
    with records.browse(home) as db:
        queries = []
        db.set_trace_callback(queries.append)
        backup_settlement.check(home, db)
        db.set_trace_callback(None)
    assert len(queries) == 3 and all(q.startswith("SELECT ") for q in queries)
    with records.transaction(home) as db:
        db.execute("UPDATE research_calls SET outcome=NULL WHERE rowid=1")
    with pytest.raises(Problem, match="AUTHORITY_UNSETTLED"):
        backup.prepare(home, None)


@pytest.mark.parametrize("mode", ["unused", "incompatible", "lose-submit", "running", "revoking"])
def test_closed_local_history_accepts_partial_failure_and_remote_uncertainty(peer, mode):
    home = peer.home
    plan, stamp, grant = peer.prepare()

    def interrupted(*args, **kwargs):
        answer = peer.receive(*args, **kwargs)
        access.revoke(home, grant)
        return answer

    peer.mode = mode
    if mode == "revoking":
        # Revocation can race a previously approved call. No subsequent call may start.
        with (
            patch.object(transport, "_run", side_effect=interrupted),
            pytest.raises(Problem, match="NOT_AUTHORIZED"),
        ):
            control.apply(home, plan["id"], stamp, grant)
    elif mode in ("incompatible", "lose-submit"):
        with pytest.raises(Problem, match="HANDSHAKE_MISMATCH|SSH_TIMEOUT"):
            control.apply(home, plan["id"], stamp, grant)
    elif mode == "running":
        assert control.apply(home, plan["id"], stamp, grant)["execution"] == "RUNNING"
    assert verification.verify(home)["ok"]
    with pytest.raises(Problem, match="AUTHORITY_UNSETTLED"):
        backup.prepare(home, None)
    revoke(home)
    # Before 17d3e66 each repeated cleanup updated the timestamp and appended a revocation.
    with records.transaction(home) as db:
        db.execute("UPDATE research_grants SET revoked=? WHERE id=?", (codec.now(), grant))
        ledger.audit(db, grant, "research-revoke", "REVOKED")
    assert backup.verify(home, saved(home))["verified"]


def test_alternate_route_uses_a_separate_transport_channel(peer):
    run = begin(peer)
    send(peer, review(peer, run, register(peer, run)))
    revoke(peer.home)
    assert backup.verify(peer.home, saved(peer.home))["verified"]


def test_object_download_uses_read_intents_but_download_authority(peer):
    result = Output(peer)
    with patch.object(transport, "_run", side_effect=result.read):
        assert advance(result.app, result.open())["outcome"] == "VERIFIED"
    revoke(peer.home)
    assert backup.verify(peer.home, saved(peer.home))["verified"]
