"""Queue totals and freshness cover all open plans, even outside the visible window."""

from dataclasses import replace
from datetime import timedelta
from unittest.mock import patch

import pytest
from test_research_budget import alias
from test_research_cli import call
from test_research_control import peer as peer
from test_research_local_drafts import freeze
from test_research_storage_budget import GIB, change, measure

from labmoor import inventory, state, transport
from labmoor.execution import codec
from labmoor.private import Problem, write
from labmoor.research import (
    access,
    actions,
    control,
    drafts,
    limits,
    planning,
    records,
    storage_budget,
    views,
    workspace,
)
from labmoor.workbench.service import Service


def alternative(peer, old):
    # Give the hidden plan an earlier deadline without replacing the selected host evidence.
    other = replace(peer.host, id="other", alias="other", name="Other", address="other.invalid")
    inventory.save(peer.home, other, other.profile)
    workspace.associate(peer.home, other.id, peer.profile)
    binding = access.endpoint(peer.home, other)
    info = dict(cpu=128, memory_mib=65536, gpus=None)
    access.keep(peer.home, other, "system", binding, info, at=old.isoformat())
    return other


def test_hidden_candidate_can_age_before_every_visible_review(peer):
    home = peer.home
    commands = list(peer.commands)
    start = state.now()
    other = alternative(peer, start - timedelta(seconds=105))
    older = control.prepare(home, dict(peer.input, group="older", hosts=[peer.host.id, other.id]))
    recent = [control.prepare(home, dict(peer.input, group=f"preview-{i}")) for i in range(26)]
    with (
        patch.object(views, "preview", wraps=views.preview) as render,
        patch.object(planning, "readiness", wraps=planning.readiness) as check,
    ):
        data = views.index(home)
        assert check.call_count == 2
    assert render.call_count == 25 and len(data["plans"]) == 25
    assert data["plans"][-1]["id"] == recent[1]["id"]
    assert data["counts"]["ready"] == 27 and data["queue"]["active"] == 27
    deadline = start + timedelta(seconds=15)
    assert data["next_change"] == deadline.isoformat()
    with (
        patch.object(codec, "now", return_value=deadline.isoformat()),
        patch.object(state, "now", return_value=deadline),
    ):
        aged = views.index(home)
        assert aged["queue"] == dict(
            active=27, ready=26, waiting=1, recheck=1, blocked=0, local=0, expired=0
        )
        assert aged["counts"]["waiting"] == 1
        assert all(p["can_launch"] for p in aged["plans"])
        assert aged["next_change"] > data["next_change"]
        drafts.change(home, "withdraw", older["id"], records.plan_digest(older))
        assert views.index(home)["queue"] == dict(
            active=26, ready=26, waiting=0, recheck=0, blocked=0, local=0, expired=0
        )
    assert peer.commands == commands


@pytest.mark.parametrize("changed", ["system", "survey", "quarantine", "deployment", "other"])
def test_new_observation_or_quarantine_pauses_queue_and_outstanding_launch(peer, changed):
    home = peer.home
    other = alternative(peer, state.now())
    plan = control.prepare(home, dict(peer.input, hosts=[peer.host.id, other.id]))
    assert plan["ready"] and plan["placement"]["host"] == peer.host.id
    args = dict(plan=plan["id"], confirm=records.plan_digest(plan))
    old = actions.preview(home, "launch", args)
    commands = list(peer.commands)
    expected = "OBSERVATION_REPLACED"
    if changed == "quarantine":
        write(state.record_path(home, peer.host, "unverified"), {})
        expected = "IDENTITY_UNVERIFIED"
    elif changed == "deployment":
        workspace.associate(home, peer.host.id, peer.profile)
    else:
        target = other if changed == "other" else peer.host
        kind = "system" if changed == "other" else changed
        with records.transaction(home) as db:
            original = access.latest(db, target.id, kind)
        access.keep(home, target, kind, original["binding"], original["body"], at=original["at"])
    current = views.index(home)
    assert current["counts"]["ready"] == 0
    assert current["queue"] == dict(
        active=1, ready=0, waiting=1, recheck=1, blocked=0, local=0, expired=0
    )
    for item in (current["plans"][0], drafts.listing(home)["plans"][0]):
        assert item["ready"] and not item["can_launch"] and item["review_error"] == expected
        assert item["confirm"] == args["confirm"] and item["id"] == args["plan"]
    with pytest.raises(Problem, match=expected):
        actions.preview(home, "launch", args)
    with pytest.raises(Problem, match=expected):
        actions.perform(home, old, actions.approved(old, "workbench"))
    with records.transaction(home) as db:
        assert not records.keys(db)
        assert records.plan(db, plan["id"]) == plan
    new = drafts.change(home, "replan", plan["id"], args["confirm"])["plan"]
    assert new["id"] != plan["id"] and new["review_error"] is None
    assert new["can_launch"] == (changed not in ("deployment", "quarantine"))
    assert peer.commands == commands


def test_unmodified_ineligible_candidate_does_not_block_ready_host(peer):
    other = alternative(peer, state.now())
    write(state.record_path(peer.home, other, "unverified"), {})
    plan = control.prepare(peer.home, dict(peer.input, hosts=[peer.host.id, other.id]))
    assert plan["ready"] and plan["placement"]["host"] == peer.host.id
    assert views.index(peer.home)["plans"][0]["can_launch"]
    args = dict(plan=plan["id"], confirm=records.plan_digest(plan))
    assert actions.preview(peer.home, "launch", args)["request"]["host"] == peer.host.id


@pytest.mark.parametrize("scratch,blocked", [(2**20, False), (GIB, True)])
def test_new_measurement_invalidates_the_reviewed_storage_balance(peer, scratch, blocked):
    home = peer.home
    change(peer, 1)
    plan, confirm, _ = peer.prepare()
    args = dict(plan=plan["id"], confirm=confirm)
    old = actions.preview(home, "launch", args)
    measure(peer, scratch)
    with patch.object(transport, "_run", side_effect=AssertionError):
        index = views.index(home)
        assert index["queue"]["ready"] == 0 and index["queue"]["recheck"] == 1
        for saved in (index["plans"][0], drafts.listing(home)["plans"][0]):
            assert saved["ready"] and not saved["can_launch"]
            assert saved["review_error"] == "REVIEW_REQUIRED" and saved["confirm"] == confirm
        with pytest.raises(Problem, match="REVIEW_REQUIRED"):
            actions.preview(home, "launch", args)
        with pytest.raises(Problem, match="REVIEW_REQUIRED"):
            actions.perform(home, old, actions.approved(old, "workbench"))
        with records.browse(home) as db:
            assert not records.keys(db) and records.plan(db, plan["id"]) == plan
        fresh = control.prepare(home, peer.input)
        candidate = fresh["choice"]["candidates"][0]
        assert candidate["budget"]["remaining"] == index["nodes"][0]["budget"]["remaining"]
        assert ("STORAGE_BUDGET" in candidate["blocked"]) is blocked
        assert fresh["ready"] is not blocked


def test_review_reuses_only_the_current_snapshot_and_rejects_unknown_costs(peer):
    home = peer.home
    one = control.prepare(home, peer.input)
    two = control.prepare(home, dict(peer.input, log_bytes=4096))
    with (
        records.browse(home) as db,
        patch.object(limits, "allocations", wraps=limits.allocations) as rows,
        patch.object(limits, "budget", wraps=limits.budget) as budget,
        patch.object(storage_budget, "history", wraps=storage_budget.history) as policies,
    ):
        review = planning.Review(home, db, codec.now())
        assert review.issue(one) is None and review.issue(two) is None
        assert rows.call_count == budget.call_count == policies.call_count == 1
        rows.assert_called_once_with(db, home=home)
        policies.assert_called_once_with(db, home=home)
        supplied = limits.installed(db, home=home)
        assert planning.Review(home, db, codec.now(), past=supplied).issue(one) is None
        assert planning.Review(home, db, codec.now(), past=None).issue(one) == "REVIEW_REQUIRED"
        assert rows.call_count == 1
        rows.side_effect = Problem("MEASUREMENT_CONFLICT")
        damaged = planning.Review(home, db, codec.now())
        assert damaged.issue(one) == damaged.issue(two) == "REVIEW_REQUIRED"
        assert rows.call_count == 2


@pytest.mark.parametrize("shared", [True, False])
def test_another_nodes_measurement_only_invalidates_shared_storage(peer, shared):
    other = alias(peer, same=shared)
    with patch.object(transport, "_run", side_effect=other.receive):
        other.setup()
    plan, confirm, _ = peer.prepare()
    measure(other, GIB)
    assert views.index(peer.home)["plans"][0]["can_launch"] is not shared
    args = dict(plan=plan["id"], confirm=confirm)
    if shared:
        with pytest.raises(Problem, match="REVIEW_REQUIRED"):
            actions.preview(peer.home, "launch", args)
    else:
        assert actions.preview(peer.home, "launch", args)["request"]["host"] == peer.host.id


def test_expired_plans_do_not_hide_valid_plans_or_count_as_waiting(peer):
    home = peer.home
    plan = control.prepare(home, peer.input)
    past = state.now() - timedelta(minutes=8)
    with (
        patch.object(codec, "now", return_value=past.isoformat()),
        patch.object(state, "now", return_value=past),
    ):
        for i in range(26):
            control.prepare(home, dict(peer.input, group=f"past-{i}"))
    result = views.index(home)
    assert result["queue"]["expired"] == 26 and result["queue"]["active"] == 1
    assert result["counts"]["waiting"] == 0 and result["counts"]["ready"] == 1
    assert [p["id"] for p in result["plans"]] == [plan["id"]]
    first = drafts.listing(home)
    assert len(first["plans"]) == 12 and all(p["expired"] for p in first["plans"])
    with records.transaction(home) as db:
        db.execute("UPDATE research_plans SET digest=? WHERE id=?", ("0" * 64, plan["id"]))
    with pytest.raises(Problem, match="PLAN_CORRUPT"):
        views.index(home)


def test_submitted_and_closed_do_not_appear_in_totals(peer):
    home = peer.home
    first = control.prepare(home, peer.input)
    drafts.change(home, "withdraw", first["id"], records.plan_digest(first))
    plan, confirm, grant = peer.prepare()
    control.apply(home, plan["id"], confirm, grant)
    assert not views.index(home)["queue"]["active"]
    with records.transaction(home) as db:
        assert not list(records.open_plans(db))
        assert not records.pending(db, 5)


def window(scope="active", page=0, priority=None, project=None):
    return dict(scope=scope, page=page, priority=priority, project=project)


def test_drafts_are_not_resource_blocks_and_never_expire_as_previews(peer, capsys):
    frozen = freeze(peer)
    plan = control.prepare(peer.home, peer.input)
    before = list(peer.commands)
    api = Service(peer.home)
    result = api.handle("index", dict(queue=window("local"), focus=plan["id"]))
    assert result["queue"] == dict(
        active=2, local=1, ready=1, blocked=0, waiting=0, expired=0, recheck=0
    )
    assert result["plans"] == [frozen] and result["focused_plan"]["can_launch"]
    assert result["queue_page"] == dict(window("local"), count=1, last=0)
    future = state.now() + timedelta(minutes=12)
    with (
        patch.object(codec, "now", return_value=future.isoformat()),
        patch.object(state, "now", return_value=future),
    ):
        past = api.handle("index", dict(queue=window("expired"), focus=plan["id"]))
        assert past["queue"]["local"] == past["queue"]["expired"] == 1
        assert not past["focused_plan"] and not past["plans"][0]["can_launch"]
        assert past["plans"][0]["id"] == plan["id"]
        data = call(capsys, peer.home, "dashboard", "--queue", "local", "--page", "2")["dashboard"]
        assert data["queue_page"]["page"] == 0 and [p["id"] for p in data["plans"]] == [
            frozen["id"]
        ]
    drafts.change(peer.home, "withdraw", frozen["id"], frozen["confirm"])
    assert api.handle("index", dict(focus=frozen["id"]))["focused_plan"] is None
    assert peer.commands == before


def test_queue_filter_before_paging_and_editor_outside_top_priority_page(peer):
    app = Service(peer.home)
    old, *newer = [
        control.prepare(peer.home, dict(peer.input, group=f"trial-{n}")) for n in range(28)
    ]
    before = list(peer.commands)
    first = app.handle("index", dict(focus=old["id"]))
    assert len(first["plans"]) == 25 and first["queue_page"]["last"] == 1
    assert first["focused_plan"]["id"] == old["id"] and first["focused_plan"]["can_launch"]
    page = app.handle("index", dict(queue=window("ready", 1, 0, "example")))
    assert [p["id"] for p in page["plans"]] == [newer[1]["id"], newer[0]["id"], old["id"]]
    assert not ({p["id"] for p in page["plans"]} & {p["id"] for p in first["plans"]})
    app.handle(
        "organize",
        dict(
            kind="plan",
            item=old["id"],
            stamp=None,
            confirm=records.plan_digest(old),
            values=dict(priority=1),
        ),
    )
    high = app.handle("index", dict(queue=window("ready", 20, 1, "example"), focus=old["id"]))
    assert high["queue_page"] == dict(window("ready", 0, 1, "example"), count=1, last=0)
    assert not high["focused_plan"] and [p["id"] for p in high["plans"]] == [old["id"]]
    assert app.handle("index", dict(queue=window(project="absent")))["plans"] == []
    assert peer.commands == before


@pytest.mark.parametrize(
    "payload",
    [
        dict(queue=window(page=-1)),
        dict(queue=window(priority=True)),
        dict(queue=window(scope="submit")),
        dict(queue=window(project="/home/secret")),
        dict(queue=None),
        dict(focus=None),
        dict(focus="not-an-id"),
        dict(queue=dict(window(), argv=["x"])),
    ],
)
def test_strict_queue_query(peer, payload):
    with pytest.raises(Problem):
        Service(peer.home).handle("index", payload)
