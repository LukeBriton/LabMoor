"""Offline timing evidence with no route changes, credentials or recovery decisions."""

from dataclasses import replace
from unittest.mock import patch

import pytest
from test_research_access import local_result
from test_research_actions import approved
from test_research_cli import call
from test_research_control import peer as peer

from labmoor import inventory, transport
from labmoor.private import Problem, decode, encode
from labmoor.research import connections, records, views


def fail(peer):
    capture = transport.Capture(b"", b"secret fixture error", None, "SSH_TIMEOUT", sent=True)
    with patch.object(transport, "_run", return_value=(None, capture)) as sent:
        with pytest.raises(Problem, match="SSH_TIMEOUT"):
            approved(peer.home, "observe", dict(host=peer.host.id))
        assert sent.call_count == 1


def test_actual_streak_and_recovery_are_separate_from_route_claims(peer, capsys):
    home = peer.home
    before = connections.inspect(home)
    assert before["external_only"] and before["external"] == 1 and before["native"] == 0
    first = before["nodes"][0]
    assert first["mode"] == "external-overlay" and first["state"] == "OK" and first["last_ok"]
    fail(peer)
    fail(peer)
    with records.transaction(home) as db:
        rows = db.execute(
            "SELECT intent,finished FROM research_calls ORDER BY rowid DESC LIMIT 3"
        ).fetchall()
    expected = dict(
        first,
        state="FAILED",
        first_requested=decode(rows[1][0])["at"],
        first_failed=rows[1][1],
        last_failed=rows[0][1],
        failures=2,
    )
    assert first["last_ok"] == rows[2][1]
    assert views.index(home)["connections"]["nodes"] == [expected]
    file = home / "execution" / "ledger.sqlite3"
    saved = file.read_bytes()
    with (
        patch.object(transport, "_run", side_effect=AssertionError),
        patch.object(inventory, "trust_bytes", side_effect=AssertionError),
        patch.object(transport, "invocation", side_effect=AssertionError),
    ):
        data = call(capsys, home, "connections")["connections"]
        assert data["nodes"] == [expected]
        assert file.read_bytes() == saved
        assert all(
            k not in encode(data)
            for k in (b"worker", b"fixture", b".invalid", b"secret", b"reference")
        )
    with patch.object(connections, "WINDOW", 1):
        limited = connections.inspect(home)["nodes"][0]
        assert limited["limited"] and limited["last_ok"] is None and limited["failures"] == 1
    with patch.object(transport, "_run", side_effect=local_result):
        approved(home, "observe", dict(host=peer.host.id))
    fresh = connections.inspect(home)["nodes"][0]
    assert fresh["state"] == "OK" and fresh["failures"] == 0 and fresh["first_failed"] is None


def test_mixed_inventory_is_not_evidence_of_independent_reachability(peer):
    native = replace(peer.host, id="another", alias="another", mode="native")
    inventory.save(peer.home, native, native.profile)
    data = connections.inspect(peer.home)
    assert data["native"] == data["external"] == 1 and not data["external_only"]
    assert data["nodes"][1]["mode"] == "native"
    assert data["nodes"][1]["state"] == "NO_HISTORY" and data["nodes"][1]["last_ok"] is None


@pytest.mark.parametrize(
    "action,state",
    [
        ("intent", "UNVERIFIABLE"),
        ("end", "UNVERIFIABLE"),
        ("clock", "UNVERIFIABLE"),
        ("incomplete", "INCOMPLETE"),
        ("duplicate", "UNVERIFIABLE"),
        ("wrong-actor", "UNVERIFIABLE"),
        ("unknown", "OTHER"),
        ("missing", "UNVERIFIABLE"),
    ],
)
def test_incomplete_or_corrupt_evidence_never_declares_reachability(peer, action, state):
    with records.transaction(peer.home) as db:
        key, raw = db.execute(
            "SELECT id,intent FROM research_calls ORDER BY rowid DESC LIMIT 1"
        ).fetchone()
        if action == "intent":
            db.execute(
                "UPDATE research_calls SET intent=? WHERE id=?",
                (encode(dict(decode(raw), sent_bytes=42)), key),
            )
        if action == "end":
            db.execute("UPDATE research_calls SET finished='secret' WHERE id=?", (key,))
        if action == "clock":
            db.execute(
                "UPDATE research_calls SET finished='2999-01-01T00:00:00+00:00' WHERE id=?", (key,)
            )
        if action in {"incomplete", "missing"}:
            db.execute(
                "DELETE FROM audit WHERE subject=? AND operation='research-transport'", (key,)
            )
        if action == "incomplete":
            db.execute(
                "UPDATE research_calls SET outcome=NULL,finished=NULL,received=NULL WHERE id=?",
                (key,),
            )
        if action == "duplicate":
            db.execute("INSERT INTO audit SELECT * FROM audit WHERE subject=?", (key,))
        if action == "wrong-actor":
            db.execute("UPDATE audit SET actor='other' WHERE subject=?", (key,))
        if action == "unknown":
            db.execute("UPDATE research_calls SET outcome='secret' WHERE id=?", (key,))
            db.execute(
                "UPDATE audit SET outcome='secret' WHERE subject=? "
                "AND operation='research-transport'",
                (key,),
            )
    item = connections.inspect(peer.home)["nodes"][0]
    assert item["state"] == state and item["last_ok"] is None and item["first_failed"] is None
    assert b"secret" not in encode(item)
