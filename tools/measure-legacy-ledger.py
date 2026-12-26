"""Measure offline v3 reads on one disposable synthetic history. No user roots or endpoints."""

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
from contextlib import ExitStack
from pathlib import Path
from typing import Any
from unittest.mock import patch
from uuid import uuid4

SIZES = (10, 100, 1000)
QUANTUM = 1000
Record = dict[str, Any]


def check(ok: object, stage: str) -> None:
    if not ok:
        raise RuntimeError(stage)


def elapsed_ms(start: float) -> float:
    return round((time.perf_counter() - start) * 1000, 3)


def fingerprint(path: Path) -> bytes:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").digest()


def profile(action: Callable[[], None]) -> Record:
    """Count calls without retaining arguments or tracing expanded SQL."""
    from labmoor.research import evidence, fences, records, storage_budget

    counts = dict(execute=0, ticks=0, plans=0, states=0, receipts=0, group_scans=0)

    original = sqlite3.connect

    def progress() -> int:
        counts["ticks"] += 1
        return 0

    def connect(*args: Any, **kwargs: Any) -> sqlite3.Connection:
        # Keep any product reader's behavior, including transaction-local state.
        factory = kwargs.get("factory", sqlite3.Connection)

        class Counted(factory):
            def execute(self, *args: Any, **kwargs: Any) -> sqlite3.Cursor:
                counts["execute"] += 1
                return super().execute(*args, **kwargs)

        kwargs["factory"] = Counted
        db = original(*args, **kwargs)
        db.set_progress_handler(progress, QUANTUM)
        return db

    def counter(key: str, call: Callable[..., Any]) -> Callable[..., Any]:
        def measured(*args: Any, **kwargs: Any) -> Any:
            counts[key] += 1
            return call(*args, **kwargs)

        return measured

    with ExitStack() as stack:
        stack.enter_context(patch.object(sqlite3, "connect", connect))
        for module, attr, key in (
            (fences, "planned", "plans"),
            (records, "history", "states"),
            (evidence, "replay", "receipts"),
            (storage_budget, "_legacy_groups", "group_scans"),
        ):
            stack.enter_context(patch.object(module, attr, counter(key, getattr(module, attr))))
        gc.collect()
        tracemalloc.start(1)
        try:
            action()
            peak = tracemalloc.get_traced_memory()[1]
        finally:
            tracemalloc.stop()
    return dict(counts, peak_bytes=peak)


class History:
    """Use test-only protocol fixtures for one real control flow of each terminal/pending case."""

    def __init__(self, root: Path) -> None:
        from test_research_control import Local
        from test_research_reading import begin, finish

        from labmoor import transport
        from labmoor.execution import codec
        from labmoor.private import Problem, decode
        from labmoor.research import control, limits, offline, records, storage_budget

        peer = Local(root, legacy=True)
        self.home = peer.home
        self.host = peer.host.id
        self.path = self.home / "execution" / "ledger.sqlite3"
        check(self.path.resolve().is_relative_to(root.resolve()), "fixture root")
        with patch.object(transport, "_run", new=peer.receive):
            peer.setup()
            args = self.home, self.host, 120, False
            review = storage_budget.configure(*args, None)
            storage_budget.configure(*args, review["confirm"])
            completed = begin(peer)
            finish(peer, completed)
            self.plan, self.entry = control.existing(self.home, completed)
            peer.input = dict(peer.input, argv=["pending"])
            peer.events, peer.live, peer.mode = [], True, "lose-submit"
            pending, confirm, grant = peer.prepare()
            try:
                control.apply(self.home, pending["id"], confirm, grant)
            except Problem as exc:
                check(exc.code == "SSH_TIMEOUT", "synthetic timeout")
            self.pending = pending["run"]
            check(control.existing(self.home, self.pending)[1]["phase"] == "AMBIGUOUS", "pending")
        self.at = codec.now()
        self.group = peer.plan["capacity_group"]
        self.base = peer.plan["bytes"] + limits.INSTALL_OVERHEAD
        self.held = records.cost(pending)
        self.cost = records.storage_charge(self.plan, self.entry)[0]
        self.size = 2
        with offline.view(self.home) as db:
            row = db.execute(
                "SELECT body FROM research_grants WHERE id=?", (self.entry["approval"]["grant"],)
            ).fetchone()
            self.declaration = decode(row[0])

    def append(self, db: sqlite3.Connection) -> None:
        """Construct a distinct synthetic history, without dispatching or copying a live root."""
        from labmoor.execution import codec, ledger
        from labmoor.private import digest, encode
        from labmoor.research import evidence, planning, protocol, records

        plan = dict(self.plan, **planning.identifiers())
        stamp = records.save_plan(db, plan)
        key = uuid4().hex
        grant = dict(self.declaration, scope=stamp)
        db.execute(
            "INSERT INTO research_grants VALUES(?,?,?,NULL)", (key, digest(grant), encode(grant))
        )
        ledger.audit(db, key, "research-authority", digest(grant))
        approval = dict(
            self.entry["approval"],
            plan=stamp,
            grant=key,
            id=codec.identifier(),
            authority=digest(grant),
            at=codec.now(),
        )
        sub = dict(
            self.entry["submission"],
            plan=stamp,
            approval=protocol.h("approval", approval),
            run=plan["run"],
            attempt=plan["attempt"],
            expires=plan["expires"],
        )
        entry = dict(
            submission=sub,
            submission_digest=protocol.submission(sub),
            phase="PREPARING",
            approval=approval,
            status=None,
            error=None,
            cancel=None,
            copies={},
            preflight=None,
        )
        db.execute(
            "INSERT INTO research_runs VALUES(?,?,?,?,?)",
            (plan["run"], sub["attempt"], plan["id"], digest(entry), encode(entry)),
        )
        records.save(db, entry, "reserve")
        entry.update(phase="IN_FLIGHT", preflight=self.entry["preflight"], release_at=codec.now())
        records.save(db, entry, "send-fence")
        ref = protocol.reference(sub)
        events: list[Record] = []
        for event in self.entry["status"]["events"]:
            events.append(evidence.event(ref, events, event["kind"], event["data"]))
        for action, live in (("submit", True), ("status", False)):
            observation = dict(
                ref=ref,
                events=events[:-1] if live else events,
                live=live,
                pending=False,
                boot=plan["node"]["boot"],
            )
            status = evidence.reconcile(sub, plan["node"], entry["status"], observation)
            entry.update(phase="OBSERVED" if live else "SUCCEEDED", status=status)
            records.save(db, entry, action)

    def grow(self, size: int) -> None:
        from labmoor.research import records

        with records.transaction(self.home) as db:
            for _ in range(size - self.size):
                self.append(db)
        self.size = size
        self.charged = self.base + self.held + (size - 1) * self.cost
        check(self.path.stat().st_size < 128 * 2**20, "fixture size")

    def layout(self, *, early: bool, indexed: bool) -> None:
        """Change only this temporary fixture's deployment shape and optional audit index."""
        from labmoor.private import digest, encode
        from labmoor.research import deployment, fences, records

        with records.transaction(self.home) as db:
            key = self.plan["deployment"]
            row = deployment.load(db, key)
            del row["state"]
            if early:
                row.pop("capacity_group", None)
            else:
                row["capacity_group"] = self.group
            db.execute(
                "UPDATE research_deployments SET digest=?,body=? WHERE id=?",
                (digest(row), encode(row), key),
            )
            if indexed:
                fences.index(db)
            else:
                db.execute("DROP INDEX research_audit_subject")

    def budget(self) -> None:
        from labmoor.research import storage_budget

        result = storage_budget.configure(self.home, self.host, None, False, None)
        check(result["charged_bytes"] == self.charged, "retained cost")
        check(result["pending_bytes"] == self.held, "pending cost")
        check(result["measurement"]["attempts"] == self.size - 1, "terminal count")
        check(result["measurement"]["pending"] == 1, "pending count")

    def assess(self) -> None:
        from labmoor.research import offline, planning

        settings = dict(self.plan["settings"], argv=["independent"])
        inputs = dict(self.plan["contract"]["inputs"], argv=settings["argv"])
        with offline.view(self.home) as db:
            result, _ = planning.evaluate(self.home, db, settings, inputs, self.at)
            row = result["candidates"][0]
            check(row["budget"]["storage"] == self.charged, "candidate cost")
            check(row["available"]["cpu"] == 3, "candidate CPU")
            check(row["available"]["memory_mib"] == 16320, "candidate RAM")

    def dashboard(self) -> None:
        from labmoor.research import views

        result = views.index(self.home)
        room = result["nodes"][0]["budget"]
        check(room["storage"] == self.charged and room["held"] == 1, "workbench")
        check(len(result["runs"]) == self.size, "workbench count")

    def verify(self) -> None:
        from labmoor.research import verification

        result = verification.verify(self.home)
        check(result["ok"] and result["plans"]["linked"] == self.size, "verify")
        check(len(result["runs"]) == self.size, "verify count")
        check(sum(r["reconcile"] for r in result["runs"]) == 1, "verify pending")

    def measure(self, action: Callable[[], None], *, repeats: int = 3) -> Record:
        before = fingerprint(self.path)
        times = []
        for _ in range(repeats):
            gc.collect()
            start = time.perf_counter()
            action()
            times.append(elapsed_ms(start))
        counts = profile(action)
        check(fingerprint(self.path) == before, "read changed ledger")
        check(counts["states"] == self.size, "state audit count")
        check(counts["receipts"] == self.size - 1, "event replay count")
        return dict(counts, median_ms=statistics.median(times), samples_ms=times)

    def sample(self, size: int) -> Record:
        from labmoor.research import offline

        start = time.perf_counter()
        self.grow(size)
        with offline.view(self.home) as db:
            audit = db.execute("SELECT count(*) FROM audit").fetchone()[0]
        result: Record = dict(
            n=size, setup_ms=elapsed_ms(start), audit=audit, db_bytes=self.path.stat().st_size
        )
        result["direct"] = self.measure(self.budget)
        self.layout(early=True, indexed=True)
        result["early"] = self.measure(self.budget)
        result["assess"] = self.measure(self.assess)
        result["index"] = self.measure(self.dashboard)
        result["verify"] = self.measure(self.verify)
        self.layout(early=True, indexed=False)
        result["no_index"] = self.measure(self.budget)
        self.layout(early=False, indexed=True)
        return result


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--max-runs", type=int, choices=SIZES, default=max(SIZES))
    options = parser.parse_args()
    check(sys.flags.isolated and sys.dont_write_bytecode, "run with python -I -B")
    root = Path(__file__).resolve().parents[1]
    sys.path[:0] = [str(root / "src"), str(root / "tests")]
    from labmoor import transport

    with (
        tempfile.TemporaryDirectory(prefix="lm-history-") as directory,
        patch.object(transport, "_run", side_effect=AssertionError),
    ):
        history = History(Path(directory))
        print(
            json.dumps(
                dict(python=sys.version.split()[0], sqlite=sqlite3.sqlite_version, quantum=QUANTUM)
            )
        )
        for size in SIZES:
            if size <= options.max_runs:
                print(json.dumps(history.sample(size), sort_keys=True), flush=True)


if __name__ == "__main__":
    main()
