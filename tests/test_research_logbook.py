"""Offline log pages never present a cut line, private data, or a different cursor."""

import json
from random import Random

import pytest
from test_research_cli import call
from test_research_control import peer as peer
from test_research_reading import begin, finish

from labmoor.private import Problem
from labmoor.research import control, logbook, records, telemetry, views
from labmoor.workbench.service import Service


def assembled(raw, verified):
    end = len(raw)
    pieces = []
    while end:
        first = max(0, end - telemetry.MAX_TAIL)
        data = telemetry.tail(raw[first:end], verified, set(), offset=first, latest=end == len(raw))
        older = data["before"] or 0
        assert 0 <= older < end == data["end"]
        assert data["limited"] == bool(older)
        end = older
        pieces.append(data["text"].splitlines())
    return [row for block in reversed(pieces) for row in block]


@pytest.mark.parametrize("verified", [False, True])
def test_page_boundaries_without_missing_duplicate_or_partial_lines(verified):
    lines = [f"step {i}" for i in range(1400)]
    for width in (0, 1, 51, 4095, 65535, 65536, 65537, 200000):
        payload = "\n".join(lines[:600]) + "\n"
        payload += "PRIVATE " + "x" * width + " loss 0.9234\n"
        payload += "\n".join(lines[600:])
        assert assembled(payload.encode(), verified) == (lines if verified else lines[:-1])
    rng = Random(922)
    rows = [f"step {i}" + " " * rng.randint(0, 150) for i in range(3200)]
    raw = "\r\n".join(rows).encode() + b"\r\n"
    assert assembled(raw, verified) == [line.strip() for line in rows]


def test_oversized_line_never_releases_clean_looking_suffix():
    raw = b"step 1\n" + b"@secret " * 40000 + b" loss 0.12345\nstep 2\n"
    assert assembled(raw, True) == ["step 1", "step 2"]
    assert assembled(b"secret " + b"step 8" * 30000, False) == []
    assert assembled(b"step 1\n" + b"secret " * 20000, False) == ["step 1"]


def test_continuations_bind_run_stream_and_cursor(peer, capsys):
    run = begin(peer)
    peer.raw = b"step 1\n<private>\n" + b"loss 0.3\n" * 1100
    control.recover(peer.home, run, "read", peer.recovery(run))
    count = len(peer.commands)
    app = Service(peer.home)
    first = views.detail(peer.home, run)["logs"]["stdout"]
    args = dict(run=run, stream="stdout", before=None, anchor=None)
    assert app.handle("log-page", args) == first
    assert first["pending"] is False and first["before"]
    older = dict(args, before=first["before"], anchor=first["anchor"])
    second = app.handle("log-page", older)
    assert first["before"] == second["end"] and second["before"]
    oldest = call(
        capsys,
        peer.home,
        "log-page",
        "--run",
        run,
        "--before",
        second["before"],
        "--anchor",
        second["anchor"],
    )["page"]
    assert not oldest["before"] and not oldest["anchor"]
    assert oldest["text"].startswith("step 1\n") and oldest["hidden"] == 1
    assert "private" not in json.dumps(oldest)
    for changes in (
        dict(before=True),
        dict(before=0),
        dict(before=-10),
        dict(anchor=None),
        dict(before=older["before"] - 1),
        dict(stream="stderr"),
        dict(stream="../stdout"),
        dict(stream="metrics.json"),
        dict(path="run.py"),
    ):
        with pytest.raises(Problem):
            app.handle("log-page", dict(older, **changes))
    assert count == len(peer.commands)
    peer.raw += b"step 9999"
    control.recover(peer.home, run, "read", peer.recovery(run))
    with pytest.raises(Problem, match="LOG_PAGE_CHANGED"):
        app.handle("log-page", older)
    tail = app.handle("log-page", args)
    assert tail["pending"] and "9999" not in tail["text"]
    finish(peer, run)
    control.recover(peer.home, run, "read", peer.recovery(run))
    assert app.handle("log-page", args)["text"].endswith("step 9999")
    with records.transaction(peer.home) as db:
        db.execute(
            "UPDATE research_segments SET digest=? WHERE name='stdout' AND start=0", ("b" * 64,)
        )
    with pytest.raises(Problem, match="CURSOR_CORRUPT"):
        logbook.browse(peer.home, run, "stdout", None, None)
