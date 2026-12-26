"""Offline coverage of a single deployment, independent of the shared node budget."""

import json
from unittest.mock import patch
from uuid import UUID

import pytest
from test_research_budget import alias
from test_research_control import peer as peer
from test_research_reading import begin, finish
from test_research_readmission import old as old
from test_research_readmission import survey
from test_research_refusals import historic
from test_research_storage_budget import measure

from labmoor import transport
from labmoor.private import Problem, digest
from labmoor.research import (
    access,
    control,
    limits,
    records,
    refusals,
    storage_budget,
    usage,
    views,
)
from labmoor.research.exposure import ref


def node(local):
    key = ref("node", local.host.id)
    return next(n for n in views.index(local.home)["nodes"] if n["key"] == key)


def check_scope(local, attempts, pending=0, blocked=None):
    expected = dict(attempts=attempts, pending=pending, limit=128, blocked=blocked)
    with patch.object(transport, "_run", side_effect=AssertionError):
        review = storage_budget.configure(local.home, local.host.id, None, False, None)
        assert review["measurement"] == node(local)["measurement"] == expected
        if blocked:
            with pytest.raises(Problem, match=blocked):
                usage.selection(local.home, local.host.id)
        else:
            assert len(usage.selection(local.home, local.host.id)["attempts"]) == attempts


def test_scope_ignores_shared_boot_and_other_installations(peer):
    other = alias(peer)
    with patch.object(transport, "_run", side_effect=other.receive):
        other.setup()
        run = begin(other)
    assert node(peer)["budget"]["held"] == 1
    check_scope(peer, 0)
    check_scope(other, 0, 1, "DEPLOYMENT_BUSY")
    with patch.object(transport, "_run", side_effect=other.receive):
        finish(other, run)
    measure(other)
    assert node(peer)["budget"]["measured_attempts"] == 1
    assert node(peer)["retention"] is None
    check_scope(peer, 0)
    check_scope(other, 1)
    assert node(other)["retention"]["state"] == "measured"


def test_drift_blocks_measurement_before_connecting(old):
    check_scope(old, 0)
    survey(old)
    check_scope(old, 0, blocked="DEPLOYMENT_DRIFT")


def test_confirmed_preacceptance_refusal_has_no_directory_receipt(peer):
    run = historic(peer)
    check_scope(peer, 0, 1, "DEPLOYMENT_BUSY")
    preview = refusals.reconcile(peer.home, run, None)
    refusals.reconcile(peer.home, run, preview["confirm"])
    check_scope(peer, 0)


@pytest.mark.parametrize("mode", ["incompatible", "lose-submit", "cancel"])
def test_unsent_is_excluded_but_unknown_and_cancellation_still_block(peer, mode):
    plan, confirm, grant = peer.prepare()
    if mode == "cancel":
        control.apply(peer.home, plan["id"], confirm, grant)
        control.recover(peer.home, plan["run"], "cancel", peer.recovery(plan["run"]))
    else:
        peer.mode = mode
        with pytest.raises(Problem):
            control.apply(peer.home, plan["id"], confirm, grant)
    if mode == "incompatible":
        check_scope(peer, 0)
    else:
        check_scope(peer, 0, 1, "DEPLOYMENT_BUSY")


@pytest.mark.parametrize("n", [127, 128, 129])
def test_boundary_matches_selection_without_partial_accounting(peer, n):
    run = begin(peer)
    finish(peer, run)
    plan, entry = control.existing(peer.home, run)
    plans = [dict(plan, attempt=str(UUID(int=k))) for k in range(1, n + 1)]
    with (
        patch.object(records, "keys", return_value=range(n)),
        patch.object(records, "load", side_effect=lambda db, k: (plans[k], entry)) as loads,
        patch.object(transport, "_run", side_effect=AssertionError),
    ):
        review = storage_budget.configure(peer.home, peer.host.id, None, False, None)
        assert loads.call_count == n
        assert review["measurement"] == dict(
            attempts=n, pending=0, limit=128, blocked="MEASURE_LIMIT" if n > 128 else None
        )
        if n > 128:
            with pytest.raises(Problem, match="MEASURE_LIMIT"):
                usage.selection(peer.home, peer.host.id)
        else:
            assert len(usage.selection(peer.home, peer.host.id)["attempts"]) == n


def test_display_distinguishes_failure_and_old_partial_totals_without_raw_fields(peer):
    finish(peer, begin(peer))
    measure(peer)
    row = node(peer)["retention"]
    assert row["state"] == "measured"
    assert row["totals"]["groups"]["runner"]["files"] == 1
    with pytest.raises(Problem, match="MEASURE_UNEXPECTED_OBJECT"):
        measure(peer, refused=True)
    failed = node(peer)["retention"]
    assert failed["state"] == "failed" and failed["totals"] is None
    assert failed["error"] == "MEASURE_UNEXPECTED_OBJECT"
    key = digest(peer.plan["target"])
    for raw, expected in [
        (dict(attempts=1), dict(attempts=1)),
        (dict(attempts=1, groups={"private-data": 42}), dict(attempts=1)),
        (dict(attempts=False), None),
        (dict(attempts=129), None),
        ("private-data", None),
        (dict(row["totals"], extra="private-data"), row["totals"]),
    ]:
        saved = dict(deployment=key, scope=digest("old"), totals=raw)
        access.keep(peer.home, peer.host, "retained", peer.binding, saved)
        shown = node(peer)["retention"]
        assert shown["state"] == "legacy" and shown["totals"] == expected
        assert "private-data" not in json.dumps(shown)
    assert node(peer)["budget"]["breakdown"]["fallback"]["attempts"] == 1


def test_damaged_accounting_does_not_claim_success(peer):
    finish(peer, begin(peer))
    measure(peer)
    with records.transaction(peer.home) as db:
        db.execute("DELETE FROM audit WHERE operation=?", (usage.ACCOUNTING,))
    view = node(peer)
    assert view["measurement"] is view["retention"] is view["budget"] is None
    with pytest.raises(Problem, match="MEASUREMENT_CONFLICT"):
        storage_budget.configure(peer.home, peer.host.id, None, False, None)


def test_offline_scope_does_not_replay_history_again(peer):
    finish(peer, begin(peer))
    with patch.object(records, "load", wraps=records.load) as loads:
        assert node(peer)["measurement"]["attempts"] == 1
        assert loads.call_count == 1
    with patch.object(limits, "allocations", wraps=limits.allocations) as allocations:
        review = storage_budget.configure(peer.home, peer.host.id, 150, False, None)
        assert review["measurement"]["attempts"] == 1
        assert allocations.call_count == 1
