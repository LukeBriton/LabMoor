"""A raw artifact replica cannot stand in for a verified analysis cursor."""

from unittest.mock import patch

import pytest
from test_agent_live import denied, share
from test_research_control import peer as peer
from test_research_download import Output, checkpoint_bytes
from test_research_reading import advance, begin, finish, start
from test_workbench_http import action, auth, call, live

from labmoor import state, transport
from labmoor.private import Problem, encode, write
from labmoor.research import checkpoint_claim, control, object_reader, verification, views
from labmoor.research import protocol as wire
from labmoor.snapshot import policy


def replica(peer, data=b'{"loss":0.5}', *, run=None):
    if run is None:
        peer.payloads["metrics.json"] = data
        run = begin(peer)
        finish(peer, run)
    output = Output(peer, kind="artifact", existing_run=run)
    output.payload = peer.payloads[output.name] = data
    with patch.object(transport, "_run", side_effect=output.read):
        step = output.open()
        while step["ticket"]:
            step = advance(output.app, step)
        assert step["outcome"] == "VERIFIED"
    assert output.target.read_bytes() == data
    return output


def test_approved_text_read_after_raw_export_is_independent(peer):
    x = replica(peer)
    before = list(peer.commands)
    with live(peer.home) as app:
        key = auth(app)
        listing = action(app, key, "sync-list", mode="verified", page=0, run=x.run)
        (item,) = listing["items"]
        assert item["verified"] and not item["saved_copy"] and not item["can_download"]
        assert item["can_read"] and item["can_collect"] and item["pending"] == 0
        detail = action(app, key, "detail", run=x.run)
        assert detail["metrics"] is None
        assert next(f for f in detail["files"] if f["key"] == x.key)["can_collect"]
        check = action(app, key, "verify", run=x.run)
        assert check["totals"]["remaining"] == 3 and check["downloads"]["verified"] == 1
        scope = share(peer.home, [x.run], request=True)
        denied(peer.home, scope, "request_sync", "SYNC_UNAVAILABLE", run=1, object=3)
        review = action(
            app, key, "review", operation="collect", params=dict(run=x.run, names=[x.name])
        )
        assert review["actions"] == ["hello", "read"] and review["names"] == [x.name]
        invalid = dict(action="pull", args=dict(ticket="0" * 64))
        assert call(app, body=invalid, bearer=key)[0] == 400
        assert peer.commands == before
        ticket = action(app, key, "approve", id=review["id"], digest=review["digest"])["window"]
        assert peer.commands == before
        done = action(app, key, "pull", ticket=ticket["ticket"])
        assert done["outcome"] == "VERIFIED" and done["bytes"] == len(x.payload)
        assert peer.commands[len(before) :] == ["hello", "read"]
        assert action(app, key, "detail", run=x.run)["metrics"]["values"]["loss"] == 0.5
        final = action(app, key, "sync-list", mode="verified", page=0, run=x.run)
        assert final["totals"] == listing["totals"]
        (copied,) = final["items"]
        assert copied["saved_copy"] and copied["download"] == item["download"]
        assert not copied["can_read"] and not copied["can_collect"]
        assert x.target.read_bytes() == x.payload
        assert action(app, key, "verify", run=x.run)["totals"]["remaining"] == 2


def test_two_independent_verified_copies_can_match_a_checkpoint(peer):
    content = checkpoint_bytes(8192)
    claim = {"epoch.pt": dict(bytes=len(content), sha256=policy.hash_bytes(content))}
    raw = encode({checkpoint_claim.FIELD: claim, "loss": 0.5})
    peer.payloads["metrics.json"] = raw
    checkpoint = Output(peer, size=len(content))
    with patch.object(transport, "_run", side_effect=checkpoint.read):
        assert advance(checkpoint.app, checkpoint.open())["outcome"] == "VERIFIED"
    x = replica(peer, raw, run=checkpoint.run)
    assert not checkpoint.app.handle("download-check", checkpoint.args)["metrics_matched"]
    assert x.row("artifact")["can_collect"]
    assert not checkpoint.row()["can_read"] and not checkpoint.row()["can_collect"]
    advance(x.app, start(x.app, x.run, "collect", [x.name]))
    assert checkpoint.app.handle("download-check", checkpoint.args)["metrics_matched"]
    assert verification.verify(peer.home, x.run)["ok"]


def test_only_the_text_cursor_drives_paused_analysis_reads(peer):
    x = replica(peer, b'{"loss":0.5}' + b" " * (wire.CHUNK + 5))
    step = advance(x.app, start(x.app, x.run, "collect", [x.name]))
    assert step["bytes"] == wire.CHUNK and step["ticket"]
    assert x.app.handle("stop", dict(ticket=step["ticket"]))["outcome"] == "STOPPED"
    item = x.row("artifact")
    assert item["verified"] and item["pending"] == 0 and item["can_collect"]
    assert not item["saved_copy"] and views.detail(peer.home, x.run)["metrics"] is None
    last = advance(x.app, start(x.app, x.run, "collect", [x.name]))
    assert last["bytes"] == 17 and last["outcome"] == "VERIFIED"
    assert x.row("artifact")["saved_copy"] and x.target.read_bytes() == x.payload


@pytest.mark.parametrize("change", ["grow", "shrink", "same"])
def test_changed_text_cannot_reuse_the_verified_raw_copy(peer, change):
    x = replica(peer)
    peer.payloads[x.name] = {
        "grow": x.payload + b" ",
        "shrink": x.payload[:-1],
        "same": b'{"loss":0.7}',
    }[change]
    with pytest.raises(Problem, match="OUTPUT_CHANGED"):
        advance(x.app, start(x.app, x.run, "collect", [x.name]))
    assert not control.existing(peer.home, x.run)[1]["copies"]
    assert views.detail(peer.home, x.run)["metrics"] is None
    assert x.target.read_bytes() == x.payload
    assert x.app.handle("download-check", x.args)["verified"]


def test_local_raw_copy_drift_never_publishes_metrics(peer):
    x = replica(peer)
    x.target.write_bytes(b'{"loss":0.7}')
    with patch.object(transport, "_run", side_effect=AssertionError):
        with pytest.raises(Problem, match="LOCAL_OBJECT_CHANGED"):
            x.app.handle("download-check", x.args)
        assert views.detail(peer.home, x.run)["metrics"] is None
        report = verification.verify(peer.home, x.run)
        assert not report["ok"] and "OBJECT_EVIDENCE" in report["issues"]
    assert advance(x.app, start(x.app, x.run, "collect", [x.name]))["outcome"] == "VERIFIED"
    assert views.detail(peer.home, x.run)["metrics"]["values"]["loss"] == 0.5
    assert x.target.read_bytes() == b'{"loss":0.7}'
    assert "OBJECT_EVIDENCE" in verification.verify(peer.home, x.run)["issues"]


def test_raw_replica_never_bypasses_original_host_check(peer):
    x = replica(peer)
    write(state.record_path(peer.home, peer.host, "unverified"), {"version": 1})
    with patch.object(transport, "_run", side_effect=AssertionError):
        row = x.row("artifact")
        assert row["verified"] and row["recovery_error"] == "IDENTITY_UNVERIFIED"
        assert not row["can_read"] and not row["can_collect"]
        with pytest.raises(Problem, match="IDENTITY_UNVERIFIED"):
            start(x.app, x.run, "collect", [x.name])


def test_partial_raw_replica_only_counts_verified_ranges(peer, monkeypatch):
    monkeypatch.setattr(object_reader, "RANGE", 8)
    x = Output(peer, kind="artifact")
    with patch.object(transport, "_run", side_effect=x.read):
        step = advance(x.app, x.open())
        x.app.handle("stop", dict(ticket=step["ticket"]))
    row = x.row("artifact")
    assert row["state"] == "PARTIAL" and row["verified_bytes"] == 8 and row["pending"] == 4
    assert row["can_collect"] and row["can_download"]
    assert advance(x.app, start(x.app, x.run, "collect", [x.name]))["bytes"] == 12
    after = x.row("artifact")
    assert after["saved_copy"] and after["verified_bytes"] == 12 and after["pending"] == 0
    assert after["download"]["offset"] == 8 and not after["can_collect"]
    assert not x.target.exists() and verification.verify(peer.home)["downloads"]["partial"] == 1
