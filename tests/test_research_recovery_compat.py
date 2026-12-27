"""Synthetic v3 ledgers before and after state sealing, including partial evidence loss."""

from __future__ import annotations

from unittest.mock import patch

import pytest
from test_research_control import Local
from test_research_control import peer as peer
from test_research_plan_replay import reserve
from test_research_reading import begin, finish
from test_research_recovery_evidence import replace_entry
from test_research_recovery_review import inspect, one, snapshot

from labmoor import transport
from labmoor.private import Problem, decode, digest, encode
from labmoor.research import control, deployment, offline, records

BROKEN = "RESERVATION_HISTORY|STATE_HISTORY|LEDGER_CONFLICT"


def test_early_deployment_without_seals_can_gain_new_history_and_new_reservations(tmp_path):
    legacy = Local(tmp_path, version=deployment.LEGACY)
    with patch.object(transport, "_run", side_effect=legacy.receive):
        legacy.setup()
        home, run = legacy.home, begin(legacy)
        with records.transaction(home) as db:
            # Early 3.1 recorded the group on the plan but not on the installation.
            item = decode(db.execute("SELECT body FROM research_deployments").fetchone()[0])
            del item["capacity_group"]
            db.execute(
                "UPDATE research_deployments SET body=?,digest=?", (encode(item), digest(item))
            )
            db.execute("DROP TABLE research_plan_closures")
            db.execute("DROP INDEX research_audit_subject")
            db.execute("DELETE FROM audit WHERE operation='research-state'")
        before = snapshot(home)
        original = one(home, run)
        assert original["proof"] == "RECEIPT" and original["held"] and not original["issues"]
        assert snapshot(home) == before

        legacy.mode = "lose-status"
        with pytest.raises(Problem, match="SSH_TIMEOUT"):
            control.recover(home, run, "status", legacy.recovery(run))
        stale = one(home, run)
        assert stale["attempt"] == original["attempt"]
        assert stale["observed_at"] == original["observed_at"]
        assert stale["execution"] == "RUNNING" and stale["observation"] == "UNREACHABLE"
        assert stale["held"] and stale["next_step"] == "RECONCILE_ORIGINAL"
        legacy.mode = None
        control.recover(home, run, "status", legacy.recovery(run))
        legacy.input = dict(legacy.input, argv=["later"], cpu=1, memory_mib=128)
        newer = reserve(legacy)["run"]
        page = inspect(home, limit=1)
        assert page["total"] == page["held"] == 2
        assert page["cpu"] == original["cpu"] + 1
        assert page["memory_mib"] == original["memory_mib"] + 128
        assert page["next"] == newer
        assert inspect(home, before=newer)["items"][0]["run"] == run
        with offline.view(home) as db:
            seals = db.execute(
                "SELECT count(*) FROM audit WHERE subject=? AND operation='research-state'", (run,)
            ).fetchone()
            assert seals == (2,)  # Only the two new status observations are sealed.
        finish(legacy, run)
        remaining = inspect(home)
        assert remaining["total"] == 2 and remaining["held"] == remaining["cpu"] == 1
        assert remaining["memory_mib"] == 128 and remaining["items"][0]["run"] == newer
        assert one(home, run)["proof"] == "TERMINAL"
        control.abandon_unsent(home, newer)
        empty = inspect(home)
        assert empty["total"] == 2 and not empty["items"]
        assert empty["held"] == empty["cpu"] == empty["memory_mib"] == empty["gpu_slots"] == 0
        assert legacy.commands.count("submit") == 1


@pytest.mark.parametrize(
    "version", ["research-3.1", "research-3.2", "research-3.3", "research-3.4"]
)
def test_missing_lookup_index_and_no_submit_call_before_or_just_after_fence(tmp_path, version):
    local = Local(tmp_path, version=version)
    home = local.home
    rpc = deployment.rpc

    def stop_at_submit(*args, **kwargs):
        if args[5] == "submit":
            raise Interrupted
        return rpc(*args, **kwargs)

    class Interrupted(Exception):
        pass

    with patch.object(transport, "_run", side_effect=local.receive):
        local.setup()
        local.input = dict(local.input, cpu=1, memory_mib=64)
        preparing = reserve(local)
        cpu = 2 if version == deployment.LEGACY else 3
        local.input = dict(local.input, cpu=cpu, memory_mib=96, argv=["second"])
        plan, token, grant = local.prepare()
        with (
            patch.object(deployment, "rpc", side_effect=stop_at_submit),
            pytest.raises(Interrupted),
        ):
            control.apply(home, plan["id"], token, grant)
    assert "submit" not in local.commands
    with records.transaction(home) as db:
        db.execute("DROP INDEX research_audit_subject")
    before = snapshot(home)
    page = inspect(home)
    assert page["total"] == page["held"] == 2
    assert page["cpu"] == 1 + cpu and page["memory_mib"] == 160
    assert page["gpu_slots"] == 0
    sent, queued = page["items"]
    assert sent["run"] == plan["run"] and queued["run"] == preparing["run"]
    assert sent["phase"] == "IN_FLIGHT" and sent["next_step"] == "RECONCILE_ORIGINAL"
    assert queued["phase"] == "PREPARING" and queued["next_step"] == "CHECK_SENDER"
    assert not sent["issues"] and not queued["issues"]
    assert snapshot(home) == before


@pytest.mark.parametrize("remaining", ["run_audit", "submit_pair", "call_only", "audit_only"])
def test_lost_reservation_cannot_hide_a_witnessed_submission(peer, remaining):
    home, run = peer.home, begin(peer)
    with records.transaction(home) as db:
        _, entry = records.load(db, run)
        db.execute("DROP INDEX research_audit_subject")
        db.execute("DELETE FROM research_runs WHERE id=?", (run,))
        db.execute("DELETE FROM audit WHERE subject=? AND operation!='research-submit'", (run,))
        assert db.execute("SELECT outcome FROM audit WHERE subject=?", (run,)).fetchall() == [
            ("OBSERVED",)
        ]
        calls = [decode(raw) for (raw,) in db.execute("SELECT intent FROM research_calls")]
        (intent,) = [call for call in calls if call["operation"] == "submit"]
        assert intent["attempt"] == entry["submission"]["attempt"]
        assert intent["scope"] == entry["submission"]["plan"]
        if remaining != "run_audit":
            db.execute("DELETE FROM audit WHERE subject=?", (run,))
        if remaining in ("run_audit", "call_only"):
            db.execute("DELETE FROM audit WHERE subject=?", (intent["id"],))
        if remaining in ("run_audit", "audit_only"):
            db.execute("DELETE FROM research_calls WHERE id=?", (intent["id"],))
    before = snapshot(home)
    with pytest.raises(Problem, match=BROKEN):
        inspect(home)
    assert snapshot(home) == before


def check_contradiction(home, bad, good):
    for args in ({}, dict(run=bad)):
        with pytest.raises(Problem, match=BROKEN):
            inspect(home, **args)
    with offline.view(home) as db, pytest.raises(Problem, match=BROKEN):
        records.reservations(db)
    assert one(home, good)["phase"] == "PREPARING"


def untouched(home, run):
    with offline.view(home) as db:
        row = db.execute("SELECT digest FROM research_runs WHERE id=?", (run,)).fetchone()
        return row, db.execute("SELECT count(*) FROM audit").fetchone()


def test_submit_intent_conflicts_with_a_rollback_to_the_real_preparing_row(peer):
    saved = []
    save = records.save

    def capture(db, entry, action):
        save(db, entry, action)
        if action == "reserve":
            saved.append(db.execute("SELECT digest,body FROM research_runs").fetchone())

    with patch.object(records, "save", side_effect=capture):
        run = begin(peer)
    peer.input = dict(peer.input, argv=["another"])
    good = reserve(peer)["run"]
    with records.transaction(peer.home) as db:
        db.execute("UPDATE research_runs SET digest=?,body=? WHERE id=?", (*saved[0], run))
        # Roll back only the Run and its phase audit. Leave the real call witness intact.
        db.execute(
            "DELETE FROM audit WHERE subject=? AND rowid>("
            "SELECT rowid+1 FROM audit WHERE subject=? AND operation='research-reserve')",
            (run, run),
        )
    before = untouched(peer.home, run)
    with pytest.raises(Problem, match=BROKEN + "|RECONCILE_FIRST"):
        control.abandon_unsent(peer.home, run)
    assert untouched(peer.home, run) == before
    check_contradiction(peer.home, run, good)
    assert peer.commands.count("submit") == 1


def test_second_audited_call_for_the_same_attempt_is_not_a_second_reservation(peer):
    home, run = peer.home, begin(peer)
    peer.input = dict(peer.input, argv=["another"])
    good = reserve(peer)["run"]
    with records.transaction(home) as db:
        calls = [decode(raw) for (raw,) in db.execute("SELECT intent FROM research_calls")]
        (original,) = [call for call in calls if call["operation"] == "submit"]
        other = digest(["synthetic duplicate", original["id"]])[:32]
        duplicate = dict(original, id=other)
        db.execute(
            "INSERT INTO research_calls SELECT ?,host,grant_id,?,outcome,received,finished "
            "FROM research_calls WHERE id=?",
            (other, encode(duplicate), original["id"]),
        )
        copied = db.execute(
            "INSERT INTO audit SELECT at,actor,?,operation,"
            "CASE WHEN operation='research-submit' THEN ? ELSE outcome END "
            "FROM audit WHERE subject=? ORDER BY rowid",
            (other, digest(duplicate), original["id"]),
        )
        assert copied.rowcount == 2
    check_contradiction(home, run, good)


def test_call_audit_must_follow_the_original_send_fence(peer):
    home, run = peer.home, begin(peer)
    peer.input = dict(peer.input, argv=["another"])
    good = reserve(peer)["run"]
    with records.transaction(home) as db:
        moved = db.execute(
            "UPDATE audit SET rowid=0 WHERE operation='research-submit' AND subject!=?", (run,)
        )
        assert moved.rowcount == 1
    check_contradiction(home, run, good)


def test_a_short_state_seal_does_not_hide_a_different_intact_attempt(peer):
    home, run = peer.home, begin(peer)
    peer.input = dict(peer.input, argv=["another"])
    good = reserve(peer)["run"]
    with records.transaction(home) as db:
        changed = db.execute(
            "UPDATE audit SET outcome='bad' WHERE operation='research-state' AND rowid=("
            "SELECT rowid+1 FROM audit WHERE operation='research-reserve' AND subject=?)",
            (run,),
        )
        assert changed.rowcount == 1
    for args in ({}, dict(run=run)):
        with pytest.raises(Problem, match="STATE_HISTORY"):
            inspect(home, **args)
    assert one(home, good)["phase"] == "PREPARING"


def test_a_sealed_send_cannot_have_lost_its_reservation_seal(peer):
    home, run = peer.home, begin(peer)
    with records.transaction(home) as db:
        lost = db.execute(
            "DELETE FROM audit WHERE operation='research-state' AND rowid=("
            "SELECT rowid+1 FROM audit WHERE operation='research-reserve' AND subject=?)",
            (run,),
        )
        assert lost.rowcount == 1
    for args in ({}, dict(run=run)):
        with pytest.raises(Problem, match=BROKEN):
            inspect(home, **args)


@pytest.mark.parametrize("field,value", [("bytes", 6.0), ("truncated", 0), ("code", False)])
def test_equal_numeric_values_in_cached_exit_are_not_the_replayed_types(peer, field, value):
    home, run = peer.home, begin(peer)
    finish(peer, run)
    with records.transaction(home) as db:
        _, entry = records.load(db, run)
        status = entry["status"]
        target = status if field == "code" else status["files"][0]
        assert target[field] == value and type(target[field]) is not type(value)
        target[field] = value
        replace_entry(db, run, entry)
    for args in ({}, dict(run=run)):
        with pytest.raises(Problem, match=BROKEN):
            inspect(home, **args)
