"""Simulate only the SSH process. Keep real approvals, files, grants, cursors and audit."""

from types import SimpleNamespace
from unittest.mock import patch

import pytest
from test_research_control import peer as peer
from test_research_reading import advance, begin, finish

from labmoor import state, transport
from labmoor.private import Problem, decode, digest, encode
from labmoor.research import (
    access,
    actions,
    connections,
    control,
    object_files,
    object_ledger,
    object_reader,
    object_wire,
    records,
    sync_tasks,
    verification,
    views,
)
from labmoor.snapshot import policy
from labmoor.workbench.service import Service


def checkpoint_bytes(size):
    return (bytes(range(256)) * ((size + 255) // 256))[:size]


class Output:
    def __init__(self, peer, kind="checkpoint", size=2 * 4096 + 11, *, existing_run=None):
        self.peer = peer
        self.app = Service(peer.home)
        self.home = peer.home
        self.run = begin(peer) if existing_run is None else existing_run
        self.payload = checkpoint_bytes(size) if kind == "checkpoint" else b'{"loss":0.5}'
        self.name = "epoch.pt" if kind == "checkpoint" else "metrics.json"
        peer.payloads[self.name] = self.payload
        if existing_run is None:
            finish(peer, self.run)
        self.key = self.row(kind)["key"]
        self.args = dict(run=self.run, key=self.key)
        self.target = object_files.destination(peer.home, self.key)
        self.calls = []
        self.mode = None
        self.source = digest("original")

    def row(self, kind="checkpoint"):
        return sync_tasks.listing(self.home, kind, 0, self.run)["items"][0]

    def open(self):
        preview = self.app.handle("review", dict(operation="download", params=self.args))
        assert preview["actions"] == ["download"] and preview["names"] == [self.name]
        assert preview["download"]["size"] == len(self.payload)
        assert preview["window"]["rounds"] <= 16 and preview["window"]["seconds"] == 180
        assert preview["download"]["protocol"] == "object-1"
        self.proposal = {key: preview[key] for key in ("id", "digest")}
        return self.app.handle("approve", self.proposal)["window"]

    def read(self, argv, payload, timeout, *, request_limit, object_limit):
        assert argv[-1] == object_wire.command() and "StrictHostKeyChecking=yes" in argv
        req = decode(payload)
        object_reader.validate(req)
        assert req["object"]["name"] == self.name
        assert req["length"] + object_reader.HEADER == object_limit
        self.calls.append(req)
        offset = req["offset"]
        data = self.payload[offset : offset + req["length"]]
        checksum = policy.hash_bytes(data)
        header = dict(version="object-1", source=self.source, request=digest(req), sha256=checksum)
        raw = encode(header) + b"\n" + data
        err = b""
        code = 0
        result = "OK"
        if self.mode == "short":
            raw = raw[:-1]
        elif self.mode == "corrupt":
            raw = raw[:-1] + b"!"
        elif self.mode == "interrupt":
            code, result, raw = None, "SSH_TIMEOUT", raw[:15]
        elif self.mode == "stderr":
            result, err = "UNEXPECTED_STDERR", b"warning"
        elif self.mode == "quarantine":
            code, result, err, raw = (
                255,
                "SSH_TRUST_AUTH_OR_CONNECTION_FAILED",
                b"host key verification failed",
                b"",
            )
        elif self.mode == "same-size":
            raw = (
                encode(dict(header, sha256=policy.hash_bytes(b"x" * len(data))))
                + b"\n"
                + b"x" * len(data)
            )
        elif self.mode == "revoke":
            access.revoke(self.home, self.app.reader.current.grant)
        elif self.mode == "conflict":
            self.target.parent.mkdir(parents=True)
            self.target.write_bytes(b"keep")
        return SimpleNamespace(pid=97), transport.Capture(raw, err, code, result, sent=True)


@pytest.fixture
def binary(peer, monkeypatch):
    monkeypatch.setattr(object_reader, "RANGE", 4096)
    obj = Output(peer)
    with patch.object(transport, "_run", side_effect=obj.read):
        yield obj


def test_one_use_ticket_pause_restart_exact_grant_and_export(binary):
    x = binary
    app = x.app
    assert x.row()["can_download"] and not x.row()["can_read"]
    initial = x.open()
    assert not x.calls
    with pytest.raises(Problem, match="APPROVAL|REVIEW"):
        app.handle("approve", x.proposal)
    grant = app.reader.current.grant
    with pytest.raises(Problem, match="APPROVAL_MISMATCH"):
        control.recover(x.home, x.run, "read", grant, names=["stdout"])
    first = advance(app, initial)
    assert first["offset"] == 4096 and first["completed"] == 1
    with pytest.raises(Problem, match="SERIES_CLOSED"):
        advance(app, initial)
    end = app.handle("stop", dict(ticket=first["ticket"]))
    assert not end["ticket"] and end["outcome"] == "STOPPED"
    assert not x.target.exists() and len(x.calls) == 1
    with records.transaction(x.home) as db:
        assert db.execute("SELECT revoked FROM research_grants WHERE id=?", (grant,)).fetchone()[0]
    app.reader.close()
    x.app = Service(x.home)
    row = x.row()
    assert row["verified_bytes"] == 4096 and row["pending"] == 4107
    assert row["download"]["action"] == "PAUSED" and row["state"] == "PARTIAL"
    assert not x.app.handle("download-check", x.args)["verified"]
    current = x.open()
    assert current["offset"] == 4096 and current["rounds"] == 2
    second = advance(x.app, current)
    final = advance(x.app, second)
    assert final["outcome"] == "VERIFIED" and final["bytes"] == 4107
    assert [req["offset"] for req in x.calls] == [0, 4096, 8192]
    assert [req["source"] for req in x.calls] == [None, x.source, x.source]
    assert x.target.read_bytes() == x.payload
    assert x.row()["verified"] and not x.row()["can_download"]
    assert views.detail(x.home, x.run)["sync"]["verified"] == 1
    assert x.app.handle("download-check", x.args)["sha256"] == policy.hash_bytes(x.payload)
    assert connections.inspect(x.home)["nodes"][0]["state"] == "OK"
    assert verification.verify(x.home)["ok"]
    with pytest.raises(Problem, match="ALREADY_VERIFIED"):
        x.open()
    x.target.write_bytes(b"changed")
    with pytest.raises(Problem, match="LOCAL_OBJECT_CHANGED"):
        x.app.handle("download-check", x.args)
    assert "OBJECT_EVIDENCE" in verification.verify(x.home)["issues"]


@pytest.mark.parametrize(
    ("mode", "error"),
    [
        ("short", "OBJECT_LENGTH"),
        ("corrupt", "OBJECT_CHECKSUM"),
        ("interrupt", "SSH_TIMEOUT"),
        ("stderr", "UNEXPECTED_STDERR"),
        ("quarantine", "SSH_TRUST_AUTH_OR_CONNECTION_FAILED"),
        ("revoke", "NOT_AUTHORIZED"),
    ],
)
def test_failure_stops_without_publication_or_repeat(binary, mode, error):
    x = binary
    ticket = x.open()
    x.mode = mode
    with pytest.raises(Problem, match=error):
        advance(x.app, ticket)
    row = x.row()
    assert row["offset"] == 0 and row["last_error"] == error and len(x.calls) == 1
    assert not x.target.exists() and x.app.reader.current is None
    assert state.record_path(x.home, x.peer.host, "unverified").exists() == (mode == "quarantine")
    with pytest.raises(Problem, match="SERIES_CLOSED"):
        advance(x.app, ticket)
    assert len(x.calls) == 1


@pytest.mark.parametrize(
    "action", ["damaged", "evidence", "history", "drift", "timeout", "close", "revoked", "expired"]
)
def test_resume_is_not_automatic_and_damaged_prefix_never_connects(binary, action):
    x = binary
    first = advance(x.app, x.open())
    if action == "revoked":
        access.revoke(x.home, x.app.reader.current.grant)
        with pytest.raises(Problem, match="NOT_AUTHORIZED"):
            advance(x.app, first)
    elif action == "expired":
        x.app.reader.current.deadline = 0
        x.app.reader.expire()
        with pytest.raises(Problem, match="SERIES_CLOSED"):
            advance(x.app, first)
    elif action in ("drift", "timeout"):
        if action == "drift":
            x.source = digest("changed")
        else:
            x.mode = "interrupt"
        with pytest.raises(Problem, match="OBJECT_SOURCE_CHANGED|SSH_TIMEOUT"):
            advance(x.app, first)
        assert x.row()["offset"] == 4096 and len(x.calls) == 2
        if action == "timeout":
            x.mode = None
            fresh = x.open()
            assert advance(x.app, fresh)["offset"] == 8192
            assert x.calls[-1]["offset"] == 4096
            x.app.reader.close()
        return
    else:
        x.app.reader.close()
        x.app = Service(x.home)
        if action == "history":
            with records.transaction(x.home) as db:
                db.execute("DELETE FROM research_objects_v1")
            assert not sync_tasks.listing(x.home, "all", 0)["available"]
            with pytest.raises(Problem, match="OBJECT_HISTORY"):
                x.open()
        elif action != "close":
            suffix = "*.bin" if action == "damaged" else "*.json"
            path = next((x.home / "transport" / "objects").glob(suffix))
            path.write_bytes(b"damaged")
            with pytest.raises(Problem):
                advance(x.app, x.open())
            assert "OBJECT_EVIDENCE" in verification.verify(x.home)["issues"]
        else:
            assert x.row()["download"]["action"] == "PAUSED"
    assert len(x.calls) == 1 and not x.target.exists()


def test_destination_conflict_does_not_overwrite_and_local_finish(binary):
    x = binary
    a = advance(x.app, x.open())
    b = advance(x.app, a)
    x.mode = "conflict"
    with pytest.raises(Problem, match="DESTINATION_CONFLICT"):
        advance(x.app, b)
    assert x.target.read_bytes() == b"keep" and x.row()["can_finalize"]
    with pytest.raises(Problem, match="DESTINATION_CONFLICT"):
        x.app.handle("download-finalize", x.args)
    x.target.rename(x.target.with_name("retained"))
    result = x.app.handle("download-finalize", x.args)
    assert result["verified"] and x.target.read_bytes() == x.payload
    assert len(x.calls) == 3


def test_bad_selection_and_secret_paths_fail_before_connection(binary):
    x = binary
    for change in (
        dict(key="../private"),
        dict(key=digest("missing")),
        dict(path="outside"),
        dict(offset=1),
        dict(source=digest("fake")),
    ):
        with pytest.raises(Problem):
            actions.preview(x.home, "download", dict(x.args, **change))
    x.target.parent.mkdir(parents=True)
    x.target.write_bytes(b"do not touch")
    with pytest.raises(Problem, match="DESTINATION_CONFLICT"):
        x.open()
    assert x.target.read_bytes() == b"do not touch" and not x.calls


@pytest.mark.parametrize("mode", [None, "same-size"])
def test_artifact_uses_original_digest_in_addition_to_range(peer, mode):
    x = Output(peer, kind="artifact")
    x.mode = mode
    with patch.object(transport, "_run", side_effect=x.read):
        if mode:
            with pytest.raises(Problem, match="OBJECT_CHECKSUM"):
                advance(x.app, x.open())
            assert not x.target.exists()
        else:
            assert advance(x.app, x.open())["outcome"] == "VERIFIED"
            assert x.target.read_bytes() == x.payload


def test_limit_requires_new_decision(peer, monkeypatch):
    monkeypatch.setattr(object_reader, "RANGE", 16)
    x = Output(peer, size=259)
    with patch.object(transport, "_run", side_effect=x.read):
        step = x.open()
        while step["ticket"]:
            step = advance(x.app, step)
        assert step["outcome"] == "LIMIT" and len(x.calls) == 16 and not x.target.exists()
        with records.transaction(x.home) as db:
            assert object_ledger.load(db, x.run, x.key).offset == 256
        assert advance(x.app, x.open())["outcome"] == "VERIFIED"
        assert len(x.calls) == 17 and x.target.read_bytes() == x.payload


def test_wire_transport_requires_the_new_recording():
    with pytest.raises(Problem, match="RESEARCH_EVIDENCE_REQUIRED"):
        transport.bounded(["unused"], b"", object_limit=1)


@pytest.mark.parametrize("stage", ["before", "after", "replacement"])
def test_publication_recovery_never_adopts_an_unrelated_final(binary, stage):
    x = binary
    first = advance(x.app, x.open())
    second = advance(x.app, first)
    release = object_files.release

    def crash(*args):
        if stage != "before":
            release(*args)
        raise OSError("controller interrupted")

    with patch.object(object_files, "release", side_effect=crash), pytest.raises(OSError):
        advance(x.app, second)
    app = Service(x.home)
    assert x.row()["can_finalize"]
    assert len(x.calls) == 3
    if stage == "replacement":
        x.target.rename(x.target.with_name("original"))
        x.target.write_bytes(x.payload)
        with pytest.raises(Problem, match="DESTINATION_CONFLICT"):
            app.handle("download-finalize", x.args)
    else:
        result = app.handle("download-finalize", x.args)
        assert result["verified"] and result["sha256"] == policy.hash_bytes(x.payload)
        assert x.target.read_bytes() == x.payload and not list(x.target.parent.glob("*.partial"))
        assert verification.verify(x.home)["ok"]
    assert len(x.calls) == 3


def test_assembly_write_failure_retains_only_checked_ranges(binary):
    x = binary
    first = advance(x.app, x.open())
    second = advance(x.app, first)
    check = object_files.verify

    def fault(path, *args):
        if path.name.endswith(".partial"):
            raise OSError("injected volume failure")
        check(path, *args)

    with patch.object(object_files, "verify", side_effect=fault), pytest.raises(OSError):
        advance(x.app, second)
    assert not x.target.exists() and not list(x.target.parent.glob("*.partial"))
    assert Service(x.home).handle("download-finalize", x.args)["verified"]
    assert x.target.read_bytes() == x.payload and len(x.calls) == 3


@pytest.mark.parametrize("portion", ["decision", "grant", "call", "audit"])
def test_download_has_independent_authority_evidence_on_resume(binary, portion):
    x = binary
    step = x.open()
    grant = x.app.reader.current.grant
    advance(x.app, step)
    x.app.reader.close()
    statements = {
        "decision": ("DELETE FROM research_decisions WHERE id=?", x.proposal["id"]),
        "grant": ("UPDATE research_grants SET body=? WHERE id=?", (b"{}", grant)),
        "call": ("DELETE FROM research_calls WHERE grant_id=?", grant),
        "audit": ("DELETE FROM audit WHERE operation='research-authority' AND subject=?", grant),
    }
    with records.transaction(x.home) as db:
        statement, arg = statements[portion]
        db.execute(statement, arg if isinstance(arg, tuple) else (arg,))
    assert "OBJECT_EVIDENCE" in verification.verify(x.home)["issues"]
    x.app = Service(x.home)
    with pytest.raises(Problem):
        advance(x.app, x.open())
    assert len(x.calls) == 1 and not x.target.exists()
