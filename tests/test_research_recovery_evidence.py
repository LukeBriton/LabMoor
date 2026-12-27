"""Lost and contradictory evidence in disposable SQLite roots, never a real channel."""

from __future__ import annotations

import os
import sqlite3
from copy import deepcopy
from datetime import timedelta
from unittest.mock import patch

import pytest
from test_research_absence import act
from test_research_absence import expired as expired
from test_research_absence import lost as lost
from test_research_control import peer as peer
from test_research_known_drift import drift
from test_research_plan_replay import completed, reserve
from test_research_reading import begin, finish
from test_research_recovery_review import inspect, one, snapshot
from test_research_refusals import historic, unavailable

from labmoor import state, transport
from labmoor.execution import codec, ledger
from labmoor.private import Problem, digest, encode, write
from labmoor.research import (
    absence,
    access,
    control,
    deployment,
    records,
    recovery,
    refusals,
    survey,
)
from labmoor.research import protocol as wire


def test_expired_handshake_and_missing_reply_only_count_as_absence_after_reconciliation(expired):
    peer = expired
    home, run = peer.home, peer.run
    undecided = one(home, run)
    assert undecided["proof"] == "NONE" and undecided["next_step"] == "RECONCILE_ORIGINAL"
    assert undecided["phase"] == "AMBIGUOUS" and undecided["held"]
    act(peer, "inspect-absence", run=run)
    # Even a successful dedicated probe alone has not made the operator's decision.
    assert one(home, run) == undecided
    approval = absence.reconcile(home, run, None)
    absence.reconcile(home, run, approval["confirm"])
    peer.time += timedelta(days=3)
    before = snapshot(home)
    row = one(home, run)
    assert row["proof"] == "ABSENCE" and not row["held"]
    assert row["phase"] == "REJECTED" and row["fence"] == "CROSSED"
    assert row["accepted_at"] is row["started_at"] is row["finished_at"] is None
    assert row["next_step"] == "REVIEW_REFUSAL" and int(row["storage_bytes"]) > 0
    assert inspect(home)["held"] == 0 and snapshot(home) == before
    assert peer.hits.count("absence") == peer.hits.count("submit") == 1
    with records.transaction(home) as db:
        db.execute("DELETE FROM research_calls WHERE rowid=(SELECT max(rowid) FROM research_calls)")
    for args in ({}, {"run": run}):
        with pytest.raises(Problem, match="ABSENCE_UNPROVEN"):
            inspect(home, **args)


@pytest.mark.parametrize("legacy", [False, True])
def test_archive_is_required_for_a_reconciled_direct_refusal_even_outside_page(peer, legacy):
    home = peer.home
    run = historic(peer)
    unavailable(peer, run)
    pending = one(home, run)
    assert pending["proof"] == "NONE" and pending["held"] and pending["gpu_slots"] == 2
    with records.transaction(home) as db:
        _, entry, proof = refusals.review(home, db, run)
        journal = proof["journals"][-1]
        if legacy:
            proof.pop("journals")
            proof.pop("trace")
            proof["version"] = refusals.LEGACY
        refusals.save(db, entry, proof)
    before = snapshot(home)
    solved = one(home, run)
    assert solved["fence"] == "CROSSED" and solved["proof"] == "REFUSAL"
    assert solved["next_step"] == "REVIEW_REFUSAL" and not solved["held"]
    assert solved["accepted_at"] is solved["started_at"] is solved["finished_at"] is None
    assert solved["phase"] == "REJECTED" and solved["execution"] == "REJECTED"
    assert 0 < int(solved["storage_bytes"]) < int(pending["storage_bytes"])
    assert journal not in str(solved) and "VRAM_LOW" not in str(solved)
    assert inspect(home)["total"] == 1 and inspect(home)["items"] == []
    assert snapshot(home) == before
    (home / "transport" / (journal + ".json")).write_bytes(b"private event")
    damaged = snapshot(home)
    for args in ({}, {"run": run}, {"before": run}):
        with pytest.raises(Problem, match="^REFUSAL_UNPROVEN$"):
            inspect(home, **args)
    assert peer.commands.count("submit") == 1 and snapshot(home) == damaged


@pytest.mark.parametrize(
    "change,expected",
    [
        ("boot", ["BOOT_CHANGED"]),
        ("node", ["NODE_CHANGED"]),
        ("mount", ["STORAGE_CHANGED"]),
        ("unavailable", ["STORAGE_UNVERIFIED"]),
        ("multiple", ["BOOT_CHANGED", "STORAGE_CHANGED"]),
    ],
)
def test_drift_only_uses_matching_audited_surveys_and_does_not_release_anything(
    peer, change, expected
):
    home, run = peer.home, begin(peer)
    report = deepcopy(peer.report)
    if change in ("boot", "multiple"):
        report["node"]["boot"] = codec.identifier()
    if change in ("mount", "multiple"):
        report["storage"]["result"]["path"]["chain"][0]["identity"][1] += 1
    if change == "node":
        report["node"]["uid"] += 1
    if change == "unavailable":
        report["storage"] = dict(ok=False, error="private-site-message")
    scope = survey.validate(peer.profile)
    access.keep(home, peer.host, "survey", peer.binding, dict(scope=scope, report=report))
    access.keep(home, peer.host, "survey", peer.binding, {}, "SSH_TIMEOUT")
    access.keep(home, peer.host, "survey", digest("other"), dict(scope=scope, report=peer.report))
    before = snapshot(home)
    row = one(home, run)
    assert row["changes"] == expected and row["issues"] == ["DEPLOYMENT_DRIFT"]
    assert row["held"] and row["next_step"] == "REVIEW_IDENTITY"
    assert row["execution"] == "RUNNING" and row["proof"] == "RECEIPT"
    assert report["node"]["boot"] not in str(row) and "private" not in str(row)
    assert snapshot(home) == before
    peer.update()
    assert one(home, run)["issues"] == []


def test_issues_are_independent_and_do_not_override_terminal_or_unsent_evidence(peer):
    home, done = peer.home, completed(peer)
    queued = reserve(peer)["run"]
    peer.input["argv"] = ["later"]
    second = reserve(peer)["run"]
    control.abandon_unsent(home, second)
    drift(peer)
    write(state.record_path(home, peer.host, "unverified"), {})
    (home / "research" / "archives" / (peer.plan["target"]["runner"] + ".pyz")).write_bytes(b"bad")
    expected = {"IDENTITY_REVIEW", "RUNNER_REVIEW", "DEPLOYMENT_DRIFT"}
    for run, step in ((done, "REVIEW_RESULT"), (queued, "CHECK_SENDER"), (second, "UNSENT")):
        row = one(home, run)
        assert row["changes"] == ["BOOT_CHANGED"] and set(row["issues"]) == expected
        assert row["next_step"] == step and row["held"] == (run == queued)
    assert inspect(home)["held"] == 1


@pytest.mark.parametrize("fault", ["original", "current", "body", "actor", "at"])
def test_survey_damage_is_described_without_exposing_the_failure(peer, fault):
    home, run = peer.home, begin(peer)
    latest = drift(peer)
    with records.transaction(home) as db:
        if fault == "body":
            db.execute("UPDATE research_observations SET body=? WHERE id=?", (b"private", latest))
        elif fault == "actor":
            db.execute("UPDATE audit SET actor='private' WHERE subject=?", (latest,))
        elif fault == "at":
            db.execute("UPDATE research_observations SET at='private' WHERE id=?", (latest,))
        else:
            key = peer.plan["survey"] if fault == "original" else latest
            db.execute("DELETE FROM audit WHERE operation='research-survey' AND subject=?", (key,))
    row = one(home, run)
    assert row["changes"] == [] and row["issues"] == ["SURVEY_REVIEW"]
    assert row["next_step"] == "REVIEW_IDENTITY" and row["held"]
    assert "private" not in str(row)


def test_identity_review_precedes_cancel_advice_without_losing_the_intent(peer):
    home, run = peer.home, begin(peer)
    control.recover(home, run, "cancel", peer.recovery(run))
    with patch.object(deployment, "bound_group", side_effect=Problem("sensitive name")):
        row = one(home, run)
    assert row["issues"] == ["IDENTITY_REVIEW"]
    assert row["next_step"] == "REVIEW_IDENTITY" and row["control"] == "CANCEL_REQUESTED"
    assert "sensitive" not in str(row) and row["held"]


@pytest.mark.parametrize(
    "sql,code",
    [
        ("DELETE FROM research_runs", "RESERVATION_HISTORY"),
        ("DELETE FROM research_plans", "LEDGER_CONFLICT"),
        ("UPDATE research_plans SET digest='damaged'", "PLAN_CORRUPT"),
        ("UPDATE research_runs SET digest='damaged'", "LEDGER_CONFLICT"),
        ("UPDATE research_runs SET body=x'7b7d'", "LEDGER_CONFLICT"),
        ("DELETE FROM audit WHERE operation='research-plan'", "PLAN_HISTORY"),
        ("DELETE FROM audit WHERE operation='research-reserve'", "RESERVATION_HISTORY"),
        ("DELETE FROM audit WHERE operation='research-send-fence'", "STATE_HISTORY"),
        ("DELETE FROM research_grants", "APPROVAL_MISSING"),
        ("UPDATE research_grants SET body=CAST(body || ' ' AS BLOB)", "APPROVAL_MISMATCH"),
        ("DELETE FROM audit WHERE operation='research-authority'", "APPROVAL_MISMATCH"),
        ("DELETE FROM research_deployments", "DEPLOYMENT_CHANGED"),
        ("UPDATE research_deployments SET host='private'", "DEPLOYMENT_CHANGED"),
        ("UPDATE research_deployments SET state='INSTALLED'", "DEPLOYMENT_CHANGED"),
        (
            "UPDATE audit SET actor='private' WHERE operation='research-reserve'",
            "RESERVATION_HISTORY",
        ),
        ("UPDATE audit SET outcome='bad' WHERE operation='research-state'", "STATE_HISTORY"),
        ("DROP TABLE research_runs", "RESEARCH_LEDGER_MISSING"),
    ],
)
def test_damaged_ledger_cannot_turn_into_an_empty_or_successful_view(peer, sql, code):
    home, run = peer.home, begin(peer)
    with records.transaction(home) as db:
        db.execute(sql)
    before = snapshot(home)
    for args in ({}, {"run": run}):
        with pytest.raises(Problem) as refused:
            inspect(home, **args)
        assert str(refused.value) == refused.value.code == code
    assert snapshot(home) == before


def replace_entry(db, run, entry):
    # Model consistent outer checksums while changing the underlying observation.
    db.execute(
        "UPDATE research_runs SET body=?,digest=? WHERE id=?",
        (encode(entry), digest(entry), run),
    )
    db.execute(
        "UPDATE audit SET outcome=? WHERE rowid=(SELECT max(rowid) FROM audit "
        "WHERE operation='research-state' AND subject=?)",
        (digest(entry), run),
    )


@pytest.mark.parametrize(
    "part,name,value",
    [
        ("status", "execution", "PRIVATE_DETAILS"),
        ("status", "execution", "SUCCEEDED"),
        ("status", "execution", "STARTING"),
        ("status", "pending", 1),
        ("status", "observed_at", "private-date"),
        ("status", "phase", "FAILED"),
        ("status", "extra", "private note"),
        ("preflight", "contract", "other"),
        ("preflight", "observed", {}),
        ("preflight", "extra", 42),
        (None, "release_at", "private-date"),
        (None, "phase", "NOT_SENT"),
    ],
)
def test_malformed_axes_fences_or_receipts_never_escape_to_the_operator(peer, part, name, value):
    home, run = peer.home, begin(peer)
    with records.transaction(home) as db:
        _, entry = records.load(db, run)
        (entry if part is None else entry[part])[name] = value
        replace_entry(db, run, entry)
    with pytest.raises(Problem) as refused:
        one(home, run)
    assert "private" not in str(refused.value).lower()


def test_terminal_execution_must_agree_with_the_replayed_exit(peer):
    home, run = peer.home, begin(peer)
    finish(peer, run)
    with records.transaction(home) as db:
        _, entry = records.load(db, run)
        entry["status"]["execution"] = "FAILED"
        replace_entry(db, run, entry)
    with pytest.raises(Problem):
        inspect(home)


def test_hidden_or_already_ended_rows_are_verified_even_when_page_is_full(peer):
    home, done = peer.home, completed(peer)
    run = reserve(peer)["run"]
    with records.transaction(home) as db:
        db.execute("DELETE FROM audit WHERE subject=? AND operation='research-send-fence'", (done,))
    for args in ({"limit": 1}, {"before": done}):
        with pytest.raises(Problem, match="STATE_HISTORY"):
            inspect(home, **args)
    assert one(home, run)["held"]


@pytest.mark.parametrize(
    "fault,code",
    [
        (Problem("private exception text"), "LEDGER_CONFLICT"),
        (ValueError("private host"), "LEDGER_CONFLICT"),
        (OSError("private path"), "LEDGER_CONFLICT"),
        (sqlite3.OperationalError("private ledger"), "LEDGER_UNAVAILABLE"),
    ],
)
def test_errors_are_closed_codes_and_consumer_data_are_never_returned(peer, fault, code):
    run = begin(peer)
    with (
        patch.object(records, "load", side_effect=fault),
        patch.object(transport, "_run", side_effect=AssertionError),
        pytest.raises(Problem) as caught,
    ):
        recovery.inspect(peer.home, {"run": run})
    assert str(caught.value) == code


def test_cloned_or_linked_or_missing_ledger_does_not_initialize_replacements(tmp_path):
    old = tmp_path / "empty"
    with ledger.transaction(old):
        pass
    before = snapshot(old)
    with pytest.raises(Problem, match="RESEARCH_LEDGER_MISSING"):
        inspect(old)
    assert snapshot(old) == before
    alias = tmp_path / "alias"
    (alias / "execution").mkdir(parents=True, mode=0o700)
    os.link(old / "execution" / "ledger.sqlite3", alias / "execution" / "ledger.sqlite3")
    for directory in (old, alias):
        with pytest.raises(Problem):
            inspect(directory)


@pytest.mark.parametrize("fault", ["reserve", "send-fence", "missing", "capacity"])
def test_earlier_approval_and_send_evidence_cannot_be_replaced_by_a_valid_last_row(peer, fault):
    home, run = peer.home, begin(peer)
    with records.transaction(home) as db:
        if fault == "capacity":
            _, entry = records.load(db, run)
            # Both values satisfy admission, but only one matched the actual send decision.
            entry["preflight"]["observed"]["cpu"] += 1
            replace_entry(db, run, entry)
        else:
            action = "send-fence" if fault == "missing" else fault
            command = "DELETE FROM audit" if fault == "missing" else "UPDATE audit SET outcome=?"
            values = () if fault == "missing" else (digest("other"),)
            db.execute(
                command
                + " WHERE rowid=(SELECT rowid+1 FROM audit WHERE operation=? AND subject=?)",
                (*values, "research-" + action, run),
            )
        # The ordinary historical loader only verifies the most recent state seal.
        records.load(db, run)
    with pytest.raises(Problem, match="STATE_HISTORY|SEND_FENCE"):
        inspect(home)


def test_expiry_is_bound_to_the_approved_plan_and_the_original_grant(peer):
    plan = reserve(peer)
    with records.transaction(peer.home) as db:
        _, entry = records.load(db, plan["run"])
        sub = entry["submission"]
        sub["expires"] = "2099-01-01T00:00:00+00:00"
        entry["submission_digest"] = wire.submission(sub)
        replace_entry(db, plan["run"], entry)
    with pytest.raises(Problem, match="APPROVAL_MISMATCH"):
        inspect(peer.home)


def test_order_is_the_original_reservation_order_not_the_current_physical_row_order(peer):
    first = reserve(peer)["run"]
    peer.input["argv"] = ["another"]
    second = reserve(peer)["run"]
    with records.transaction(peer.home) as db:
        db.execute("UPDATE research_runs SET rowid=100 WHERE id=?", (first,))
    first_page = inspect(peer.home, limit=1)
    assert first_page["next"] == second
    assert inspect(peer.home, before=second)["items"][0]["run"] == first


def test_sqlite_reader_rejects_writes_to_the_shared_snapshot(peer):
    run = begin(peer)
    original = records.load
    seen = []

    def load(db, key):
        assert db.in_transaction and db.execute("PRAGMA query_only").fetchone() == (1,)
        with pytest.raises(sqlite3.OperationalError):
            db.execute("UPDATE research_runs SET digest='other'")
        assert db.total_changes == 0
        seen.append(key)
        return original(db, key)

    with patch.object(records, "load", side_effect=load):
        assert inspect(peer.home)["held"] == 1
    assert seen == [run]
