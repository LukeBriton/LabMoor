"""Off-screen corruption remains fatal even when the caller asks for no bytes."""

import hashlib
import sqlite3

import pytest

from labmoor.private import Problem
from labmoor.research import protocol as wire
from labmoor.research import results, segments


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


@pytest.fixture()
def store():
    with sqlite3.connect(":memory:") as db:
        db.execute(
            "CREATE TABLE research_segments (run TEXT, name TEXT, start INTEGER, identity TEXT,"
            "digest TEXT, body BLOB, PRIMARY KEY(run,name,start))"
        )
        chunks = [b"a" * wire.CHUNK, "新".encode(), b"loss 1.0\n"]
        size = 0
        for blob in chunks:
            db.execute(
                "INSERT INTO research_segments VALUES(?,?,?,?,?,?)",
                ("run", "stdout", size, "id", digest(blob), blob),
            )
            size += len(blob)
        raw = b"".join(chunks)
        inputs = dict(log_bytes=wire.STREAM, artifact_bytes=200, outputs=["score.csv"])
        entry = dict(
            submission=dict(run="run", contract=dict(inputs=inputs)),
            copies=dict(
                stdout=dict(
                    offset=size, available=size, sha256=digest(raw), identity="id", verified=False
                )
            ),
        )
        yield db, entry, raw
    db.close()


def test_arbitrary_local_windows_still_bind_full_cursor(store):
    db, entry, raw = store
    for start, stop in (
        (0, 0),
        (10, 30),
        (0, wire.CHUNK),
        (wire.CHUNK - 3, wire.CHUNK + 2),
        (wire.CHUNK - 1, len(raw) - 1),
        (len(raw), len(raw)),
    ):
        scan = segments.inspect(db, entry, "stdout", start=start, stop=stop, append=b"next")
        assert scan.data == raw[start:stop]
        assert scan.size == len(raw) and scan.digest == digest(raw)
        assert scan.extended == digest(raw + b"next")
    assert results.content(db, entry, "stdout") == raw
    assert results.content(db, entry, "stderr") == b""
    assert results.content(db, entry, "score.csv") == b""
    assert results.requests(db, entry, ["stdout"])[0]["prior"] == digest(raw)
    for a, b in ((0, -1), (False, 0), (0, True), (1, 0), (0, len(raw) + 1)):
        with pytest.raises(Problem, match="INVALID_LOCAL_RANGE"):
            segments.inspect(db, entry, "stdout", start=a, stop=b)
    for key in ("../stdout", "other", "best.pt"):
        with pytest.raises(Problem, match="NOT_ALLOWED"):
            segments.inspect(db, entry, key)


@pytest.mark.parametrize(
    ("column", "bad"),
    [
        ("identity", "replaced"),
        ("start", 4),
        ("digest", "a" * 64),
        ("body", b"a" * (wire.CHUNK + 1)),
        ("body", "text"),
        ("body", b""),
        ("body", None),
        ("body", b"b" * wire.CHUNK),
    ],
)
def test_unseen_segment_cannot_be_skipped(store, column, bad):
    db, entry, raw = store
    db.execute(f"UPDATE research_segments SET {column}=? WHERE start=0", (bad,))
    with pytest.raises(Problem, match="CURSOR_CORRUPT"):
        segments.inspect(db, entry, "stdout", start=len(raw) - 3)
    with pytest.raises(Problem, match="CURSOR_CORRUPT"):
        results.requests(db, entry, ["stdout"])


def test_local_digest_does_not_replace_terminal_evidence(store):
    db, entry, raw = store
    cursor = entry["copies"]["stdout"]
    cursor.update(verified=True)
    record = dict(
        kind="log", name="stdout", bytes=len(raw), identity="id", sha256=digest(raw), error=None
    )
    entry["status"] = dict(files=[record])
    assert results.content(db, entry, "stdout") == raw
    for change in (
        dict(identity="different"),
        dict(bytes=len(raw) + 1),
        dict(sha256="a" * 64),
        dict(error="CHANGED"),
        dict(kind="checkpoint"),
        dict(name="stderr"),
    ):
        entry["status"] = dict(files=[dict(record, **change)])
        with pytest.raises(Problem, match="OUTPUT_CHANGED"):
            segments.inspect(db, entry, "stdout", stop=0)
    entry["status"] = dict(files=[record])
    for change in (dict(sha256="a" * 64), dict(offset=0), dict(offset=len(raw) + 1)):
        entry["copies"]["stdout"] = dict(cursor, **change)
        with pytest.raises(Problem, match="CURSOR_CORRUPT"):
            segments.inspect(db, entry, "stdout", stop=0)
