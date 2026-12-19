"""An interrupted private export must never replace a different local object."""

import os
from unittest.mock import patch

import pytest
from test_research_control import peer as peer
from test_research_reading import begin, finish

from labmoor.private import Problem
from labmoor.research import control, exports, records, results, segments, workspace
from labmoor.research import protocol as wire
from labmoor.snapshot import policy


@pytest.fixture
def record(peer):
    run = begin(peer)
    peer.payloads["stdout"] = b"a" * wire.CHUNK + "下一页\n".encode()
    peer.payloads["stderr"] = b""
    finish(peer, run)
    key = peer.recovery(run)
    control.recover(peer.home, run, "read", key)
    control.recover(peer.home, run, "read", key, names=["stdout"])
    plan, _ = control.existing(peer.home, run)
    folder = peer.home / "research" / "results" / run / plan["attempt"]
    before = list(peer.commands)
    yield peer.home, run, folder / "stdout", peer.payloads["stdout"]
    assert peer.commands == before


def test_export_is_streamed_and_reuse_checks_every_byte(record):
    home, run, path, expected = record
    with patch.object(results, "content", side_effect=AssertionError):
        assert results.export(home, run, "stdout") == path
        before = policy.identity(path.stat())
        assert results.export(home, run, "stdout") == path
        assert policy.identity(path.stat()) == before
        assert path.read_bytes() == expected
        assert results.export(home, run, "stderr").read_bytes() == b""
    changed = expected[:-1] + b"!"
    path.write_bytes(changed)
    with pytest.raises(Problem, match="CONFLICT"):
        results.export(home, run, "stdout")
    assert path.read_bytes() == changed and not list(path.parent.glob(".export-*"))


def test_corrupt_last_chunk_aborts_before_creating_a_file(record):
    home, run, path, _ = record
    with records.transaction(home) as db:
        db.execute("UPDATE research_segments SET digest=? WHERE start=?", ("0" * 64, wire.CHUNK))
    with (
        patch.object(exports.tempfile, "NamedTemporaryFile", side_effect=AssertionError),
        pytest.raises(Problem, match="CURSOR_CORRUPT"),
    ):
        results.export(home, run, "stdout")
    assert not path.exists()


def test_no_private_identity_collision_or_aliased_file(record):
    home, run, path, _ = record
    path.parent.mkdir(mode=0o700, parents=True)
    path.write_bytes(b"existing")
    with (
        patch.object(workspace, "protected_files", return_value=[path]),
        patch.object(exports, "publish", side_effect=AssertionError),
        pytest.raises(Problem, match="PROTECTED_FILE"),
    ):
        results.export(home, run, "stdout")
    other = path.parent / "independent"
    other.hardlink_to(path)
    with pytest.raises(Problem, match="UNSAFE_PATH"):
        results.export(home, run, "stdout")
    assert other.read_bytes() == b"existing"


def test_interrupted_write_preserves_cursor_and_does_not_publish(record):
    home, run, path, expected = record
    inspect = segments.inspect

    def fail(*args, **kwargs):
        if consume := kwargs.get("consume"):
            consume(expected[: wire.CHUNK])
            raise OSError("simulated interrupted write")
        return inspect(*args, **kwargs)

    with patch.object(segments, "inspect", side_effect=fail), pytest.raises(OSError):
        results.export(home, run, "stdout")
    assert not path.exists() and not list(path.parent.glob(".export-*"))
    assert results.export(home, run, "stdout").read_bytes() == expected


@pytest.mark.parametrize("race", ["stage", "destination"])
def test_replaced_temporary_or_destination_is_never_overwritten(record, race):
    home, run, dest, _ = record
    saved = []
    compare = exports.compare

    def replace(db, entry, name, path, *args, **kwargs):
        if path != dest:
            if race == "stage":
                path.rename(path.with_name("moved-original"))
                path.write_bytes(b"unrelated")
                saved.append(path)
            else:
                dest.write_bytes(b"unrelated")
                saved.append(dest)
        return compare(db, entry, name, path, *args, **kwargs)

    with (
        patch.object(exports, "compare", side_effect=replace),
        pytest.raises(Problem, match="OUTPUT_CHANGED" if race == "stage" else "CONFLICT"),
    ):
        results.export(home, run, "stdout")
    assert len(saved) == 1 and saved[0].read_bytes() == b"unrelated"
    if race == "stage":
        assert not os.path.lexists(dest)
    else:
        assert not list(dest.parent.glob(".export-*"))
