"""Measure read-only recovery on bounded synthetic history in the checkout.

Run with a development Python containing pytest, python -I -B tools/check-recovery-scale.py.
Every object belongs to one private temporary root. No input root or server is accepted.
"""

from __future__ import annotations

import json
import sqlite3
import statistics
import sys
import tempfile
import time
import tracemalloc
from contextlib import contextmanager
from hashlib import file_digest
from pathlib import Path
from secrets import token_hex
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]


def populate(peer, total):
    """Reproduce pre-send history in bulk under the synthetic peer, with one active hold."""
    from labmoor.execution import codec, ledger
    from labmoor.private import decode, digest, encode
    from labmoor.research import control, records
    from labmoor.research import protocol as wire

    plan, confirm, grant = peer.prepare()
    _, template, _ = control.reservation(peer.home, plan["id"], confirm, grant)
    control.abandon_unsent(peer.home, plan["run"])
    with records.transaction(peer.home) as db:
        query = "SELECT body FROM research_grants WHERE id=?"
        original = decode(db.execute(query, (grant,)).fetchone()[0])
        for position in range(2, total + 1):
            item = dict(
                plan, id=codec.identifier(), run=codec.identifier(), attempt=codec.identifier()
            )
            fingerprint = records.save_plan(db, item)
            permit = dict(original, scope=fingerprint)
            key = token_hex(16)
            db.execute(
                "INSERT INTO research_grants VALUES(?,?,?,NULL)",
                (key, digest(permit), encode(permit)),
            )
            ledger.audit(db, key, "research-authority", digest(permit))
            approval = dict(
                template["approval"],
                at=codec.now(),
                id=codec.identifier(),
                plan=fingerprint,
                grant=key,
                authority=digest(permit),
            )
            payload = dict(
                template["submission"],
                run=item["run"],
                attempt=item["attempt"],
                plan=fingerprint,
                approval=wire.h("approval", approval),
            )
            entry = dict(
                template,
                approval=approval,
                submission=payload,
                submission_digest=wire.submission(payload),
            )
            db.execute(
                "INSERT INTO research_runs VALUES(?,?,?,?,?)",
                (item["run"], item["attempt"], item["id"], digest(entry), encode(entry)),
            )
            records.save(db, entry, "reserve")
            if position < total:
                entry.update(phase="NOT_SENT", error="PREPARATION_ABORTED")
                records.save(db, entry, "abandon-preparation")
    return plan["run"]


def checksum(path):
    with path.open("rb") as stream:
        return file_digest(stream, "sha256").hexdigest()


@contextmanager
def counters():
    """Use a separate pass for tracing. Do not keep expanded SQL or arguments in memory."""
    from labmoor.research import records

    connect, load = sqlite3.connect, records.load
    stats = dict(connections=0, sql=0, read_statements=0, replay=0, write_statements=0)

    def trace(text):
        stats["sql"] += 1
        command = text.split(maxsplit=1)[0].upper()
        if command == "SELECT":
            stats["read_statements"] += 1
        if command in ("INSERT", "UPDATE", "DELETE", "REPLACE", "DROP", "CREATE", "ALTER"):
            stats["write_statements"] += 1

    def opening(*args, **kwargs):
        assert "mode=ro" in args[0]
        stats["connections"] += 1
        connection = connect(*args, **kwargs)
        connection.set_trace_callback(trace)
        return connection

    def replay(*args, **kwargs):
        stats["replay"] += 1
        return load(*args, **kwargs)

    with patch.object(sqlite3, "connect", opening), patch.object(records, "load", replay):
        yield stats


def measure(home, key, total, one):
    from labmoor.private import digest, encode
    from labmoor.research import recovery

    def check():
        report = recovery.inspect(home, {"run": key} if one else {})
        assert report["network"] is False
        assert report["total"] == (1 if one else total)
        assert report["held"] == int(not one)
        assert len(report["items"]) == 1 and report["next"] is None
        row = report["items"][0]
        assert row["fence"] == ("UNSENT" if one else "BEFORE") and row["issues"] == []
        assert digest({k: v for k, v in report.items() if k != "evidence"}) == report["evidence"]
        return len(encode(report))

    size = check()
    times = []
    for _ in range(3):
        start = time.perf_counter_ns()
        assert check() == size
        times.append(time.perf_counter_ns() - start)
    with counters() as counts:
        assert check() == size
    assert counts["connections"] == 1 and counts["write_statements"] == 0
    assert counts["replay"] == (1 if one else total)
    tracemalloc.start()
    try:
        assert check() == size
        peak = tracemalloc.get_traced_memory()[1]
    finally:
        tracemalloc.stop()
    return dict(
        scope="ONE" if one else "HELD",
        output_bytes=size,
        python_peak_bytes=peak,
        median_ms=round(statistics.median(times) / 1e6, 3),
        **counts,
    )


def run(total):
    from test_research_control import Local

    from labmoor import transport
    from labmoor.research import access

    with tempfile.TemporaryDirectory(prefix="lm-recovery-size-") as directory:
        peer = Local(Path(directory))
        with patch.object(transport, "_run", side_effect=peer.receive):
            peer.setup()
        with patch.object(transport, "_run", side_effect=AssertionError):
            key = populate(peer, total)
            ledger = peer.home / "execution" / "ledger.sqlite3"
            original = checksum(ledger)
            with patch.object(access, "writer", side_effect=AssertionError):
                results = [measure(peer.home, key, total, one) for one in (False, True)]
            assert original == checksum(ledger)
            print(
                json.dumps(dict(attempts=total, ledger_bytes=ledger.stat().st_size, reads=results)),
                flush=True,
            )


def main():
    if (
        len(sys.argv) != 1
        or not sys.flags.isolated
        or not sys.flags.dont_write_bytecode
        or not __debug__
    ):
        raise SystemExit("Use python -I -B without arguments or optimization")
    sys.path[:0] = [str(ROOT / "src"), str(ROOT / "tests")]
    import labmoor

    assert Path(labmoor.__file__).resolve().is_relative_to(ROOT / "src")
    for count in (10, 100, 1000):
        run(count)


if __name__ == "__main__":
    main()
