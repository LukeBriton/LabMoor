"""Readers must not compete for BEGIN IMMEDIATE or silently initialize lost history."""

import sqlite3
from unittest.mock import patch

import pytest
from test_research_control import peer as peer
from test_research_registration import box as box
from test_research_registration import stage
from test_research_verification import collected, ledger, offline_state
from test_workbench_http import action, auth, live

from labmoor import transport
from labmoor.execution import ledger as original
from labmoor.private import Problem
from labmoor.research import (
    comparison,
    control,
    drafts,
    logbook,
    offline,
    onboarding,
    provenance,
    records,
    templates,
    verification,
    views,
)


def test_index_during_writer_sees_last_commit_without_claiming_write_lock(peer):
    home = peer.home
    run = collected(peer)
    item = views.detail(home, run)
    draft = control.prepare(home, peer.input)
    path = ledger(home)
    with live(home) as app:
        bearer = auth(app)
        db = sqlite3.connect(path, isolation_level=None, timeout=1)
        try:
            db.execute("BEGIN IMMEDIATE")
            db.execute("DELETE FROM research_runs")
            db.execute("DELETE FROM research_plans")
            assert action(app, bearer, "index")["runs"][0]["run"] == run
            assert action(app, bearer, "detail", run=run)["logs"] == item["logs"]
            assert drafts.listing(home)["plans"][0]["id"] == draft["id"]
            assert (
                logbook.browse(home, run, "stdout", None, None)["text"]
                == item["logs"]["stdout"]["text"]
            )
            assert control.existing(home, run)[0]["run"] == run
            assert verification.verify(home)["ok"]
        finally:
            db.rollback()
            db.close()
    assert verification.verify(home)["ok"]


def test_parallel_audit_templates_and_comparison_are_read_only(peer):
    home = peer.home
    run = collected(peer)
    plan, _ = control.existing(home, run)
    recipe = templates.save(home, "原始 1", plan["id"], records.plan_digest(plan), "frozen")
    peer.live = True
    peer.events = []
    other = collected(peer)
    before = offline_state(home)
    with (
        offline.view(home) as audit,
        patch.object(transport, "_run", side_effect=AssertionError),
        patch.object(records, "transaction", side_effect=AssertionError),
    ):
        assert audit.execute("PRAGMA query_only").fetchone() == (1,)
        assert views.index(home)["templates"][0]["id"] == recipe["id"]
        settings, source = templates.settings(home, recipe["id"], recipe["stamp"])
        assert provenance.select(home, settings, source)[0]["snapshot"] == plan["snapshot"]
        result = comparison.select(home, [dict(run=r, metric=None) for r in (run, other)])
        assert [r["run"] for r in result["experiments"]] == [run, other]
        assert verification.verify(home)["ok"]
    assert offline_state(home) == before


def test_early_v3_optional_tables_need_no_migration_for_browsing(peer):
    home = peer.home
    draft = control.prepare(home, peer.input)
    with records.transaction(home) as db:
        db.execute("DROP TABLE research_plan_closures")
    before = offline_state(home)
    with patch.object(records, "transaction", side_effect=AssertionError):
        result = views.index(home)
        assert not result["templates"] and not result["imports"]
        assert result["plans"] == drafts.listing(home)["plans"]
        assert result["plans"][0]["id"] == draft["id"]
    assert before == offline_state(home)


@pytest.mark.parametrize("kind", ["blank", "prior", "initialized"])
def test_dashboard_keeps_first_use_and_then_only_reads(tmp_path, kind):
    home = tmp_path / "控制 # 甲"
    if kind == "prior":
        with original.transaction(home):
            pass
    elif kind == "initialized":
        onboarding.create(home)
    else:
        home.mkdir(mode=0o700)
    assert not views.index(home)["runs"]
    before = offline_state(home)
    with patch.object(records, "transaction", side_effect=AssertionError):
        assert not drafts.listing(home)["plans"]
        assert not views.index(home)["plans"]
    assert before == offline_state(home)


@pytest.mark.parametrize("lost", ["research_segments", "research_runs", "research_plans"])
def test_lost_table_after_submission_is_not_a_blank_controller(peer, lost):
    home = peer.home
    collected(peer)
    with records.transaction(home) as db:
        db.execute("DROP TABLE " + lost)
    before = offline_state(home)
    with pytest.raises(Problem, match="RESEARCH_LEDGER_MISSING"):
        views.index(home)
    assert offline_state(home) == before


def test_read_errors_do_not_trigger_initialization(peer):
    home = peer.home
    collected(peer)
    with (
        patch.object(records, "transaction", side_effect=AssertionError),
        patch.object(records, "keys", side_effect=Problem("LEDGER_MISSING", 3)),
        pytest.raises(Problem, match="LEDGER_MISSING"),
    ):
        views.index(home)


def test_lost_saved_recipes_do_not_look_like_an_empty_list(peer):
    plan = control.prepare(peer.home, peer.input)
    templates.save(peer.home, "模板", plan["id"], records.plan_digest(plan), "current")
    with records.transaction(peer.home) as db:
        db.execute("DROP TABLE research_templates")
    with pytest.raises(Problem, match="RESEARCH_LEDGER_MISSING"):
        views.index(peer.home)


def test_lost_staged_imports_do_not_look_like_an_empty_list(box):
    app, _, _, path = box
    stage(app, path)
    with records.transaction(app.home) as db:
        db.execute("DROP TABLE research_imports")
    with pytest.raises(Problem, match="RESEARCH_LEDGER_MISSING"):
        views.index(app.home)


def test_corrupt_version_does_not_attempt_setup(peer):
    collected(peer)
    with records.transaction(peer.home) as db:
        db.execute("PRAGMA user_version=4")
    with (
        patch.object(records, "transaction", side_effect=AssertionError),
        pytest.raises(Problem, match="LEDGER_VERSION"),
    ):
        views.index(peer.home)
