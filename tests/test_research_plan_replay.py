"""One verified history per planning transaction. All peers and transports are synthetic."""

from unittest.mock import patch

import pytest
from test_research_control import peer as peer
from test_research_local_drafts import freeze
from test_research_reading import begin, finish
from test_research_runtime import configure

from labmoor import transport
from labmoor.execution import codec
from labmoor.private import Problem
from labmoor.research import control, limits, planning, records
from labmoor.scheduling import planner, store


def completed(peer):
    run = begin(peer)
    finish(peer, run)
    peer.events = []
    peer.live = True
    return run


def reserve(peer):
    plan, confirm, grant = peer.prepare()
    control.reservation(peer.home, plan["id"], confirm, grant)
    return plan


def test_one_pass_matches_separate_charges_and_ordered_reservations(peer):
    home = peer.home
    done = completed(peer)
    unsent = reserve(peer)
    control.abandon_unsent(home, unsent["run"])
    configure(peer)
    running = begin(peer)
    peer.input = dict(peer.input, argv=["second"])
    preparing = reserve(peer)
    settings = dict(peer.input, argv=["next"])
    inputs = dict(preparing["contract"]["inputs"], argv=settings["argv"])
    queue = [
        dict(host=peer.host.id, run_id=name, devices=[], cpu=1, memory_mib=64)
        for name in ("legacy-a", "legacy-b")
    ]
    with (
        records.browse(home) as db,
        patch.object(transport, "_run", side_effect=AssertionError),
        patch.object(store, "queue_holds", return_value=queue) as queued,
    ):
        for exclude in (None, preparing["run"]):
            now = codec.now()
            expected = limits.allocations(db, inputs, now, exclude, home=home)
            reservations = store.reservations(db, "p01-cache", exclude)
            assert reservations[-2:] == queue and reservations[-3]["vram"]["requested_mib"] == 8192
            queued.reset_mock()
            with (
                patch.object(records, "load", wraps=records.load) as load,
                patch.object(limits, "apply", wraps=limits.apply) as apply,
                patch.object(planner, "candidate", wraps=planner.candidate) as candidate,
            ):
                planning.evaluate(home, db, settings, inputs, now, exclude)
            order = [preparing["run"], running, unsent["run"], done]
            assert [c.args[1] for c in load.call_args_list] == [r for r in order if r != exclude]
            assert apply.call_args.args[3] == expected
            assert candidate.call_args.args[4] == reservations
            queued.assert_called_once_with(db, "p01-cache", exclude)


def test_launch_replays_history_once_in_each_independent_check(peer):
    prior = completed(peer)
    peer.input = dict(peer.input, argv=["next"])
    with patch.object(records, "load", wraps=records.load) as load:
        plan, confirm, grant = peer.prepare()
        assert [c.args[1] for c in load.call_args_list] == [prior]
        load.reset_mock()
        with patch.object(planning, "verify", wraps=planning.verify) as verify:
            result = control.apply(peer.home, plan["id"], confirm, grant)
    assert result["execution"] == "RUNNING"
    checks = [c.args[1] for c in verify.call_args_list]
    assert len(checks) == len(set(checks)) == 3
    assert [c.kwargs.get("exclude") for c in verify.call_args_list] == [None, None, plan["run"]]
    assert [c.args[0] for c in load.call_args_list if c.args[1] == prior] == checks


def test_unknown_invocation_and_corrupt_history_block_before_ranking(peer):
    prior = completed(peer)
    peer.input = dict(peer.input, argv=["pending"])
    pending = reserve(peer)
    with (
        patch.object(transport, "_run", side_effect=AssertionError),
        patch.object(planner, "candidate", side_effect=AssertionError),
    ):
        with pytest.raises(Problem, match="RECONCILE_FIRST"):
            control.prepare(peer.home, peer.input)
        with records.transaction(peer.home) as db:
            db.execute(
                "DELETE FROM audit WHERE subject=? AND operation='research-send-fence'", (prior,)
            )
            holds = []
            with pytest.raises(Problem, match="STATE_HISTORY"):
                limits.allocations(db, home=peer.home, holds=holds)
            assert not holds
        with pytest.raises(Problem, match="STATE_HISTORY"):
            control.prepare(peer.home, dict(peer.input, argv=["independent"]))
    assert control.existing(peer.home, pending["run"])[1]["phase"] == "PREPARING"


def test_local_draft_does_not_consult_either_ledger_for_placement(peer):
    with (
        patch.object(transport, "_run", side_effect=AssertionError),
        patch.object(limits, "allocations", side_effect=AssertionError),
        patch.object(store, "queue_holds", side_effect=AssertionError),
        patch.object(records, "load", side_effect=AssertionError),
    ):
        assert freeze(peer)["choices"][0]["blocked"] == ["LOCAL_DRAFT"]
