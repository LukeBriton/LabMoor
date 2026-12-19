"""Local recovery with synthetic transfers and independent controller clients."""

from datetime import timedelta
from unittest.mock import patch

import pytest
from test_research_control import peer as peer
from test_research_download import binary as binary
from test_research_reading import advance, begin, finish, start
from test_research_segments import store as store

from labmoor import state, transport
from labmoor.private import Problem
from labmoor.research import (
    access,
    actions,
    control,
    logbook,
    records,
    results,
    sync_tasks,
    verification,
)
from labmoor.research import protocol as wire
from labmoor.snapshot import policy
from labmoor.workbench.service import Service


def test_unverified_prefix_cannot_follow_a_replaced_file(store):
    db, entry, raw = store
    cursor = entry["copies"]["stdout"]
    sealed = dict(
        name="stdout",
        kind="log",
        bytes=len(raw),
        sha256=cursor["sha256"],
        identity="new",
        error=None,
    )
    entry["status"] = dict(files=[sealed])
    with pytest.raises(Problem, match="OUTPUT_CHANGED"):
        results.requests(db, entry, ["stdout"])
    sealed["identity"] = cursor["identity"]
    request = results.requests(db, entry, ["stdout"])[0]
    assert request["offset"] == len(raw) and request["prior"] == sealed["sha256"]
    assert not cursor["verified"]
    cursor["available"] = len(raw) - 1
    with pytest.raises(Problem, match="CURSOR_CORRUPT"):
        results.requests(db, entry, ["stdout"])


def test_replacement_of_an_empty_log_blocks_resume_but_not_local_pages(store):
    db, entry, raw = store
    initial = entry["copies"]["stdout"]
    cursor = dict(initial, offset=0, available=0, sha256=policy.hash_bytes(b""))
    entry["copies"]["stderr"] = cursor
    record = dict(
        name="stderr", kind="log", identity="new", bytes=0, sha256=cursor["sha256"], error=None
    )
    entry["status"] = dict(files=[record])
    with pytest.raises(Problem, match="OUTPUT_CHANGED"):
        results.requests(db, entry, ["stderr"])
    assert results.content(db, entry, "stdout") == raw
    assert not logbook.page(db, entry, "stderr", set())["samples"]


def test_conflicting_seal_disables_resume_without_losing_local_history(peer):
    home = peer.home
    run = begin(peer)
    prefix = b"step 1\n" * (wire.CHUNK // 7 + 1)
    peer.payloads.update(stdout=prefix + b"x" * 40, stderr=b"step 2\n")
    control.recover(home, run, "read", peer.recovery(run))
    expected = control.existing(home, run)[1]["copies"]
    key = sync_tasks.listing(home, "log", 0, run)["items"][0]["key"]
    intent = sync_tasks.change(home, run, key, None, True)

    # Still longer than the stored offset, but shorter than the last observed length.
    peer.payloads.update(stdout=prefix + b"x" * 10, stderr=b"step 3\n")
    finish(peer, run)
    before = list(peer.commands)
    page = sync_tasks.listing(home, "issue", 0, run)
    assert page["counts"]["issue"] == page["totals"]["unavailable"] == 2
    assert page["counts"]["partial"] == 0
    for item in page["items"]:
        name = item["name"]
        assert item["error"] == "OUTPUT_CHANGED" and item["pending"] is None
        assert item["offset"] == expected[name]["offset"] and not item["verified"]
        assert not (item["can_save"] or item["can_read"] or item["can_collect"])
        for operation in ("sync", "collect"):
            with pytest.raises(Problem, match="OUTPUT_CHANGED"):
                actions.preview(home, operation, dict(run=run, names=[name]))
    assert verification.verify(home, run)["runs"][0]["issues"] == ["OUTPUT_CHANGED"]
    assert control.existing(home, run)[1]["copies"] == expected
    with records.browse(home) as db:
        entry = records.load(db, run)[1]
        assert results.content(db, entry, "stdout") == prefix[: wire.CHUNK]
        assert results.content(db, entry, "stderr") == b"step 2\n"
    sync_tasks.change(home, run, key, intent["stamp"], False)
    other = page["items"][1]
    with pytest.raises(Problem, match="SYNC_UNAVAILABLE"):
        sync_tasks.change(home, run, other["key"], None, True)
    assert peer.commands == before


def test_revocation_during_read_keeps_one_chunk_but_issues_no_next_ticket(peer):
    home = peer.home
    run = begin(peer)
    peer.payloads["stdout"] = b"x" * (wire.CHUNK - 1) + "新\n".encode()
    finish(peer, run)
    app = Service(home)
    first = start(app, run, "collect", ["stdout"])
    grant = app.reader.current.grant

    def revoke_on_reply(*args, **kwargs):
        reply = peer.receive(*args, **kwargs)
        if peer.commands[-1] == "read":
            access.revoke(home, grant)
        return reply

    with patch.object(transport, "_run", side_effect=revoke_on_reply):
        stopped = advance(app, first)
    assert stopped["outcome"] == "STOPPED" and stopped["ticket"] is None
    assert stopped["bytes"] == wire.CHUNK and app.reader.current is None
    with records.browse(home) as db:
        assert db.execute(
            "SELECT count(*) FROM audit WHERE subject=? AND operation='research-revoke'", (grant,)
        ).fetchone() == (1,)
    with pytest.raises(Problem, match="SERIES_CLOSED"):
        advance(app, first)
    reopened = Service(home)
    assert peer.commands.count("read") == 1
    final = advance(reopened, start(reopened, run, "collect", ["stdout"]))
    assert final["outcome"] == "VERIFIED" and final["bytes"] == 3
    assert results.export(home, run, "stdout").read_bytes() == peer.payloads["stdout"]
    assert peer.commands.count("read") == 2 and peer.commands.count("submit") == 1


def test_delayed_follow_reconciles_before_opening_a_connection(peer):
    run = begin(peer)
    app = Service(peer.home)
    ticket = start(app, run)
    before = list(peer.commands)
    later = state.now() + timedelta(seconds=records.STATUS_AGE)
    with patch.object(state, "now", return_value=later):
        stopped = advance(app, ticket)
    assert stopped["outcome"] == "RECONCILE" and stopped["ticket"] is None
    assert not stopped["completed"] and app.reader.current is None
    assert peer.commands == before


def test_expiry_with_another_writer_retains_the_committed_range(binary):
    app = binary.app
    step = advance(app, binary.open())
    grant = app.reader.current.grant
    app.reader.current.deadline = 0
    with access.writer(binary.home):
        app.reader.expire()
    assert app.reader.current is None
    with records.browse(binary.home) as db:
        assert db.execute("SELECT revoked FROM research_grants WHERE id=?", (grant,)).fetchone()[0]
    with pytest.raises(Problem, match="SERIES_CLOSED"):
        advance(app, step)
    assert binary.row()["verified_bytes"] == step["offset"] and len(binary.calls) == 1


def test_repeated_grant_cleanup_retains_first_revocation_time(binary):
    app = binary.app
    step = binary.open()
    grant = app.reader.current.grant
    access.revoke(binary.home, grant)
    with records.browse(binary.home) as db:
        when = db.execute("SELECT revoked FROM research_grants WHERE id=?", (grant,)).fetchone()
        assert when and when[0]
    assert app.handle("stop", dict(ticket=step["ticket"]))["outcome"] == "STOPPED"
    with records.browse(binary.home) as db:
        assert (
            db.execute("SELECT revoked FROM research_grants WHERE id=?", (grant,)).fetchone()
            == when
        )
        assert db.execute(
            "SELECT count(*) FROM audit WHERE subject=? AND operation='research-revoke'", (grant,)
        ).fetchone() == (1,)
    assert not binary.calls
