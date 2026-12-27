"""Keep recorded text progress independent of the raw replica and of transfer authority."""

from contextlib import contextmanager
from unittest.mock import patch

import pytest
from test_agent_live import ask, denied, share
from test_research_cli import call as cli
from test_research_control import peer as peer
from test_research_download import Output
from test_research_dual_copy import replica
from test_research_reading import advance, begin, finish, start

from labmoor import state, transport
from labmoor.private import Problem, encode, write
from labmoor.research import (
    access,
    control,
    evidence,
    object_files,
    object_reader,
    object_transfer,
    records,
    sync_tasks,
    views,
)
from labmoor.research import protocol as wire
from labmoor.research.exposure import Catalog
from labmoor.snapshot import policy


@contextmanager
def offline(peer):
    ledger = peer.home / "execution" / "ledger.sqlite3"
    before = policy.hash_bytes(ledger.read_bytes())
    commands = list(peer.commands)
    with (
        patch.object(transport, "_run", side_effect=AssertionError),
        patch.object(access, "writer", side_effect=AssertionError),
        patch.object(records, "transaction", side_effect=AssertionError),
        patch.object(object_files, "block", side_effect=AssertionError),
        patch.object(object_files, "verify", side_effect=AssertionError),
    ):
        yield
    assert peer.commands == commands
    assert policy.hash_bytes(ledger.read_bytes()) == before


def progress(offset, remaining, verified=False, *, warning=None):
    return dict(
        offset=offset,
        remaining=remaining,
        verified=verified,
        next_bytes=None if remaining is None else min(remaining, wire.CHUNK),
        warning=warning,
    )


def test_separate_raw_and_analysis_progress_across_stop_and_explicit_resume(peer, capsys):
    payload = b'{"loss":0.5}'.ljust(wire.CHUNK + 17)
    peer.payloads["metrics.json"] = payload
    run = begin(peer)
    finish(peer, run)
    (original,) = sync_tasks.listing(peer.home, "artifact", 0, run)["items"]
    intent = sync_tasks.change(peer.home, run, original["key"], None, True)
    output = replica(peer, payload, run=run)
    with offline(peer):
        page = output.app.handle("sync-list", dict(mode="analysis", run=run, page=8))
        assert page["page"] == page["last"] == 0
        assert page["count"] == page["counts"]["analysis"] == page["counts"]["verified"] == 1
        assert page["counts"]["pending"] == 3 and page["totals"]["pending"] == 2
        assert page["counts"]["saved"] == page["totals"]["saved"] == 0
        (item,) = page["items"]
        assert item["stamp"] == intent["stamp"] and item["saved"] and not item["can_save"]
        assert item["analysis"] == progress(0, len(payload))
        assert item["analysis"]["next_bytes"] == wire.CHUNK
        assert not item["saved_copy"] and item["verified"] and item["pending"] == 0

    step = advance(output.app, start(output.app, run, "collect", [output.name]))
    assert step["bytes"] == wire.CHUNK and step["ticket"]
    assert output.app.handle("stop", dict(ticket=step["ticket"]))["outcome"] == "STOPPED"
    with offline(peer):
        args = ["files", "--filter", "analysis", "--run", run]
        current = cli(capsys, peer.home, *args)["files"]
        assert current["totals"] == page["totals"]
        (paused,) = current["items"]
        assert paused["download"] == item["download"] and paused["offset"] == len(payload)
        assert paused["pending"] == 0 and paused["verified_bytes"] == len(payload)
        assert paused["analysis"] == progress(wire.CHUNK, 17)
        assert paused["analysis"]["next_bytes"] == 17
        assert paused["can_collect"] and not paused["can_download"]
        detail = views.detail(peer.home, run)
        assert detail["metrics"] is None and detail["sync"] == page["totals"]
        assert (
            next(f for f in detail["files"] if f["key"] == output.key)["analysis"]
            == paused["analysis"]
        )
        assert output.app.reader.current is None
        with pytest.raises(Problem, match="SERIES_CLOSED"):
            advance(output.app, step)

    done = advance(output.app, start(output.app, run, "collect", [output.name]))
    assert done["bytes"] == 17 and done["outcome"] == "VERIFIED"
    with offline(peer):
        final = sync_tasks.listing(peer.home, "analysis", 0, run)
        assert not final["items"] and final["count"] == final["counts"]["analysis"] == 0
        assert final["totals"] == page["totals"]
        row = output.row("artifact")
        assert row["analysis"] == progress(len(payload), 0, True)
        assert row["download"] == item["download"] and not row["can_collect"]
        assert output.target.read_bytes() == payload


def test_live_prefix_empty_and_conflicting_seal(peer):
    peer.payloads.update({"stdout": b"", "stderr": b"before", "metrics.json": b""})
    run = begin(peer)
    control.recover(peer.home, run, "read", peer.recovery(run))
    with offline(peer):
        rows = sync_tasks.listing(peer.home, "all", 0, run)
        assert not rows["counts"]["analysis"]
        files = {row["name"]: row["analysis"] for row in rows["items"]}
        assert files == {
            "stdout": progress(0, None),
            "stderr": progress(6, None),
            "metrics.json": progress(0, None),
            "epoch.pt": None,
        }

    peer.payloads["stderr"] = b"after!"
    finish(peer, run)
    with offline(peer):
        rows = sync_tasks.listing(peer.home, "all", 0, run)
        current = {row["name"]: row for row in rows["items"]}
        bad = current["stderr"]
        assert bad["error"] == "OUTPUT_CHANGED" and bad["analysis"] == progress(6, None)
        assert not bad["can_read"] and not bad["can_collect"]
        assert current["epoch.pt"]["analysis"] is None
        for name in ("stdout", "metrics.json"):
            assert current[name]["analysis"] == progress(0, 0)
            assert current[name]["can_collect"]
    control.recover(peer.home, run, "read", peer.recovery(run), names=["stdout", "metrics.json"])
    with offline(peer):
        verified = sync_tasks.listing(peer.home, "verified", 0, run)["items"]
        assert {f["name"] for f in verified} == {"stdout", "metrics.json"}
        assert all(f["analysis"] == progress(0, 0, True) and not f["can_collect"] for f in verified)


def test_missing_artifact_and_unverified_nonempty_eof_are_distinct(peer):
    run = begin(peer)
    control.recover(peer.home, run, "read", peer.recovery(run), names=["stdout"])
    finish(peer, run, notify=False)
    data = peer.events.pop()["data"]
    data["files"][2].update(error="MISSING", bytes=None, identity=None, sha256=None)
    peer.events.append(evidence.event(peer.ref, peer.events, "exited", data))
    control.recover(peer.home, run, "status", peer.recovery(run))
    with offline(peer):
        page = sync_tasks.listing(peer.home, "all", 0, run)
        files = {row["name"]: row for row in page["items"]}
        missing = files["metrics.json"]
        assert missing["analysis"] == progress(0, None)
        assert missing["error"] == "MISSING" and not missing["can_collect"]
        eof = files["stdout"]
        assert eof["analysis"] == progress(len(peer.raw), 0)
        assert eof["can_collect"] and not eof["verified"] and not page["counts"]["analysis"]


@pytest.mark.parametrize("warning", ["OUTPUT_CHANGED", "GENERATION_CHANGED"])
def test_last_source_warning_is_run_scoped_and_identity_still_gates_transfer(peer, warning):
    interrupted = warning == "GENERATION_CHANGED"
    size = wire.CHUNK + 17 if interrupted else 17
    x = replica(peer, b"x" * size)
    if interrupted:
        step = advance(x.app, start(x.app, x.run, "collect", [x.name]))
        x.app.handle("stop", dict(ticket=step["ticket"]))
    peer.payloads[x.name] = b"y" * (size - 1)
    with pytest.raises(Problem, match=warning):
        advance(x.app, start(x.app, x.run, "collect", [x.name]))
    with offline(peer):
        (item,) = sync_tasks.listing(x.home, "analysis", 0, x.run)["items"]
        assert item["analysis"] == progress(size - 17, 17, warning=warning)
        assert item["pending"] == 0 and item["verified"] and not item["saved_copy"]
        assert item["can_collect"] and item["can_read"]
        assert all(
            row["analysis"]["warning"] == warning
            for row in sync_tasks.listing(x.home, "log", 0, x.run)["items"]
        )
    control.recover(x.home, x.run, "status", peer.recovery(x.run))
    write(state.record_path(x.home, peer.host, "unverified"), {"version": 1})
    with offline(peer):
        (item,) = sync_tasks.listing(x.home, "analysis", 0, x.run)["items"]
        assert item["analysis"] == progress(size - 17, 17)
        assert item["recovery_error"] == "IDENTITY_UNVERIFIED"
        assert not item["can_collect"] and not item["can_read"] and not item["can_download"]


def test_partial_or_unpublished_raw_copy_does_not_count_as_complete(peer, monkeypatch):
    monkeypatch.setattr(object_reader, "RANGE", 8)
    x = Output(peer, kind="artifact")
    with patch.object(transport, "_run", side_effect=x.read):
        step = advance(x.app, x.open())
        row = x.row("artifact")
        assert row["pending"] == 4 and row["analysis"] == progress(0, 12)
        assert not sync_tasks.listing(x.home, "analysis", 0, x.run)["items"]
        with (
            patch.object(object_transfer, "publish", side_effect=Problem("LOCAL_ERROR")),
            pytest.raises(Problem, match="LOCAL_ERROR"),
        ):
            advance(x.app, step)
    with offline(peer):
        row = x.row("artifact")
        assert row["state"] == "AWAITING_VERIFICATION" and row["pending"] == 0
        assert row["analysis"] == progress(0, 12) and not row["verified"]
        assert not sync_tasks.listing(x.home, "analysis", 0, x.run)["items"]


def test_old_mcp_projection_and_request_scope_do_not_expand(peer):
    x = replica(peer)
    key = share(x.home, [x.run], request=True)
    before = list(peer.commands)
    with patch.object(transport, "_run", side_effect=AssertionError):
        artifacts = ask(peer, key, "list_artifacts", run=1)["items"]
        summary = ask(peer, key, "list_sync_tasks")["items"][0]["progress"]
        assert artifacts[2]["verified"] and artifacts[2]["offset"] == len(x.payload)
        assert all(
            set(f)
            == set("object bytes kind state offset saved verified truncated synced_at".split())
            for f in artifacts
        )
        assert set(summary) == set(
            "total verified partial indexed unavailable pending saved verified_bytes "
            "pending_bytes unknown_sizes complete".split()
        )
        assert b"analysis" not in encode([summary, artifacts])
        denied(x.home, key, "request_sync", "SYNC_UNAVAILABLE", run=1, object=3)
        denied(x.home, key, "get_metrics", "NOT_SHARED", run=1)
    assert peer.commands == before


def test_malformed_cursor_cannot_claim_a_verified_analysis_copy(peer):
    run = begin(peer)
    peer.raw = b"A"
    finish(peer, run)
    control.recover(peer.home, run, "read", peer.recovery(run), names=["stdout"])
    entry = control.existing(peer.home, run)[1]
    original = entry["copies"]["stdout"]
    cat = Catalog(peer.home)
    with offline(peer):
        for bad in (
            dict(verified=1),
            dict(verified="yes"),
            dict(offset=True),
            dict(offset=-1),
            dict(available=1.0),
            dict(available=0),
            dict(offset=0),
            dict(sha256="f" * 64),
            dict(identity="c" * 64),
        ):
            entry["copies"]["stdout"] = dict(original, **bad)
            with pytest.raises(Problem, match="CURSOR_CORRUPT"):
                sync_tasks.objects(cat, entry, {})
        entry["copies"] = {"epoch.pt": original}
        with pytest.raises(Problem, match="CURSOR_CORRUPT"):
            sync_tasks.objects(cat, entry, {})
