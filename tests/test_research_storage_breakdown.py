"""Offline storage diagnostics. The transport in every test is synthetic."""

import json
from itertools import product
from unittest.mock import patch

import pytest
from test_research_budget import alias
from test_research_cli import call
from test_research_control import Local
from test_research_control import peer as peer
from test_research_reading import begin, finish
from test_research_refusals import historic
from test_research_storage_budget import GIB, MIB, change, measure, room

from labmoor import transport
from labmoor.private import Problem
from labmoor.research import (
    access,
    control,
    limits,
    records,
    refusals,
    storage_budget,
    usage,
    workspace,
)

MINIMUM = 65 * MIB + 4


def charge(size, **kw):
    return limits.Allocation("private-host", "private-boot", "private-group", size, **kw)


def part(size=0, attempts=0, deployments=0):
    return dict(bytes=size, attempts=attempts, deployments=deployments)


def test_mixed_charges_cover_each_item_once_with_or_without_credit():
    for credit, first, second in product([True, False], [0, 9, 32, 77], [0, 12, 800]):
        rows = [
            charge(5),
            charge(15, declared=15, held=True),
            charge(7, declared=17, reconciled=True),
            charge(12, declared=21, receipt="later", floor=6),
            charge(3, measurement=usage.Measurement(frozenset({"a", "b"}), first, credit)),
            charge(17, declared=25, receipt="a", floor=3),
            charge(12, declared=40, receipt="b", floor=3),
            charge(4, measurement=usage.Measurement(frozenset({"c"}), second, not credit)),
            charge(8, declared=20, receipt="c", floor=5),
        ]
        expected = {
            "installations": part(5, 0, 1),
            "pending": part(15, 1),
            "reconciled": part(7, 1),
            "estimated": part(12, 1),
            "measured" if credit else "fallback": part(max(9 if credit else 32, first), 2, 1),
            "fallback" if credit else "measured": part(max(12 if credit else 9, second), 1, 1),
        }
        for order in [rows, rows[::-1], rows[::2] + rows[1::2]]:
            result = limits.storage_totals(order)
            assert result["breakdown"] == expected
            assert result["declared"] == sum(x.declared or x.storage for x in rows)
            assert result["pending_bytes"] == 15
            assert result["measured_attempts"] == (2 if credit else 1)
            assert result["storage"] == sum(x["bytes"] for x in expected.values())
            assert "private-" not in json.dumps(result)


def test_missing_duplicate_or_overlapping_receipts_do_not_reduce_a_charge():
    item = charge(20, declared=25, receipt="receipt")
    install = charge(3, measurement=usage.Measurement(frozenset({"receipt"}), 6))
    for rows in [[install], [install, item, install], [item, item], [install, item, item]]:
        with pytest.raises(Problem, match="MEASUREMENT_CONFLICT"):
            limits.storage_totals(rows)


@pytest.mark.parametrize("balance", [-GIB, -1, 0, 1, MINIMUM - 1, MINIMUM, MINIMUM + 1, GIB])
def test_shortfall_includes_existing_overage_and_four_required_bytes(balance):
    budget = limits.headroom(GIB - balance, GIB)
    assert budget == dict(
        minimum_job_bytes=MINIMUM,
        remaining=max(balance, 0),
        over_limit_bytes=max(-balance, 0),
        base_shortfall_bytes=max(MINIMUM - balance, 0),
    )


def test_no_deployment_ledger_means_unknown_occupancy(tmp_path):
    local = Local(tmp_path)
    workspace.associate(local.home, local.host.id, local.profile)
    access.keep(local.home, local.host, "survey", local.binding, {}, "OFFLINE")
    review = change(local, 2)
    assert review["limit_source"] == "default" and review["next_limit_source"] == "configured"
    assert {"breakdown", "charged_bytes", "next_remaining_bytes", "over_limit_bytes"}.isdisjoint(
        review
    )


def test_refusal_moves_from_pending_to_source_and_metadata_only(peer, capsys):
    run = historic(peer)
    plan, _ = control.existing(peer.home, run)
    original = room(peer)
    assert original["breakdown"]["pending"] == part(records.cost(plan), 1)
    with patch.object(transport, "_run", side_effect=AssertionError):
        review = refusals.reconcile(peer.home, run, None)
        refusals.reconcile(peer.home, run, review["confirm"])
        result = call(capsys, peer.home, "storage-budget", "--host", peer.host.id)["budget"]
        node = room(peer)
    assert result["breakdown"] == node["breakdown"]
    assert result["declared_bytes"] == original["declared"]
    assert result["charged_bytes"] < original["storage"]
    assert result["pending_bytes"] == 0
    source = plan["contract"]["inputs"]["manifest"]["bytes"]
    assert result["breakdown"]["reconciled"] == part(source + MIB, 1)
    assert result["breakdown"]["estimated"] == part()


def test_cli_and_node_agree_on_effective_after_limit_and_old_overage(peer, capsys):
    run = begin(peer)
    finish(peer, run)
    assert room(peer)["breakdown"]["estimated"]["attempts"] == 1
    measure(peer, 2 * GIB)
    alt = alias(peer)
    with patch.object(transport, "_run", side_effect=alt.receive):
        alt.setup()
    change(alt, 1)
    args = ["storage-budget", "--host", peer.host.id]
    with patch.object(transport, "_run", side_effect=AssertionError):
        preview = call(capsys, peer.home, *args, "--limit-gib", 200)["budget"]
        assert preview["limit_source"] == preview["next_limit_source"] == "related"
        assert preview["next_limit_bytes"] == GIB
        assert preview["next_remaining_bytes"] == 0
        assert preview["next_over_limit_bytes"] == preview["charged_bytes"] - GIB
        assert preview["next_base_shortfall_bytes"] == preview["next_over_limit_bytes"] + MINIMUM
        change(peer, 200)
        node = room(peer)
        current = call(capsys, peer.home, *args)["budget"]
        for k in ["minimum_job_bytes", "over_limit_bytes", "base_shortfall_bytes", "breakdown"]:
            assert current[k] == node[k] == preview[k]
        assert current["breakdown"]["measured"] == part(
            current["charged_bytes"] - current["breakdown"]["installations"]["bytes"], 1, 1
        )
        for secret in (
            alt.host.address,
            alt.host.id,
            alt.binding,
            peer.node["boot"],
            str(peer.home),
        ):
            assert secret not in json.dumps(preview)
        change(alt, None)
        assert room(peer)["limit_source"] == "configured"
        reset = call(capsys, peer.home, *args, "--reset")["budget"]
        assert reset["next_limit_source"] == "default"
        assert reset["next_remaining_bytes"] == 100 * GIB - current["charged_bytes"]


def test_unchanged_total_does_not_reuse_confirmation_after_failed_recheck(peer):
    run = begin(peer)
    finish(peer, run)
    measure(peer, 2 * GIB)
    args = peer.home, peer.host.id, 1, False
    first = storage_budget.configure(*args, None)
    assert first["next_over_limit_bytes"] > GIB
    with pytest.raises(Problem, match="MEASURE_UNEXPECTED_OBJECT"):
        measure(peer, refused=True)
    changed = storage_budget.configure(*args, None)
    assert changed["charged_bytes"] == first["charged_bytes"]
    assert changed["breakdown"]["fallback"] == first["breakdown"]["measured"]
    assert changed["measured_attempts"] == 0
    with pytest.raises(Problem, match="REVIEW_REQUIRED"):
        storage_budget.configure(*args, first["confirm"])
