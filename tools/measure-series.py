"""Exercise a full disposable measurement root. Requires isolated Python and loopback only."""

from __future__ import annotations

import argparse
import base64
import gc
import hashlib
import json
import shutil
import sqlite3
import statistics
import sys
import tempfile
import time
import tracemalloc
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, contextmanager
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from labmoor.controller.identity import Root

TOTAL = 8 * 1024**2
CHUNK = 49152
ROWS = 776762
Record = dict[str, Any]


def dense(file: int) -> bytes:
    """Eight numeric fields, 32 groups and 256 observations per group, exactly 128 B each."""
    data = bytearray()
    for group in range(32):
        for step in range(256):
            row = dict(
                step=step,
                split=("train", "val", "test")[group % 3],
                segment=group // 3 * 6 if group < 30 else 63,
                epoch=step // 64,
                samples=step,
                loss=(step + file) % 10,
                lr=1,
                elapsed_s=step,
                accuracy=step % 2,
                f1=file % 2,
                uar=group % 2,
            )
            data.extend(json.dumps(row, separators=(",", ":")).encode().ljust(127) + b"\n")
    assert len(data) == 1024**2
    return bytes(data)


def compact(file: int) -> bytes:
    """Use every short step token before 4-digit val steps. A full file costs 11n - 1217 B."""
    rows = 6068 + (file < 58)
    lines = [b"step,split,f1"]
    for split, count in (("train", 10), ("test", 100), ("val", rows - 110)):
        for i in range(count):
            lines.append(f"{i},{split},{file >> (i % 7) & 1}".encode())
    data = b"\n".join(lines)
    assert len(data) == 11 * rows - 1217
    return data + (b"\n" if file < 2 else b"")


def ms(start: float) -> float:
    return round(1000 * (time.perf_counter() - start), 3)


def timed(metrics: Record, name: str, action: Callable[..., Any], *args: Any, **kw: Any) -> Any:
    start = time.perf_counter()
    result = action(*args, **kw)
    metrics[name] = ms(start)
    return result


def call(root: Root, action: str, **args: Any) -> Record:
    from labmoor.controller import client

    return client.call(root.home, action, args)


def write(root: Root, action: str, **args: Any) -> Record:
    from labmoor.controller import identity

    return call(root, action, request=identity.new_id(), **args)


@contextmanager
def online(root: Root, metrics: Record, stage: str) -> Iterator[None]:
    from labmoor.controller import lifecycle
    from labmoor.private import Problem

    start = time.perf_counter()
    try:
        result = lifecycle.start(root.home)
        assert result["service"] == "ONLINE" and not result["already"]
    except Problem as exc:
        if exc.code != "START_UNCONFIRMED":
            raise
        # Do not issue a second start. Authenticate this private root when it becomes ready.
        metrics["start_unconfirmed"] = True
        while True:
            try:
                result = call(root, "health")
                break
            except Problem as pending:
                if pending.status != 4 or time.perf_counter() - start > 120:
                    raise
                time.sleep(0.1)
    try:
        metrics[stage + "_start"] = ms(start)
        assert result["instance"] == call(root, "health")["instance"]
        yield
    finally:
        stopped = timed(metrics, stage + "_stop", lifecycle.stop, root.home)
        assert stopped["service"] == "STOPPED" and stopped["instance"] == result["instance"]


def listing(root: Root) -> tuple[Record, list[Record]]:
    args = {"limit": 50}
    items = []
    for _ in range(3):
        page = call(root, "series-list", **args)
        items.extend(page["items"])
        if page["next"] is None:
            assert len(items) == page["budget"]["count"]
            return page["budget"], items
        args["before"] = page["next"]
    raise AssertionError


def populate(
    root: Root, metrics: Record, fmt: str, files: list[bytes], expected: int
) -> list[Record]:
    assert write(root, "pause")["mode"] == "PAUSED"
    items = []
    start = time.perf_counter()
    for i, data in enumerate(files):
        # Respect the service's per-second request limit even on fast filesystems.
        if i and i % 96 == 0:
            time.sleep(1.01)
        result = write(
            root,
            "series-create",
            label=f"合成 {i}",
            format=fmt,
            size=len(data),
            sha256=hashlib.sha256(data).hexdigest(),
        )
        items.append(result["series"])
    metrics["reserve"] = ms(start)
    budget, page = listing(root)
    assert page == items[::-1] and budget["reserved"] == TOTAL and budget["used"] == 0
    start = time.perf_counter()
    chunks = 0
    for item, data in zip(items, files, strict=True):
        while item["received"] < len(data):
            offset = item["received"]
            end = offset + CHUNK
            end = data.rfind(b"\n", offset, end) + 1 if end < len(data) else len(data)
            assert end > offset
            item = write(
                root,
                "series-append",
                series=item["id"],
                revision=item["revision"],
                offset=offset,
                data=base64.b64encode(data[offset:end]).decode("ascii"),
            )["series"]
            assert item["received"] == end
            chunks += 1
        assert item["state"] == "QUEUED"
    metrics["append"] = ms(start)
    metrics["chunks"] = chunks
    budget, pending = listing(root)
    assert budget["used"] == TOTAL and budget["reserved"] == budget["available"] == 0
    assert sum(item["rows"] for item in pending) == expected
    assert all(item["state"] == "QUEUED" for item in pending)
    start = time.perf_counter()
    assert write(root, "resume")["mode"] == "RUNNING"
    while True:
        time.sleep(0.1)
        _, ready = listing(root)
        if all(item["state"] == "READY" and item["receipt"] for item in ready):
            break
        assert time.perf_counter() - start < 180
    metrics["verify_queue"] = ms(start)
    assert write(root, "pause")["mode"] == "PAUSED"
    assert [x["sha256"] for x in ready] == [x["sha256"] for x in pending]
    return ready


def paging(root: Root, metrics: Record, item: Record, data: bytes, metric: str) -> None:
    """Replay the workbench's 12-row detail read, including its two concurrent requests."""
    key = item["id"]
    samples = []
    with ThreadPoolExecutor(max_workers=2) as pool:
        for page in range(4):
            one: Record = {}
            listing_page = timed(one, "list", call, root, "series-list", limit=12)
            assert listing_page["items"][0] == item
            start = time.perf_counter()
            info = timed(one, "info", call, root, "series-info", series=key)
            assert info["series"] == item
            groups = info["summary"]["groups"]
            assert len(groups) == (32 if metric == "loss" else 3)
            chart = pool.submit(
                timed,
                one,
                "curve",
                call,
                root,
                "series-curve",
                series=key,
                segment=0,
                split="val",
                metric=metric,
            )
            rows = timed(
                one, "data", call, root, "series-data", series=key, after=page * 12, limit=12
            )
            curve = chart.result()["curve"]
            one["detail"] = ms(start)
            assert len(curve["samples"]) <= 200 and curve["method"] == "minmax"
            assert rows["next"] == (page + 1) * 12 and len(rows["items"]) == 12
            for i, row in enumerate(rows["items"], 1):
                offset = row["offset"]
                assert row["index"] == page * 12 + i
                assert (
                    row["sha256"]
                    == hashlib.sha256(data[offset : offset + row["length"]]).hexdigest()
                )
            if page:
                samples.append(one)
    metrics["page"] = {name: statistics.median(r[name] for r in samples) for name in samples[0]}


def audit(root: Root, metrics: Record, item: Record) -> None:
    """Count VM progress without tracing SQL arguments. Profile allocations separately."""
    from labmoor.controller import identity, series, store

    ticks = 0

    def tick() -> int:
        nonlocal ticks
        ticks += 1
        return 0

    with closing(store.connect(root.db, readonly=True)) as db:
        db.execute("BEGIN")
        store.check(db, root)
        db.set_progress_handler(tick, 1000)
        metrics["events"] = timed(metrics, "audit", store.verify, db)
        metrics["audit_vm_1000"] = ticks
        db.set_progress_handler(None, 0)
        gc.collect()
        tracemalloc.start(1)
        try:
            result = series.read(
                db, identity.OPERATOR, "series-data", dict(series=item["id"], limit=12)
            )
            assert len(result["items"]) == 12
            metrics["data_peak_bytes"] = tracemalloc.get_traced_memory()[1]
        finally:
            tracemalloc.stop()


def recovery(root: Root, metrics: Record, ready: list[Record]) -> None:
    from labmoor.controller import backup, identity, store

    archive = root.home.parent / "study.lmb"
    target = root.home.parent / "恢复"
    saved = timed(metrics, "export", backup.export, root.home, archive)
    with archive.open("rb") as stream:
        stamp = hashlib.file_digest(stream, "sha256").hexdigest()
    assert saved["sha256"] == stamp
    counts = saved["counts"]
    assert counts["series_ready"] == counts["series"] == len(ready)
    assert counts["series_bytes"] == TOTAL and counts["series_reserved"] == 0
    assert timed(metrics, "verify_backup", backup.verify, archive, stamp) == saved
    report = timed(metrics, "restore", backup.restore, target, archive, stamp, dry_run=False)
    assert report["restored"] and report["mode"] == "PAUSED"
    assert report["counts"]["series_bytes"] == TOTAL and report["controller"] != root.id
    copied = identity.load(target)
    with closing(store.connect(copied.db, readonly=True)) as db:
        rows = db.execute("SELECT id,rows,receipt FROM measurements ORDER BY rowid DESC")
        assert [tuple(r) for r in rows] == [(r["id"], r["rows"], r["receipt"]) for r in ready]
    metrics["archive_bytes"] = archive.stat().st_size
    metrics["ledger_bytes"] = root.db.stat().st_size


def run(base: Path, case: str) -> Record:
    from labmoor import __version__
    from labmoor.controller import SCHEMA, identity, lifecycle, store

    if case == "dense":
        files, fmt, metric, expected = [dense(i) for i in range(8)], "jsonl", "loss", 8 * 8192
    else:
        files, fmt, metric, expected = [compact(i) for i in range(128)], "csv", "f1", ROWS
    assert sum(map(len, files)) == TOTAL and len(set(files)) == len(files)
    root = store.initialize(base / "本机测量")
    metrics: Record = dict(start_unconfirmed=False)
    with online(root, metrics, "empty"):
        ready = populate(root, metrics, fmt, files, expected)
    with online(root, metrics, "full"):
        assert listing(root)[1] == ready
        paging(root, metrics, ready[0], files[-1], metric)
    audit(root, metrics, ready[0])
    recovery(root, metrics, ready)
    return dict(
        format="series-scale-1",
        case=case,
        files=len(files),
        rows=expected,
        input_bytes=TOTAL,
        version=__version__,
        schema=SCHEMA,
        build=identity.build(),
        platform=sys.platform,
        python=sys.version.split()[0],
        sqlite=sqlite3.sqlite_version,
        start_timeout_ms=lifecycle.START_TIMEOUT * 1000,
        measurements=metrics,
    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--case", required=True, choices=("dense", "rows"))
    args = parser.parse_args()
    if not __debug__ or not sys.flags.isolated or not sys.dont_write_bytecode:
        parser.error("run with python -I -B and without optimization")
    try:
        with tempfile.TemporaryDirectory(prefix="lm-series-scale-") as temp:
            base = Path(temp).resolve()
            assert shutil.disk_usage(base).free >= 512 * 1024**2
            src = Path(__file__).resolve().parents[1] / "src"
            checkout = base / "src"
            for file in (src / "labmoor").rglob("*"):
                if (
                    file.suffix in {".py", ".js", ".css", ".svg", ".html", ".txt"}
                    and file.is_file()
                ):
                    dest = checkout / file.relative_to(src)
                    dest.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
                    shutil.copyfile(file, dest)
            sys.path.insert(0, str(checkout))
            result = run(base, args.case)
    except Exception as exc:
        print(json.dumps({"failed": type(exc).__name__, "code": getattr(exc, "code", None)}))
        return 1
    print(json.dumps(result, sort_keys=True))
    return int(result["measurements"]["start_unconfirmed"])


if __name__ == "__main__":
    raise SystemExit(main())
