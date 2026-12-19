"""Damage only disposable databases. A missing row must never create permission to send."""

from unittest.mock import patch

import pytest
from test_research_control import peer as peer
from test_research_reading import begin, finish
from test_research_verification import offline_state

from labmoor import transport
from labmoor.private import Problem
from labmoor.research import actions, control, drafts, records, verification, views


def test_lost_run_is_neither_a_free_slot_nor_an_open_draft(peer):
    plan, confirm, grant = peer.prepare()
    home = peer.home
    control.apply(home, plan["id"], confirm, grant)
    before = list(peer.commands)
    with records.transaction(home) as db:
        db.execute("DELETE FROM research_runs WHERE id=?", (plan["run"],))
    local = offline_state(home)
    with patch.object(transport, "_run", side_effect=AssertionError):
        report = verification.verify(home)
        assert report["plans"] is None and not report["ok"]
        assert report["issues"] == ["RESERVATION_HISTORY"]
        with pytest.raises(Problem, match="RESERVATION_HISTORY"):
            verification.verify(home, plan["run"])
        assert offline_state(home) == local
        for check in (
            lambda: drafts.listing(home),
            lambda: control.existing(home, plan["run"]),
            lambda: views.index(home),
            lambda: actions.preview(home, "launch", dict(plan=plan["id"], confirm=confirm)),
            lambda: control.apply(home, plan["id"], confirm, grant),
            lambda: control.prepare(home, dict(peer.input, group="another")),
        ):
            with pytest.raises(Problem, match="RESERVATION_HISTORY"):
                check()
    assert peer.commands == before and peer.commands.count("submit") == 1


@pytest.mark.parametrize("action", ["withdraw", "replan"])
@pytest.mark.parametrize("damage", ["missing", "audit", "digest", "successor"])
def test_lost_closure_never_restores_an_approval(peer, action, damage):
    plan, confirm, grant = peer.prepare()
    home = peer.home
    drafts.change(home, action, plan["id"], confirm)
    report = verification.verify(home)
    expected = int(action == "replan")
    assert report["ok"] and report["plans"] == dict(
        total=1 + expected, closed=1, linked=0, open=expected
    )
    with records.transaction(home) as db:
        if damage == "missing":
            db.execute("DELETE FROM research_plan_closures")
        elif damage == "audit":
            db.execute(
                "DELETE FROM audit WHERE operation IN ('research-withdraw','research-replan')"
            )
        elif damage == "digest":
            db.execute("UPDATE research_plan_closures SET digest=?", ("0" * 64,))
        else:
            db.execute("UPDATE research_plan_closures SET successor=?", (plan["id"],))
    original = list(peer.commands)
    assert verification.verify(home)["issues"] == ["CLOSURE_HISTORY"]
    for run in (
        lambda: drafts.listing(home),
        lambda: views.index(home),
        lambda: control.apply(home, plan["id"], confirm, grant),
    ):
        with pytest.raises(Problem, match="CLOSURE_HISTORY"):
            run()
    assert peer.commands == original


def test_old_state_cannot_hide_a_cancel_even_in_the_same_phase(peer):
    run = begin(peer)
    home = peer.home
    with records.transaction(home) as db:
        older = db.execute("SELECT digest,body FROM research_runs").fetchone()
    control.recover(home, run, "cancel", peer.recovery(run))
    with records.transaction(home) as db:
        db.execute("UPDATE research_runs SET digest=?,body=?", older)
    assert "STATE_HISTORY" in verification.verify(home, run)["runs"][0]["issues"]
    with pytest.raises(Problem, match="STATE_HISTORY"):
        actions.preview(home, "cancel", dict(run=run))
    assert peer.commands.count("cancel") == 1


def test_same_phase_copy_rollback_is_detected_by_new_digest(peer):
    run = begin(peer)
    home = peer.home
    with records.transaction(home) as db:
        older = db.execute("SELECT digest,body FROM research_runs").fetchone()
    control.recover(home, run, "read", peer.recovery(run), names=["stdout"])
    with records.transaction(home) as db:
        db.execute("UPDATE research_runs SET digest=?,body=?", older)
    with pytest.raises(Problem, match="STATE_HISTORY"):
        control.existing(home, run)
    assert not verification.verify(home)["ok"]


def test_before_new_digests_phase_history_still_protects_send_fence(peer):
    home = peer.home
    plan, confirm, grant = peer.prepare()
    unsent = []
    save = records.save

    def capture(db, entry, action):
        save(db, entry, action)
        if action == "reserve":
            unsent.append(db.execute("SELECT digest,body FROM research_runs").fetchone())

    with patch.object(records, "save", side_effect=capture):
        control.apply(home, plan["id"], confirm, grant)
    with records.transaction(home) as db:
        db.execute("DELETE FROM audit WHERE operation='research-state'")
    report = verification.verify(home)
    assert report["ok"] and report["plans"] == dict(total=1, linked=1, closed=0, open=0)
    with records.transaction(home) as db:
        db.execute("UPDATE research_runs SET digest=?,body=?", unsent[0])
    with pytest.raises(Problem, match="STATE_HISTORY"):
        control.abandon_unsent(home, plan["run"])
    assert not verification.verify(home)["ok"]
    assert peer.commands.count("submit") == 1


def test_missing_draft_audit_and_damage_elsewhere_do_not_erase_original_recovery(peer):
    home = peer.home
    run = begin(peer)
    finish(peer, run)
    draft = control.prepare(home, peer.input)
    with records.transaction(home) as db:
        db.execute(
            "DELETE FROM audit WHERE subject=? AND operation='research-plan'", (draft["id"],)
        )
    assert verification.verify(home)["issues"] == ["PLAN_HISTORY"]
    assert verification.verify(home, run)["ok"]
    with pytest.raises(Problem, match="PLAN_HISTORY"):
        drafts.listing(home)
    assert (
        control.recover(home, run, "read", peer.recovery(run), names=["stdout"])["execution"]
        == "SUCCEEDED"
    )
    with pytest.raises(Problem, match="PLAN_HISTORY"):
        actions.preview(home, "launch", dict(plan=draft["id"], confirm=records.plan_digest(draft)))
    assert peer.commands.count("submit") == 1


def test_legacy_controller_with_no_draft_closures(peer):
    plan = control.prepare(peer.home, peer.input)
    with records.transaction(peer.home) as db:
        db.execute("DROP TABLE research_plan_closures")
    before = offline_state(peer.home)
    assert verification.verify(peer.home)["plans"]["open"] == 1
    assert before == offline_state(peer.home)
    assert drafts.listing(peer.home)["plans"][0]["id"] == plan["id"]
