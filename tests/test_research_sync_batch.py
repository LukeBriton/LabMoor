"""One operator recommendation from the complete offline scope, before pagination."""

from copy import deepcopy
from unittest.mock import patch

import pytest
from test_research_cli import call
from test_research_control import peer as peer
from test_research_copy_progress import offline
from test_research_download import binary as binary
from test_research_dual_copy import replica
from test_research_reading import advance, begin, finish, start

from labmoor import state
from labmoor.private import Problem, write
from labmoor.research import control, object_reader, records, sync_batch, sync_tasks
from labmoor.research import protocol as wire
from labmoor.workbench.service import Service


def keep(home, item):
    return sync_tasks.change(home, item["run"], item["key"], None, True)


def next_page(home, run=None):
    return Service(home).handle("sync-list", dict(run=run, mode="next", page=8))


def test_next_uses_complete_project_before_paging_and_never_crosses_attempts(peer, capsys):
    first = begin(peer)
    finish(peer, first)
    first_ref, first_events = peer.ref, peer.events.copy()
    original = sync_tasks.listing(peer.home, "all", 0, first)
    chosen = [row for row in original["items"] if row["kind"] != "checkpoint"]
    for item in chosen:
        keep(peer.home, item)
    expected = sum(r["bytes"] for r in chosen)
    for index in range(6):
        peer.update()
        peer.events = []
        peer.pending = False
        peer.live = True
        peer.input.update(group=f"later{index}")
        later = begin(peer)
        finish(peer, later)
    cp = sync_tasks.listing(peer.home, "checkpoint", 0, later)["items"][0]
    keep(peer.home, cp)
    with offline(peer):
        page = sync_tasks.listing(peer.home, "all", 0)
        assert page["last"] == 1 and page["count"] == 28
        assert not any(r["run"] == first for r in page["items"])
        assert page["counts"]["next"] == 3 and "recommendation" not in page
        batch = next_page(peer.home)
        assert batch == call(capsys, peer.home, "files", "--filter", "next")["files"]
        assert batch["recommendation"] == dict(
            run=first, attempt=chosen[0]["attempt"], network=True, action="collect", bytes=expected
        )
        assert batch["page"] == batch["last"] == 0
        assert {r["key"] for r in batch["items"]} == {r["key"] for r in chosen}
        assert batch["count"] == 3 and batch["totals"] == page["totals"]
        scoped = next_page(peer.home, later)
        assert [x["key"] for x in scoped["items"]] == [cp["key"]]
        assert scoped["items"][0]["saved"]
        assert scoped["recommendation"] == dict(
            run=later, attempt=cp["attempt"], network=True, action="download", bytes=cp["bytes"]
        )
    # Explicit ordinary review is still necessary. The advice has no ticket of its own.
    peer.ref, peer.events = first_ref, first_events
    app = Service(peer.home)
    names = [r["name"] for r in batch["items"]]
    answer = advance(app, start(app, first, "collect", names))
    assert answer["outcome"] == "VERIFIED" and answer["bytes"] == expected
    with offline(peer):
        assert next_page(peer.home)["recommendation"] == scoped["recommendation"]


def test_advice_uses_text_cursor_after_verified_replica_and_survives_reopen(peer):
    x = replica(peer, b'{"loss":0.4}'.ljust(wire.CHUNK + 17))
    with offline(peer):
        assert next_page(x.home)["recommendation"] is None
    first = advance(x.app, start(x.app, x.run, "collect", [x.name]))
    assert x.app.handle("stop", dict(ticket=first["ticket"]))["outcome"] == "STOPPED"
    with offline(peer):
        page = next_page(x.home)
        (row,) = page["items"]
        assert row["key"] == x.key and row["verified"] and row["pending"] == 0
        assert page["recommendation"]["bytes"] == row["analysis"]["remaining"] == 17
        assert page["counts"]["analysis"] == 1 and page["counts"]["next"] == 1
        assert page["recommendation"]["action"] == "collect"
    write(state.record_path(x.home, peer.host, "unverified"), {"version": 1})
    with offline(peer):
        page = next_page(x.home)
        assert not page["items"] and page["recommendation"] is None
        assert page["counts"]["analysis"] == 1 and not page["counts"]["next"]


def test_removal_and_untrusted_intents_leave_no_suggestion(peer):
    peer.raw = b"a" * (wire.CHUNK + 7)
    run = begin(peer)
    finish(peer, run)
    first = sync_tasks.listing(peer.home, "log", 0)["items"][0]
    stamp = keep(peer.home, first)["stamp"]
    control.recover(peer.home, run, "read", peer.recovery(run), names=["stdout"])
    assert next_page(peer.home)["recommendation"]["bytes"] == 7
    sync_tasks.change(peer.home, run, first["key"], stamp, False)
    with offline(peer):
        assert next_page(peer.home)["items"] == []
    with records.transaction(peer.home) as db:
        db.execute("DELETE FROM research_sync_intents_v1")
    with offline(peer):
        damaged = next_page(peer.home)
        assert not damaged["available"] and damaged["recommendation"] is None
        assert damaged["counts"]["next"] == 0


def test_incomplete_ranges_keep_the_original_path_and_bound(binary):
    x = binary
    chunk = advance(x.app, x.open())
    assert x.app.handle("stop", dict(ticket=chunk["ticket"]))["outcome"] == "STOPPED"
    with offline(x.peer):
        page = next_page(x.home)
        (row,) = page["items"]
        assert page["recommendation"] == dict(
            run=x.run, attempt=row["attempt"], action="download", bytes=4107, network=True
        )
        assert row["key"] == x.key and row["download"]["offset"] == 4096
    assert len(x.calls) == 1 and not x.target.exists()


def test_one_local_publication_has_priority_and_no_network_budget(binary):
    x = binary
    log = sync_tasks.listing(x.home, "log", 0)["items"][0]
    keep(x.home, log)
    one = advance(x.app, x.open())
    two = advance(x.app, one)
    request = x.app.reader.current
    assert two["ticket"] == request.ticket
    # Simulate a lost client after recording the final range but before publication.
    with patch("labmoor.research.object_transfer.publish", side_effect=KeyboardInterrupt):
        with pytest.raises(KeyboardInterrupt):
            request.advance(x.home)
    with offline(x.peer):
        page = next_page(x.home)
        (row,) = page["items"]
        assert row["key"] == x.key and row["can_finalize"]
        assert page["recommendation"] == dict(
            run=x.run, attempt=row["attempt"], action="finalize", bytes=0, network=False
        )
    assert len(x.calls) == 3 and not x.target.exists()


def test_missing_seal_and_stale_read_do_not_mint_advice(peer):
    run = begin(peer)
    log = sync_tasks.listing(peer.home, "log", 0)["items"][0]
    keep(peer.home, log)
    with offline(peer):
        assert next_page(peer.home)["recommendation"] is None
    finish(peer, run)
    item = next_page(peer.home)["items"][0]
    with offline(peer):
        for key in ("warning", "remaining", "verified"):
            row = deepcopy(item)
            row["analysis"][key] = dict(warning="OUTPUT_CHANGED", remaining=None, verified=True)[
                key
            ]
            assert sync_batch.recommend([row]) == ([], None)
        clipped = deepcopy(item)
        clipped["analysis"]["remaining"] = 40 * wire.CHUNK
        assert sync_batch.recommend([clipped])[1]["bytes"] == 16 * wire.CHUNK
        checkpoint = sync_tasks.listing(peer.home, "checkpoint", 0)["items"][0]
        checkpoint.update(bytes=object_reader.LIMIT, saved=True)
        assert sync_batch.recommend([checkpoint])[1]["bytes"] == 16 * object_reader.RANGE
        with pytest.raises(Problem, match="PROJECT_CHANGED"):
            sync_tasks.listing(peer.home, "next", 0, run, project_scope="a" * 64)
