"""Measure research matrix reads on a growing, disposable, synthetic v1 ledger.

Run python -I -B tools/measure-research-matrix.py for 10 members. Add
--max-members 1000 to include the 100- and 1,000-member checkpoints. Each ten
members add a six-member seed matrix, a four-member fold matrix and one withdrawal.
The oldest seed matrix has two replans followed by a withdrawal on one member.
No installation, authorization, job, network, existing root or input file is needed.
"""

from __future__ import annotations

import argparse
import gc
import hashlib
import json
import sqlite3
import statistics
import sys
import tempfile
import time
import tracemalloc
from collections.abc import Callable
from functools import partial
from pathlib import Path
from typing import Any
from unittest.mock import patch

SIZES = (10, 100, 1000)
QUANTUM = 1000
Record = dict[str, Any]
Read = Callable[[], Record]


def offline(event: str, args: tuple[object, ...]) -> None:
    if event.startswith("socket.") or event in ("subprocess.Popen", "os.system", "os.posix_spawn"):
        raise RuntimeError("Unexpected external operation")


def prepare(root: Path) -> tuple[Path, Record]:
    from labmoor import inventory
    from labmoor.research import drafts, onboarding, workspace
    from labmoor.research.exposure import Catalog

    home = root / "合成台账"
    onboarding.create(home)
    # Local association metadata only. Both placeholders are inert text in the new root.
    marker, trust = home / "reference", home / "trust"
    marker.write_bytes(b"synthetic")
    trust.write_bytes(b"synthetic-trust")
    host = inventory.Host(
        "worker",
        "Worker",
        "worker",
        "example.invalid",
        22,
        "fixture",
        str(marker),
        str(trust),
        "external-overlay",
    )
    inventory.save(home, host, host.profile)
    profile = dict(root="/synthetic", catalog={}, resources={}, environments={}, aliases={})
    workspace.associate(home, host.id, profile)
    project = root / "样本"
    project.mkdir(mode=0o700)
    (project / "run.py").write_bytes(b"raise SystemExit('not executable in this check')\n")
    workspace.register(home, "paired", project, ["run.py"])
    settings = workspace.defaults("paired", ["run.py"], "run.py", [host.id])
    settings["argv"] = ["--lr", "0.01", "--seed", "7", "--fold", "0"]
    public = Catalog(home).settings(settings)
    assert public is not None
    return home, drafts.save(home, public)


def grow(home: Path, parent: Record, start: int, stop: int, oldest: Record) -> Record:
    """Exercise the real reviewed save path, including the normal writer and audit."""
    from labmoor.research import drafts, matrix

    for block in range(start // 10, stop // 10):
        for axis, position, width in (("seed", 4, 3), ("fold", 6, 2)):
            spec = dict(
                plan=parent["id"],
                confirm=parent["confirm"],
                position=2,
                values=["1e-3", "0.02"],
                axis=axis,
                unit_position=position,
                units=[str(block * width + i) for i in range(width)],
            )
            review = matrix.preview(home, spec)
            batch = matrix.save(home, spec, review["id"])
            assert batch["saved"] and batch["count"] == 2 * width
            row = batch["rows"][0]
            if axis == "fold":
                drafts.change(home, "withdraw", row["draft"], row["confirm"])
            elif not oldest:
                for _ in range(2):
                    child = drafts.change(home, "replan", row["current"], row["confirm"])["plan"]
                    assert not child["ready"] and child["previous_plan"] == row["current"]
                    row.update(current=child["id"], confirm=child["confirm"])
                drafts.change(home, "withdraw", row["current"], row["confirm"])
                row["phase"] = "WITHDRAWN"
                oldest = batch
    return oldest


def count(action: Read) -> Record:
    """Measure statements and SQLite VM work in a separate pass. Retain no SQL or arguments."""
    real_connect = sqlite3.connect
    counts = dict(connections=0, sql=0, selects=0, writes=0, vm_ticks=0)

    def trace(text: str) -> None:
        command = text.split(None, 1)[0].upper()
        counts["sql"] += 1
        if command == "SELECT":
            counts["selects"] += 1
        elif command in {"INSERT", "UPDATE", "DELETE", "REPLACE", "ALTER", "CREATE", "DROP"}:
            counts["writes"] += 1

    def tick() -> int:
        counts["vm_ticks"] += 1
        return 0

    def connect(*args: Any, **kwargs: Any) -> sqlite3.Connection:
        assert "mode=ro" in args[0]
        counts["connections"] += 1
        connection: sqlite3.Connection = real_connect(*args, **kwargs)
        connection.set_trace_callback(trace)
        connection.set_progress_handler(tick, QUANTUM)
        return connection

    with patch.object(sqlite3, "connect", connect):
        action()
    assert counts["connections"] >= 1 and counts["selects"] and not counts["writes"]
    return counts


def measure(action: Read, repeats: int) -> Record:
    """Exclude setup, validation, serialization, SQL tracing and tracemalloc from wall times."""
    from labmoor.private import encode

    size = len(encode(action()))  # warm up imports and the filesystem cache
    times = []
    for _ in range(repeats):
        gc.collect()
        start = time.perf_counter_ns()
        action()
        times.append((time.perf_counter_ns() - start) / 1e6)
    counts = count(action)
    gc.collect()
    tracemalloc.start(1)
    try:
        action()
        peak = tracemalloc.get_traced_memory()[1]
    finally:
        tracemalloc.stop()
    return dict(
        median_ms=round(statistics.median(times), 3),
        samples_ms=[round(t, 3) for t in times],
        python_peak_bytes=peak,
        output_bytes=size,
        **counts,
    )


def checksum(path: Path) -> bytes:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").digest()


def sample(home: Path, oldest: Record, size: int, repeats: int) -> Record:
    from labmoor.research import access, drafts, matrix, offline, verification, views

    ledger = home / "execution" / "ledger.sqlite3"
    before = checksum(ledger)
    total, closed = size + 3, size // 10 + 3
    opened = total - closed
    with offline.view(home) as db:
        audit = db.execute("SELECT count(*) FROM audit").fetchone()[0]
        assert not db.execute("SELECT 1 FROM research_grants").fetchone()
        assert not db.execute("SELECT 1 FROM research_runs").fetchone()
    actions: dict[str, Read] = dict(
        view=partial(matrix.view, home, oldest["id"]),
        verify=partial(verification.verify, home),
        drafts=partial(drafts.listing, home),
        dashboard=partial(views.index, home),
    )
    with patch.object(access, "writer", side_effect=AssertionError):
        assert actions["view"]() == oldest and oldest["count"] == 6
        verified = actions["verify"]()
        assert verified["ok"] and verified["plans"] == dict(
            total=total, linked=0, closed=closed, open=opened
        )
        page = actions["drafts"]()
        assert len(page["plans"]) == min(drafts.PAGE, opened)
        assert (page["before"] is None) == (opened <= drafts.PAGE)
        dashboard = actions["dashboard"]()
        assert dashboard["queue"]["local"] == dashboard["queue"]["active"] == opened
        assert len(dashboard["plans"]) == min(views.QUEUE_SIZE, opened)
        assert all(not p["can_launch"] for p in page["plans"] + dashboard["plans"])
        reads = {name: measure(action, repeats) for name, action in actions.items()}
    assert before == checksum(ledger)
    return dict(
        members=size,
        matrices=size // 5,
        plans=total,
        closed=closed,
        open=opened,
        audit_rows=audit,
        ledger_bytes=ledger.stat().st_size,
        reads=reads,
    )


def main() -> None:
    if not __debug__ or not sys.flags.isolated or not sys.dont_write_bytecode:
        raise SystemExit("Run with python -I -B without optimization.")
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--max-members", type=int, choices=SIZES, default=SIZES[0])
    parser.add_argument("--repeats", type=int, choices=(1, 3, 5), default=3)
    options = parser.parse_args()
    sys.addaudithook(offline)
    src = Path(__file__).resolve().parents[1] / "src"
    sys.path.insert(0, str(src))
    import labmoor
    from labmoor import transport

    assert Path(labmoor.__file__).resolve().is_relative_to(src)
    stage = "fixture"
    try:
        with (
            tempfile.TemporaryDirectory(prefix="lm-matrix-scale-") as temporary,
            patch.object(transport, "_run", side_effect=AssertionError),
        ):
            home, parent = prepare(Path(temporary).resolve())
            oldest: Record = {}
            previous = 0
            for size in SIZES:
                if size > options.max_members:
                    break
                stage = "matrix creation"
                start = time.perf_counter()
                oldest = grow(home, parent, previous, size, oldest)
                setup = round((time.perf_counter() - start) * 1000, 3)
                stage = "read validation and measurement"
                result = sample(home, oldest, size, options.repeats)
                result.update(
                    python=sys.version.split()[0],
                    sqlite=sqlite3.sqlite_version,
                    vm_quantum=QUANTUM,
                    previous_members=previous,
                    growth_ms=setup,
                )
                print(json.dumps(result, sort_keys=True), flush=True)
                previous = size
            stage = "temporary cleanup"
    except Exception:
        raise SystemExit(f"Synthetic matrix measurement failed during {stage}") from None


if __name__ == "__main__":
    main()
