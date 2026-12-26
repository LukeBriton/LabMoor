"""A stale survey cannot authorize work or erase holds on the same verified installation host."""

from datetime import timedelta
from unittest.mock import patch

import pytest
from test_research_budget import alias, launch
from test_research_cli import call as cli
from test_research_control import capacity
from test_research_control import peer as peer
from test_workbench_http import action, auth, live

from labmoor import state, transport
from labmoor.execution import codec
from labmoor.private import Problem, encode, write
from labmoor.research import (
    access,
    control,
    evidence,
    planning,
    provenance,
    records,
    survey,
    views,
)
from labmoor.research.exposure import Catalog


def prepare(peer, mode="lost", *, same=True):
    peer.input.update(cpu=2, memory_mib=8192)
    other = alias(peer, same=same)
    with patch.object(transport, "_run", side_effect=other.receive):
        other.setup()
    plan, confirm, grant = peer.prepare()
    run = plan["run"]
    if mode in ("lost", "rejected"):
        peer.mode = "lose-submit"
        with pytest.raises(Problem, match="SSH_TIMEOUT"):
            control.apply(peer.home, plan["id"], confirm, grant)
        if mode == "rejected":
            peer.events = peer.events[:1]
            peer.events.append(
                evidence.event(peer.ref, peer.events, "rejected", dict(code="LAUNCH_FAILURE"))
            )
            peer.live = False
            assert (
                control.recover(peer.home, run, "status", peer.recovery(run))["phase"] == "REJECTED"
            )
    else:
        control.apply(peer.home, plan["id"], confirm, grant)
        if mode == "cancel":
            control.recover(peer.home, run, "cancel", peer.recovery(run))
    other.input.update(cpu=3, memory_mib=8192, argv=["separate"])
    return other


def observations(other, *, survey_age=planning.SURVEY_AGE, system_age=0, report=None):
    now = state.now()
    access.keep(
        other.home,
        other.host,
        "survey",
        other.binding,
        dict(scope=survey.validate(other.profile), report=report or other.report),
        at=(now - timedelta(seconds=survey_age)).isoformat(),
    )
    access.keep(
        other.home,
        other.host,
        "system",
        other.binding,
        dict(capacity(), memory_mib=12288),
        at=(now - timedelta(seconds=system_age)).isoformat(),
    )


def candidate(other):
    plan = control.prepare(other.home, other.input)
    display = views.preview(Catalog(other.home), plan)
    (choice,) = display["choices"]
    node = next(n for n in views.index(other.home)["nodes"] if n["key"] == choice["host"])
    return plan, choice, node


@pytest.mark.parametrize(
    "mode,same,count",
    [
        ("running", True, 1),
        ("lost", True, 1),
        ("cancel", True, 1),
        ("rejected", True, 0),
        ("lost", False, 0),
    ],
)
def test_expired_survey_on_another_address_cannot_hide_a_live_hold(peer, mode, same, count):
    other = prepare(peer, mode, same=same)
    observations(other)
    with patch.object(transport, "_run", side_effect=AssertionError):
        plan, choice, node = candidate(other)
        assert not plan["ready"] and not plan["contract"] and not plan["placement"]
        assert choice["status"] == "BLOCKED" and choice["blocked"] == ["SURVEY_STALE"]
        assert choice["budget"] is None
        assert node["state"] == "FRESH" and not node["survey_fresh"]
        assert choice["held"] == node["budget"]["held"] == count
        assert choice["available"] == dict(cpu=4 - count * 2, memory_mib=12288 - count * 8192)
        assert choice["waiting"] == (["CPU_RESERVED", "MEMORY_RESERVED"] if count else [])
        assert "boot" not in plan["choice"]["candidates"][0]["observed"]
        assert peer.node["boot"].encode() not in encode(choice)
        with pytest.raises(Problem, match="NO_PLACEMENT"):
            control.reservation(peer.home, plan["id"], records.plan_digest(plan), "0" * 32)
        with records.transaction(peer.home) as db:
            assert encode(records.plan(db, plan["id"])) == encode(plan)
        observations(other, survey_age=0)
        reviewed, fresh, _ = candidate(other)
        assert reviewed["ready"] == (not count)
        assert fresh["held"] == choice["held"] and fresh["available"] == choice["available"]
        assert fresh["waiting"] == choice["waiting"]
    assert peer.commands.count("submit") == 1 and not other.commands.count("submit")


@pytest.mark.parametrize("reason", ["isolated", "boot", "storage", "expired_system", "future"])
def test_historical_hold_requires_matching_proof_and_fresh_system(peer, reason):
    other = prepare(peer)
    report = other.report
    if reason == "boot":
        report = dict(report, node=dict(other.node, boot=codec.identifier()))
    if reason == "storage":
        storage = dict(other.data, path=dict(other.data["path"], physical="/other"))
        report = dict(report, storage=dict(ok=True, result=storage))
    observations(
        other,
        report=report,
        survey_age=-120 if reason == "future" else planning.SURVEY_AGE,
        system_age=planning.SYSTEM_AGE if reason == "expired_system" else 0,
    )
    if reason == "isolated":
        write(state.record_path(peer.home, other.host, "unverified"), {"version": 1})
    with patch.object(transport, "_run", side_effect=AssertionError):
        plan, choice, _ = candidate(other)
    assert not plan["ready"] and choice["status"] == "BLOCKED"
    assert choice["held"] == 0 and not plan["contract"] and not choice["budget"]
    assert "boot" not in plan["choice"]["candidates"][0]["observed"]
    if reason == "isolated":
        assert "IDENTITY_UNVERIFIED" in choice["blocked"]
        assert choice["available"] == dict(cpu=None, memory_mib=None)
    else:
        assert "SURVEY_STALE" in choice["blocked"]


def test_waiting_primary_and_blocked_alternative_keep_selection_and_budget_separate(peer):
    other = prepare(peer)
    observations(other)
    request = dict(other.input, hosts=[other.host.id, peer.host.id])
    with patch.object(transport, "_run", side_effect=AssertionError):
        plan = control.prepare(peer.home, request)
    assert not plan["ready"] and not plan["contract"]
    selected, blocked = plan["choice"]["candidates"]
    assert selected["status"] == "WAITING" and plan["placement"] == selected["target"]
    assert selected["host"] == peer.host.id and selected["budget"]["storage"] > 0
    assert blocked["status"] == "BLOCKED" and blocked["host"] == other.host.id
    assert blocked["reservations"] == selected["reservations"]
    assert "budget" not in blocked and "boot" not in blocked["observed"]
    assert blocked["available"] == dict(cpu=2, memory_mib=4096)


def test_mixed_ready_plan_preserves_original_review_and_non_executable_offline_draft(peer):
    other = prepare(peer)
    observations(other)
    settings = dict(other.input, hosts=[peer.host.id, other.host.id], cpu=1, memory_mib=64)
    with patch.object(transport, "_run", side_effect=AssertionError):
        plan = control.prepare(peer.home, settings)
        assert plan["ready"] and plan["placement"]["host"] == peer.host.id
        blocked = plan["choice"]["candidates"][1]
        assert blocked["blocked"] == ["SURVEY_STALE"]
        assert not blocked["reservations"] and "boot" not in blocked["observed"]
        source, _ = provenance.select(peer.home, settings, provenance.choice(plan))
        with records.transaction(peer.home) as db:
            planning.verify(peer.home, db, plan, records.plan_digest(plan), source)
            ids = dict(planning.identifiers(), draft_version=1)
            draft = planning.build(peer.home, db, settings, source, ids, codec.now())
        assert not draft["ready"]
        assert all(
            row["blocked"] == ["LOCAL_DRAFT"] and not row["reservations"]
            for row in draft["choice"]["candidates"]
        )


@pytest.mark.parametrize("same,extra", [(True, False), (False, False), (True, True)])
def test_ready_plan_masks_only_the_stale_alternative_in_cli_and_workbench(
    peer, tmp_path, capsys, same, extra
):
    other = prepare(peer, same=same)
    if extra:
        other.input.update(cpu=1, memory_mib=64)
        launch(other)
    observations(other)
    path = tmp_path / "plan.toml"
    path.write_text(
        "project='example'\nentry='run.py'\nfiles=['run.py']\nhosts=['worker','alt']\n"
        "cpu=1\nmemory_mib=64\nargv=['other-job']\n",
        encoding="utf-8",
    )
    with patch.object(transport, "_run", side_effect=AssertionError):
        shown = cli(capsys, peer.home, "plan", "--file", path)["plan"]
        assert shown["ready"]
        selected, stale = shown["choices"]
        assert selected["status"] == "ELIGIBLE" and selected["held"] == 1 + int(extra)
        assert selected["available"] == dict(cpu=2 - int(extra), memory_mib=8192 - 64 * int(extra))
        assert stale["status"] == "BLOCKED" and stale["blocked"] == ["SURVEY_STALE"]
        assert stale["available"] == dict(cpu=None, memory_mib=None)
        assert stale["held"] == int(extra)
        with records.transaction(peer.home) as db:
            original = records.plan(db, shown["id"])
        private = original["choice"]["candidates"][1]
        assert private["available"] == dict(cpu=4 - int(extra), memory_mib=12288 - 64 * int(extra))
        assert len(private["reservations"]) == stale["held"]
        assert shown["confirm"] == records.plan_digest(original)
        with live(peer.home) as app:
            key = auth(app)
            index = action(app, key, "index", focus=shown["id"])
            saved = next(p for p in index["plans"] if p["id"] == shown["id"])
            assert saved["choices"] == shown["choices"] and saved["confirm"] == shown["confirm"]
            created = action(app, key, "plan", settings=shown["settings"])
            assert created["choices"] == shown["choices"]
        source, _ = provenance.select(peer.home, original["settings"], provenance.choice(original))
        with records.transaction(peer.home) as db:
            assert encode(records.plan(db, shown["id"])) == encode(original)
            planning.verify(peer.home, db, original, shown["confirm"], source)
