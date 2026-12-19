"""The inbox is local. Neither saving a request nor opening it has transfer authority."""

from unittest.mock import patch

import pytest
from test_research_control import peer as peer
from test_research_reading import begin, finish

from labmoor import state, transport
from labmoor.private import Problem, digest, write
from labmoor.research import control, records, sync_tasks, verification, views
from labmoor.research import protocol as wire
from labmoor.workbench.service import Service


def test_offline_checkpoint_intent_is_exact_persistent_and_reversible(peer):
    run = begin(peer)
    finish(peer, run)
    write(state.record_path(peer.home, peer.host, "unverified"), {"version": 1})
    with patch.object(transport, "_run", side_effect=AssertionError):
        app = Service(peer.home)
        checkpoint = app.handle("sync-list", dict(mode="checkpoint", page=0, run=run))["items"][0]
        assert checkpoint["state"] == "INDEXED" and not checkpoint["can_read"]
        assert checkpoint["pending"] == len(peer.raw) and not checkpoint["verified_bytes"]
        change = dict(run=run, key=checkpoint["key"], stamp=None, saved=True)
        stored = app.handle("sync-intent", change)
        with pytest.raises(Problem, match="SYNC_CHANGED"):
            app.handle("sync-intent", change)
        with pytest.raises(Problem, match="UNKNOWN_OBJECT"):
            app.handle("sync-intent", dict(change, key=digest("../../outside")))
        items = Service(peer.home).handle("sync-list", dict(mode="saved", page=2, run=None))
        assert items["page"] == 0 and items["items"][0]["stamp"] == stored["stamp"]
        assert items["items"][0]["recovery_error"] == "IDENTITY_UNVERIFIED"
        assert views.index(peer.home)["sync"]["saved"] == 1
        app.handle("sync-intent", dict(change, stamp=stored["stamp"], saved=False))
        assert not sync_tasks.listing(peer.home, "saved", 0)["items"]
        assert views.detail(peer.home, run)["execution"] == "SUCCEEDED"
        assert not verification.verify(peer.home)["issues"]


def test_task_progress_is_independent_of_completion_and_no_implicit_retries(peer):
    peer.raw = b"x" * (wire.CHUNK + 17)
    run = begin(peer)
    logs = sync_tasks.listing(peer.home, "log", 0)["items"]
    assert all(log["state"] == "UNSEALED" and log["pending"] is None for log in logs)
    sync_tasks.change(peer.home, run, logs[0]["key"], None, True)
    finish(peer, run)
    grant = peer.recovery(run)
    control.recover(peer.home, run, "read", grant, names=["stdout"])
    task = sync_tasks.listing(peer.home, "partial", 0)["items"][0]
    assert task["state"] == "PARTIAL" and task["offset"] == wire.CHUNK
    assert task["pending"] == 17 and task["verified_bytes"] == 0 and task["saved"]
    control.recover(peer.home, run, "read", grant, names=["stdout"])
    done = sync_tasks.listing(peer.home, "verified", 0)["items"][0]
    assert done["verified_bytes"] == len(peer.raw) and done["pending"] == 0
    assert not sync_tasks.listing(peer.home, "saved", 0)["items"]
    summary = views.detail(peer.home, run)["sync"]
    assert summary["verified"] == summary["indexed"] == 1
    assert summary["pending"] == 2 and not summary["complete"]
    assert peer.commands.count("read") == 2


def test_damaged_intents_leave_other_evidence_and_no_implicit_authority(peer):
    run = begin(peer)
    item = sync_tasks.listing(peer.home, "all", 0)["items"][0]
    sync_tasks.change(peer.home, run, item["key"], None, True)
    with records.transaction(peer.home) as db:
        db.execute("DELETE FROM research_sync_intents_v1")
    assert not views.index(peer.home)["sync_available"]
    assert not sync_tasks.listing(peer.home, "all", 0)["available"]
    assert verification.verify(peer.home)["issues"] == ["SYNC_HISTORY"]
    with pytest.raises(Problem, match="SYNC_HISTORY"):
        sync_tasks.change(peer.home, run, item["key"], None, True)
