"""Local object review with real SQLite, approvals and evidence. Only the peer is simulated."""

import os
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from test_research_checkpoint_claim import fixture, metrics
from test_research_control import peer as peer
from test_research_download import Output
from test_research_download import binary as binary
from test_research_reading import advance

from labmoor import state, transport
from labmoor.private import Problem, digest, encode, write
from labmoor.research import (
    access,
    checkpoint_claim,
    measurement,
    object_audit,
    object_files,
    object_health,
    object_ledger,
    object_reader,
    object_transfer,
    offline,
    records,
)
from labmoor.research import protocol as wire
from labmoor.snapshot import policy


def health(x):
    # No first-use setup, authorization, verification write, assembly or transport.
    with (
        patch.object(access, "writer", side_effect=AssertionError),
        patch.object(records, "transaction", side_effect=AssertionError),
        patch.object(transport, "_run", side_effect=AssertionError),
        patch.object(object_transfer, "publish", side_effect=AssertionError),
    ):
        return object_health.inspect(x.home, **x.args)


def download(x):
    with patch.object(transport, "_run", side_effect=x.read):
        step = x.open()
        while step["ticket"]:
            step = advance(x.app, step)
        assert step["outcome"] == "VERIFIED"


def trace(x):
    with offline.view(x.home) as db:
        return object_ledger.load(db, x.run, x.key)


def files(x):
    return {
        p.relative_to(x.home): policy.identity(p.stat()) for p in x.home.rglob("*") if p.is_file()
    }


def test_real_cursors_review_only_and_single_pass(binary):
    x = binary
    size = len(x.payload)
    initial = dict(
        format="object-health-1",
        run=x.run,
        attempt=x.row()["attempt"],
        key=x.key,
        kind="checkpoint",
        bytes=size,
        offset=0,
        remaining=size,
        ranges=0,
        transfer="INDEXED",
        claim="PENDING",
        next="REVIEW_DOWNLOAD",
        error=None,
        range_error=None,
        source_error=None,
        sha256=None,
        required_bytes=2 * size + 64 * 1024**2,
        shortfall_bytes=0,
    )
    before = files(x)
    assert health(x) == initial
    assert files(x) == before and not x.calls
    first = advance(x.app, x.open())
    x.app.handle("stop", dict(ticket=first["ticket"]))
    before = files(x)
    assert health(x) == dict(
        initial,
        transfer="PARTIAL",
        offset=4096,
        remaining=size - 4096,
        ranges=1,
        required_bytes=initial["required_bytes"] - 4096,
    )
    assert files(x) == before and not x.target.exists() and len(x.calls) == 1
    download(x)
    before = files(x)
    with (
        patch.object(object_files, "block", wraps=object_files.block) as blocks,
        patch.object(object_files, "verify", wraps=object_files.verify) as final,
        patch.object(object_audit, "authorized", wraps=object_audit.authorized) as authority,
        patch.object(object_files, "space", side_effect=AssertionError),
    ):
        done = health(x)
    assert done == dict(
        initial,
        transfer="VERIFIED",
        offset=size,
        remaining=0,
        ranges=3,
        next="REVIEW_METRICS",
        required_bytes=None,
        shortfall_bytes=None,
        sha256=policy.hash_bytes(x.payload),
    )
    assert files(x) == before and len(x.calls) == 3
    assert [c.args[1]["request"]["offset"] for c in blocks.call_args_list] == [0, 4096, 8192]
    assert final.call_count == 1 and authority.call_count == 3
    assert not any(value in str(done) for value in (x.name, str(x.home), x.peer.host.address))


@pytest.mark.parametrize("free", [0, 1, 500])
def test_space_is_exact_and_shared_with_original_gate(binary, free):
    x = binary
    advance(x.app, x.open())
    x.app.reader.close()
    required = 2 * len(x.payload) - 4096 + 64 * 1024**2
    with patch.object(
        object_files.shutil, "disk_usage", return_value=SimpleNamespace(free=required - free)
    ):
        report = health(x)
        assert report["required_bytes"] == required and report["shortfall_bytes"] == free
        assert report["transfer"] == "PARTIAL"
        if free:
            assert report["error"] == "LOCAL_STORAGE_LOW" and report["next"] == "CHECK"
            with pytest.raises(Problem, match="LOCAL_STORAGE_LOW"):
                object_files.available(x.home, x.key, len(x.payload), 4096)
        else:
            assert report["error"] is None and report["next"] == "REVIEW_DOWNLOAD"
            object_files.available(x.home, x.key, len(x.payload), 4096)
    assert not x.target.exists()


@pytest.mark.parametrize("mode", ["changed", "interrupt", "quarantine"])
def test_last_failure_and_current_local_copy_are_separate(binary, mode):
    x = binary
    step = advance(x.app, x.open())
    if mode == "changed":
        x.source = digest("new source")
        expected = ("OBJECT_SOURCE_CHANGED", "CHECK")
    elif mode == "quarantine":
        x.mode = mode
        expected = ("SSH_TRUST_AUTH_OR_CONNECTION_FAILED", "REVIEW_IDENTITY")
    else:
        x.mode = mode
        expected = ("SSH_TIMEOUT", "REVIEW_DOWNLOAD")
    with pytest.raises(Problem, match=expected[0]):
        advance(x.app, step)
    report = health(x)
    assert (report["source_error"], report["next"]) == expected
    assert report["error"] == ("IDENTITY_UNVERIFIED" if mode == "quarantine" else None)
    assert report["transfer"] == "PARTIAL" and report["range_error"] is None
    assert report["offset"] == 4096 and report["sha256"] is None and len(x.calls) == 2


@pytest.mark.parametrize("stage", ["received", "staged", "moved"])
def test_full_bytes_can_be_checked_offline_on_either_side_of_publication(binary, stage):
    x = binary
    release = object_files.release

    def interrupt(*args, **kwargs):
        if stage == "moved":
            release(*args, **kwargs)
        raise OSError("synthetic interruption")

    method = "assemble" if stage == "received" else "release"
    with patch.object(object_files, method, side_effect=interrupt), pytest.raises(OSError):
        download(x)
    write(state.record_path(x.home, x.peer.host, "unverified"), {"version": 1})
    before = files(x)
    report = health(x)
    assert report["transfer"] == ("RECEIVED" if stage == "received" else "SEALED")
    assert report["next"] == "REVIEW_FINALIZE" and report["error"] is None
    assert report["required_bytes"] == (
        len(x.payload) + 64 * 1024**2 if stage == "received" else None
    )
    assert report["source_error"] == "LOCAL_ERROR" and report["sha256"] == policy.hash_bytes(
        x.payload
    )
    assert report["remaining"] == 0 and len(x.calls) == 3 and files(x) == before
    assert x.target.exists() == (stage == "moved")
    assert x.app.handle("download-finalize", x.args)["verified"]
    report = health(x)
    assert report["transfer"] == "VERIFIED" and report["next"] == "REVIEW_IDENTITY"
    assert report["error"] == "IDENTITY_UNVERIFIED" and len(x.calls) == 3


@pytest.mark.parametrize("case", ["match", "absent", "invalid", "size", "sha", "corrupt"])
def test_late_text_claim_cannot_change_verified_raw_history(peer, case):
    if case in ("match", "corrupt"):
        x = fixture(peer)
    elif case == "sha":
        x = fixture(peer, checksum="f" * 64)
    elif case == "size":
        x = fixture(peer, size=8000)
    else:
        table = {"epoch.pt": {"private_value": "never echo this"}} if case == "invalid" else {}
        peer.payloads["metrics.json"] = encode({checkpoint_claim.FIELD: table})
        x = Output(peer)
    download(x)
    original = health(x)
    assert original["claim"] == "PENDING" and original["next"] == "REVIEW_METRICS"
    metrics(x)
    if case == "corrupt":
        with records.transaction(x.home) as db:
            db.execute(
                "DELETE FROM research_segments WHERE run=? AND name='metrics.json'", (x.run,)
            )
    expected = {
        "match": ("MATCH", None),
        "absent": ("ABSENT", None),
        "invalid": ("INVALID", "CHECKPOINT_DECLARATION"),
        "size": ("MISMATCH", "CHECKPOINT_MISMATCH"),
        "sha": ("MISMATCH", "CHECKPOINT_MISMATCH"),
        "corrupt": ("INVALID", "CURSOR_CORRUPT"),
    }
    claim, error = expected[case]
    before = files(x)
    assert health(x) == dict(original, claim=claim, error=error, next="CHECK" if error else "NONE")
    assert files(x) == before and x.row()["verified"] and x.target.read_bytes() == x.payload


def test_verified_metadata_without_object_is_pending_until_all_ranges_are_known(peer):
    x = fixture(peer)
    metrics(x)
    before = health(x)
    assert before["claim"] == "PENDING" and before["next"] == "REVIEW_DOWNLOAD"
    x.mode = "same-size"
    with pytest.raises(Problem, match="CHECKPOINT_MISMATCH"):
        download(x)
    report = health(x)
    assert report["transfer"] == "RECEIVED" and report["claim"] == "MISMATCH"
    assert report["next"] == "CHECK" and report["sha256"] == policy.hash_bytes(
        b"x" * len(x.payload)
    )
    assert report["error"] == report["source_error"] == "CHECKPOINT_MISMATCH"
    assert not x.target.exists()


def test_wrong_size_claim_blocks_review_before_the_first_byte(peer):
    x = fixture(peer, size=8000)
    metrics(x)
    report = health(x)
    assert report["claim"] == "MISMATCH" and report["error"] == "CHECKPOINT_MISMATCH"
    assert report["next"] == "CHECK" and report["transfer"] == "INDEXED"
    assert not x.calls and report["sha256"] is None


@pytest.mark.parametrize("mode", ["normal", "same-size", "text-first"])
def test_artifact_is_bound_to_its_original_digest_and_independent_cursor(peer, mode):
    x = Output(peer, kind="artifact")
    if mode == "same-size":
        x.mode = mode
        with pytest.raises(Problem, match="OBJECT_CHECKSUM"):
            download(x)
        report = health(x)
        assert report["transfer"] == "DAMAGED" and report["next"] == "CHECK"
        assert report["error"] == report["source_error"] == "OBJECT_CHECKSUM"
        assert report["sha256"] is None and report["range_error"] is None
    elif mode == "text-first":
        metrics(x)
        report = health(x)
        assert report["transfer"] == "INDEXED" and report["next"] == "NONE"
        assert report["offset"] == 0 and report["sha256"] is report["required_bytes"] is None
    else:
        download(x)
        report = health(x)
        assert report["transfer"] == "VERIFIED" and report["next"] == "NONE"
        assert report["sha256"] == policy.hash_bytes(x.payload)
    assert report["claim"] == "NOT_APPLICABLE"


@pytest.mark.parametrize("loss", ["body", "frame", "grant", "call", "decision", "audit"])
def test_range_authorization_and_files_are_checked_even_after_publication(binary, loss):
    x = binary
    step = advance(x.app, x.open())
    x.app.handle("stop", dict(ticket=step["ticket"]))
    download(x)
    second = trace(x).parts[1]
    if loss in ("body", "frame"):
        body, frame = object_files.evidence(x.home, second["call"])
        if loss == "body":
            body.write_bytes(body.read_bytes()[:-1] + b"x")
        else:
            frame.unlink()
    else:
        with records.transaction(x.home) as db:
            grant = db.execute(
                "SELECT grant_id FROM research_calls WHERE id=?", (second["id"],)
            ).fetchone()[0]
            sql, arg = {
                "grant": ("UPDATE research_grants SET body=X'7b7d' WHERE id=?", grant),
                "call": ("DELETE FROM research_calls WHERE id=?", second["id"]),
                "decision": ("DELETE FROM research_decisions WHERE id=?", x.proposal["id"]),
                "audit": (
                    "DELETE FROM audit WHERE operation='research-authority' AND subject=?",
                    grant,
                ),
            }[loss]
            db.execute(sql, (arg,))
    report = health(x)
    assert report["transfer"] == "DAMAGED" and report["range_error"] == 2
    assert report["error"] == (
        "OBJECT_EVIDENCE_CHANGED" if loss in ("body", "frame") else "OBJECT_AUTHORITY"
    )
    assert report["sha256"] is None and report["next"] == "CHECK"
    assert report["ranges"] == 3 and report["remaining"] == 0 and x.target.read_bytes() == x.payload


@pytest.mark.parametrize("damage", ["changed", "missing", "replacement", "hardlink"])
def test_final_identity_and_bytes_are_independent_of_the_raw_ranges(binary, damage):
    x = binary
    download(x)
    if damage == "changed":
        info = x.target.stat()
        x.target.write_bytes(b"!" * len(x.payload))
        os.utime(x.target, ns=(info.st_atime_ns, info.st_mtime_ns))
    elif damage == "missing":
        x.target.unlink()
    elif damage == "replacement":
        x.target.rename(x.target.with_name("original"))
        x.target.write_bytes(x.payload)
    else:
        os.link(x.target, x.target.with_name("alias"))
    before = files(x)
    report = health(x)
    assert report["transfer"] == "DAMAGED" and report["range_error"] is None
    assert report["error"] == ("UNSAFE_PATH" if damage == "hardlink" else "LOCAL_OBJECT_CHANGED")
    assert report["next"] == "CHECK" and report["sha256"] is None and files(x) == before


def test_destination_conflict_does_not_hide_verified_unassembled_ranges(binary):
    x = binary
    step = advance(x.app, x.open())
    step = advance(x.app, step)
    x.mode = "conflict"
    with pytest.raises(Problem, match="DESTINATION_CONFLICT"):
        advance(x.app, step)
    report = health(x)
    assert report["transfer"] == "RECEIVED" and report["sha256"] == policy.hash_bytes(x.payload)
    assert report["error"] == report["source_error"] == "DESTINATION_CONFLICT"
    assert report["next"] == "CHECK" and x.target.read_bytes() == b"keep"
    x.target.rename(x.target.with_name("kept"))
    assert health(x)["next"] == "REVIEW_FINALIZE" and not x.target.exists()


def test_concurrent_commit_does_not_wait_for_stream_or_return_a_stale_review(binary):
    x = binary
    advance(x.app, x.open())
    x.app.reader.close()
    block = object_files.block
    other_writer = records.transaction
    changed = []

    def commit_while_reading(home, part):
        data = block(home, part)
        with other_writer(home) as db:
            current = object_ledger.load(db, x.run, x.key)
            object_ledger.save(db, current, "FAILED", {"error": "OBJECT_SOURCE_CHANGED"})
            changed.append(current.prior)
        return data

    with (
        patch.object(object_files, "block", side_effect=commit_while_reading),
        pytest.raises(Problem, match="OBJECT_CHANGED"),
    ):
        health(x)
    assert changed == [trace(x).prior] and health(x)["next"] == "CHECK"


def test_earlier_range_disappearing_while_hashing_the_final_is_not_verified(binary):
    x = binary
    download(x)
    first, _ = object_files.evidence(x.home, trace(x).parts[0]["call"])
    verify = object_files.verify

    def remove_first(*args):
        verify(*args)
        first.unlink()

    with patch.object(object_files, "verify", side_effect=remove_first):
        report = health(x)
    assert report["transfer"] == "DAMAGED" and report["range_error"] == 1
    assert report["error"] == "OBJECT_EVIDENCE_CHANGED" and report["sha256"] is None


@pytest.mark.parametrize("stage", ["missing", "replacement", "duplicate"])
def test_interrupted_seal_requires_the_exact_original_file(binary, stage):
    x = binary
    release = object_files.release

    def interrupt(*args):
        if stage == "replacement":
            release(*args)
        raise OSError("interrupted")

    with patch.object(object_files, "release", side_effect=interrupt), pytest.raises(OSError):
        download(x)
    if stage == "missing":
        next(x.target.parent.glob("*.partial")).unlink()
    else:
        if stage == "replacement":
            x.target.rename(x.target.with_name("original"))
        x.target.write_bytes(x.payload)
    before = files(x)
    report = health(x)
    assert report["transfer"] == "DAMAGED" and report["next"] == "CHECK"
    assert report["error"] == (
        "LOCAL_OBJECT_CHANGED" if stage == "missing" else "DESTINATION_CONFLICT"
    )
    assert report["sha256"] is None and files(x) == before


def test_raw_partial_is_not_filled_by_a_later_verified_text_copy(peer, monkeypatch):
    monkeypatch.setattr(object_reader, "RANGE", 8)
    x = Output(peer, kind="artifact")
    with patch.object(transport, "_run", side_effect=x.read):
        advance(x.app, x.open())
        x.app.reader.close()
    metrics(x)
    report = health(x)
    assert report["transfer"] == "PARTIAL" and report["ranges"] == 1
    assert report["offset"] == 8 and report["remaining"] == len(x.payload) - 8
    assert report["next"] == "NONE" and report["sha256"] is report["required_bytes"] is None


def test_storage_and_identity_failures_show_only_local_safe_codes(binary):
    x = binary
    with patch.object(object_files.shutil, "disk_usage", side_effect=OSError("private label")):
        report = health(x)
        assert report["error"] == "LOCAL_IO" and report["next"] == "CHECK"
        assert report["required_bytes"] is report["shortfall_bytes"] is None
    with patch.object(
        object_health.deployment, "recovery_target", side_effect=Problem("PRIVATE_LABEL")
    ):
        report = health(x)
        assert report["error"] == "IDENTITY_INVALIDATED" and report["next"] == "REVIEW_IDENTITY"
    with records.transaction(x.home) as db:
        current = object_ledger.load(db, x.run, x.key)
        object_ledger.save(db, current, "FAILED", {"error": "PRIVATE_LABEL"})
    report = health(x)
    assert report["source_error"] == "UNAVAILABLE" and report["next"] == "CHECK"
    assert "PRIVATE_LABEL" not in str(report)
    with (
        patch.object(object_transfer, "selected", side_effect=Problem("PRIVATE_LABEL")),
        pytest.raises(Problem) as raised,
    ):
        health(x)
    assert raised.value.code == "OBJECT_HISTORY" and raised.value.status == 5


def test_invalid_selection_and_missing_root_do_not_initialize_or_repair(binary):
    x = binary
    before = files(x)
    for args in (
        dict(key="a" * 63),
        dict(key="../secret"),
        dict(key=None),
        dict(run=False),
        dict(run="not-a-run"),
    ):
        with pytest.raises(Problem, match="INVALID_REQUEST"):
            object_health.inspect(x.home, **dict(x.args, **args))
    with pytest.raises(Problem, match="UNKNOWN_OBJECT"):
        object_health.inspect(x.home, x.run, digest("other"))
    with pytest.raises(Problem, match="OBJECT_UNAVAILABLE"):
        object_health.inspect(x.home, x.run, x.row("log")["key"])
    missing = x.home / "不存在的研究根"
    with pytest.raises(Problem, match="LEDGER_MISSING"):
        object_health.inspect(missing, **x.args)
    assert not missing.exists() and files(x) == before and not x.calls


@pytest.mark.parametrize("damage", ["trace", "audit", "run", "launch", "deployment"])
def test_invalid_original_history_cannot_be_reported_as_indexed(binary, damage):
    x = binary
    advance(x.app, x.open())
    x.app.reader.close()
    with records.transaction(x.home) as db:
        if damage == "trace":
            db.execute("DELETE FROM research_objects_v1")
        elif damage == "audit":
            db.execute("DELETE FROM audit WHERE operation='research-object-v1'")
        elif damage == "deployment":
            db.execute("UPDATE research_deployments SET host=?", ("other",))
        elif damage == "run":
            db.execute("UPDATE research_runs SET digest=?", (digest("wrong"),))
        else:
            _, entry = records.load(db, x.run)
            db.execute("DELETE FROM research_grants WHERE id=?", (entry["approval"]["grant"],))
    with pytest.raises(
        Problem, match="OBJECT_HISTORY|LEDGER_CONFLICT|APPROVAL_MISSING|DEPLOYMENT_CHANGED"
    ):
        health(x)
    assert len(x.calls) == 1 and not x.target.exists()


def test_only_a_complete_checked_text_cursor_can_supply_a_declaration(peer):
    payload = b"\0"
    claim = {"epoch.pt": {"bytes": 1, "sha256": policy.hash_bytes(payload)}}
    peer.payloads["metrics.json"] = encode({checkpoint_claim.FIELD: claim}) + b" " * wire.CHUNK
    x = Output(peer, size=1)
    download(x)
    metrics(x)
    report = health(x)
    assert report["claim"] == "PENDING" and report["next"] == "REVIEW_METRICS"
    metrics(x)
    assert health(x)["claim"] == "MATCH"
    with records.transaction(x.home) as db:
        _, entry = records.load(db, x.run)
        entry["copies"]["metrics.json"]["offset"] = measurement.LIMIT + 1
        records.save(db, entry, "read")
    damaged = health(x)
    assert damaged["claim"] == "INVALID" and damaged["error"] == "CURSOR_CORRUPT"
    assert damaged["transfer"] == "VERIFIED" and damaged["next"] == "CHECK"
