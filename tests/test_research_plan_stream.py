"""A streamed queue verifies every selected plan against exactly one original decision."""

from __future__ import annotations

import pytest
from test_research_control import peer as peer
from test_research_matrix import batch
from test_research_verification import offline_state

from labmoor.private import Problem
from labmoor.research import drafts, offline, records, verification, views


@pytest.mark.parametrize("indexed", [True, False])
def test_stream_matches_individual_checks_including_withdrawn_rows(peer, indexed):
    _, group = batch(peer)
    row = group["rows"][0]
    drafts.change(peer.home, "withdraw", row["draft"], row["confirm"])
    if not indexed:
        with records.transaction(peer.home) as db:
            db.execute("DROP INDEX research_audit_subject")
    before = offline_state(peer.home)
    with offline.view(peer.home) as db:
        expected = [records.plan(db, key) for key in records.pending(db, 10)]
        queries = []
        db.set_trace_callback(queries.append)
        assert list(records.open_plans(db)) == expected
        assert not db.total_changes
        if indexed:
            assert len([q for q in queries if "LEFT JOIN audit AS a" in q]) == 1
            assert not any("FROM audit WHERE subject=" in q for q in queries)
        all_plans = {p["id"]: p for p in records.audited_plans(db)}
        assert len(all_plans) == 5
        assert row["draft"] in all_plans and row["draft"] not in [p["id"] for p in expected]
        assert {p["id"]: p for p in expected} == {
            k: v for k, v in all_plans.items() if k != row["draft"]
        }
    assert offline_state(peer.home) == before


@pytest.mark.parametrize("indexed", [True, False])
@pytest.mark.parametrize("change", ["missing", "double", "actor", "value", "null", "binary"])
def test_first_yield_and_full_read_refuse_inconsistent_audit(peer, indexed, change):
    _, group = batch(peer)
    subject = group["rows"][-1]["draft"]
    command = {
        "missing": "DELETE FROM audit",
        "double": "INSERT INTO audit SELECT * FROM audit",
        "actor": "UPDATE audit SET actor='another'",
        "value": "UPDATE audit SET outcome='changed'",
        "null": "UPDATE audit SET actor=NULL",
        "binary": "UPDATE audit SET outcome=CAST(outcome AS BLOB)",
    }[change]
    with records.transaction(peer.home) as db:
        if not indexed:
            db.execute("DROP INDEX research_audit_subject")
        db.execute(command + " WHERE subject=? AND operation='research-plan'", (subject,))
    with offline.view(peer.home) as db:
        with pytest.raises(Problem, match="PLAN_HISTORY"):
            next(records.open_plans(db))
        with pytest.raises(Problem, match="PLAN_HISTORY"):
            list(records.audited_plans(db))
        with pytest.raises(Problem, match="PLAN_HISTORY"):
            records.plan(db, subject)
    with pytest.raises(Problem, match="PLAN_HISTORY"):
        views.index(peer.home)
    report = verification.verify(peer.home)
    assert not report["ok"] and "PLAN_HISTORY" in report["issues"]


def test_a_new_read_never_reuses_an_old_confirmation(peer):
    _, group = batch(peer)
    subject = group["rows"][0]["draft"]
    with offline.view(peer.home) as db:
        assert len(list(records.open_plans(db))) == 5
    with records.transaction(peer.home) as db:
        db.execute("DELETE FROM audit WHERE subject=? AND operation='research-plan'", (subject,))
    with offline.view(peer.home) as db, pytest.raises(Problem, match="PLAN_HISTORY"):
        list(records.open_plans(db))
