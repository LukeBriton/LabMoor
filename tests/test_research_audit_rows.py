"""Read paths can group raw audit rows, never authority or decisions across snapshots."""

import sqlite3
from contextlib import closing
from unittest.mock import patch

import pytest
from test_research_control import peer as peer
from test_research_reading import begin, finish
from test_research_refusals import historic, unavailable
from test_research_verification import ledger, offline_state

from labmoor import transport
from labmoor.private import Problem
from labmoor.research import (
    audit_rows,
    fences,
    limits,
    offline,
    records,
    refusals,
    verification,
    views,
)


def original(home):
    with records.transaction(home) as db:
        db.execute("DROP INDEX research_audit_subject")


def receipts(peer):
    run = begin(peer)
    finish(peer, run)
    with records.browse(peer.home) as db:
        plan, entry = records.load(db, run)
        return run, plan["id"], entry["approval"]["grant"]


def test_one_scan_preserves_audit_order_duplicates_and_ledger_bytes(peer):
    home = peer.home
    run, plan_id, grant = receipts(peer)
    with records.browse(home) as db:
        expected = records.load(db, run)
        costs = limits.allocations(db, home=home)
        assert db._rows is None
    report = verification.verify(home)
    overview = views.index(home)
    original(home)
    before = offline_state(home)
    with patch.object(transport, "_run", side_effect=AssertionError):
        with offline.view(home) as db:
            queries = []
            db.set_trace_callback(queries.append)
            for _ in range(4):
                assert records.load(db, run) == expected
                assert records.plan(db, plan_id) == expected[0]
                assert len(audit_rows.original(db, grant, "research-authority")) == 1
                assert limits.allocations(db, home=home) == costs
            assert db.total_changes == 0 and db._rows
            assert len([q for q in queries if "operation IN (" in q and "CASE WHEN" in q]) == 1
            assert not any("FROM audit WHERE subject=" in q for q in queries)
        actual = verification.verify(home)
        assert report["ok"] and actual["ok"]
        assert actual["plans"] == report["plans"] and actual["runs"] == report["runs"]
        assert views.index(home)["counts"] == overview["counts"]
    assert offline_state(home) == before


@pytest.mark.parametrize(
    ("operation", "change", "reason"),
    [
        ("research-plan", "missing", "PLAN_HISTORY"),
        ("research-plan", "duplicate", "PLAN_HISTORY"),
        ("research-plan", "owner", "PLAN_HISTORY"),
        ("research-plan", "outcome", "PLAN_HISTORY"),
        ("research-send-fence", "missing", "STATE_HISTORY"),
        ("research-reserve", "duplicate", "STATE_HISTORY"),
        ("research-state", "outcome", "STATE_HISTORY"),
        ("research-state", "owner", "STATE_HISTORY"),
        ("research-authority", "duplicate", "APPROVAL_RECORD"),
        ("research-authority", "owner", "APPROVAL_RECORD"),
        ("research-authority", "missing", "APPROVAL_RECORD"),
    ],
)
def test_indexed_and_legacy_damage_agree(peer, operation, change, reason):
    home = peer.home
    run, plan_id, grant = receipts(peer)
    key = {"research-plan": plan_id, "research-authority": grant}.get(operation, run)
    with records.transaction(home) as db:
        command = {
            "missing": "DELETE FROM audit",
            "duplicate": "INSERT INTO audit SELECT * FROM audit",
            "owner": "UPDATE audit SET actor='another'",
            "outcome": "UPDATE audit SET outcome='changed'",
        }[change]
        effect = db.execute(command + " WHERE subject=? AND operation=?", (key, operation))
        assert effect.rowcount
        db.execute("DROP INDEX research_audit_subject")
    with patch.object(transport, "_run", side_effect=AssertionError):
        before = offline_state(home)
        with offline.view(home) as db:
            if reason != "APPROVAL_RECORD":
                with pytest.raises(Problem, match=reason):
                    records.load(db, run)
                assert db._rows
        old = verification.verify(home)
        assert not old["ok"]
        if reason == "APPROVAL_RECORD":
            assert old["runs"][0]["issues"] == [reason]
        assert offline_state(home) == before
        with closing(sqlite3.connect(ledger(home))) as db:
            fences.index(db)
        direct = verification.verify(home)
        for field in ("ok", "issues", "plans", "runs"):
            assert direct[field] == old[field]


def test_other_writer_cannot_leave_old_evidence_on_reused_connection(peer):
    home = peer.home
    run, plan_id, _ = receipts(peer)
    original(home)
    with offline.view(home) as db:
        records.load(db, run)
        assert db._rows
        db.execute("ROLLBACK")
        with records.transaction(home) as writer:
            writer.execute(
                "DELETE FROM audit WHERE subject=? AND operation='research-plan'", (plan_id,)
            )
        db.execute("BEGIN")
        with pytest.raises(Problem, match="PLAN_HISTORY"):
            records.load(db, run)
        assert db._rows is None
    with offline.view(home) as db, pytest.raises(Problem, match="PLAN_HISTORY"):
        records.load(db, run)


@pytest.mark.parametrize("case", ["row-limit", "byte-limit", "oversize", "null", "blob"])
def test_unsupported_rows_use_original_sql_without_partial_results(peer, case, monkeypatch):
    home = peer.home
    run, plan_id, _ = receipts(peer)
    original(home)
    if case == "row-limit":
        monkeypatch.setattr(audit_rows, "MAX_ROWS", 2)
    elif case == "byte-limit":
        monkeypatch.setattr(audit_rows, "MAX_BYTES", 120)
    else:
        value = {"oversize": "数" * 100, "null": None, "blob": b"marker"}[case]
        with records.transaction(home) as db:
            db.execute(
                "INSERT INTO audit VALUES('x','other','unused','research-state',?)", (value,)
            )
    with offline.view(home) as db:
        queries = []
        db.set_trace_callback(queries.append)
        assert records.load(db, run)[0]["id"] == plan_id
        assert db._rows is None and db.total_changes == 0
        assert any("FROM audit WHERE subject=" in q for q in queries)


def test_repeated_writes_always_read_the_new_evidence(peer):
    home = peer.home
    run, _, _ = receipts(peer)
    original(home)
    with records.transaction(home) as db:
        assert not isinstance(db, audit_rows.Reader)
        records.load(db, run)
        db.execute("DELETE FROM audit WHERE subject=? AND operation='research-send-fence'", (run,))
        with pytest.raises(Problem, match="STATE_HISTORY"):
            records.load(db, run)


@pytest.mark.parametrize("indexed", [True, False])
@pytest.mark.parametrize("invalid", ["unrelated", "unused-plan-time"])
def test_bad_text_outside_the_original_lookup_does_not_hide_recovery(peer, indexed, invalid):
    home = peer.home
    run, plan_id, _ = receipts(peer)
    with records.transaction(home) as db:
        if invalid == "unrelated":
            db.execute(
                "INSERT INTO audit VALUES('x','other','unused','research-state',"
                "CAST(X'80' AS TEXT))"
            )
        else:
            db.execute(
                "UPDATE audit SET at=CAST(X'80' AS TEXT) "
                "WHERE subject=? AND operation='research-plan'",
                (plan_id,),
            )
        if not indexed:
            db.execute("DROP INDEX research_audit_subject")
    with offline.view(home) as db:
        assert records.load(db, run)[0]["id"] == plan_id
        assert db._rows is None
    assert verification.verify(home, run)["ok"]


def test_invalid_essential_approval_text_still_stops_verification(peer):
    home = peer.home
    run, _, grant = receipts(peer)
    with records.transaction(home) as db:
        db.execute(
            "UPDATE audit SET at=CAST(X'80' AS TEXT) "
            "WHERE subject=? AND operation='research-authority'",
            (grant,),
        )
        db.execute("DROP INDEX research_audit_subject")
    with pytest.raises(Problem, match="LEDGER_UNAVAILABLE"):
        verification.verify(home, run)


def test_unindexed_refusal_checks_original_rows_in_sequence(peer):
    home = peer.home
    run = historic(peer)
    unavailable(peer, run)
    review = refusals.reconcile(home, run, None)
    with patch.object(transport, "_run", side_effect=AssertionError):
        refusals.reconcile(home, run, review["confirm"])
        with records.browse(home) as db:
            plan, entry = records.load(db, run)
            states = list(audit_rows.history(db, run, refusal=True))
            decision = audit_rows.original(db, plan["id"], "research-plan")
        original(home)
        with records.browse(home) as db:
            assert records.load(db, run) == (plan, entry)
            assert list(audit_rows.history(db, run, refusal=True)) == states
            assert audit_rows.original(db, plan["id"], "research-plan") == decision
            assert db._rows
        assert verification.verify(home)["ok"]
        with records.transaction(home) as db:
            # Exchanging two early state digests leaves the latest state untouched.
            rows = db.execute(
                "SELECT rowid,outcome FROM audit WHERE subject=? AND operation='research-state' "
                "ORDER BY rowid LIMIT 2",
                (run,),
            ).fetchall()
            assert rows[0][1] != rows[1][1]
            db.executemany(
                "UPDATE audit SET outcome=? WHERE rowid=?",
                [(rows[1][1], rows[0][0]), (rows[0][1], rows[1][0])],
            )
        with records.browse(home) as db, pytest.raises(Problem, match=refusals.INVALID):
            records.load(db, run)
