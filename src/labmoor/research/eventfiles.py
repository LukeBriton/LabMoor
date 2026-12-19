"""Derive a private TensorBoard log directory from one verified report, entirely offline."""

from __future__ import annotations

import csv
import io
import os
from collections.abc import Iterator
from contextlib import nullcontext
from pathlib import Path

from ..execution import codec, ledger
from ..private import Record, encode, local_file, require
from ..scheduling import spec
from ..snapshot import policy
from . import access, measurement, reporting, scalars, telemetry
from . import protocol as wire

SCHEMA = "labmoor-tensorboard-v1"
MANIFEST = "index.json"


def history(table: bytes, count: int) -> list[list[Record]]:
    """Only use the CSV regenerated from this controller's verified evidence."""
    groups: list[list[Record]] = [[] for _ in range(count)]
    for row in csv.DictReader(io.StringIO(table.decode("ascii"), newline="")):
        if row["section"] != "history":
            continue
        index = int(row["experiment"])
        require(1 <= index <= count, "INVALID_EVENT", 3)
        data: Record = {}
        for field, value in row.items():
            if value and field in telemetry.NUMERIC:
                number = float(value)
                require(measurement.finite(number), "INVALID_EVENT", 3)
                data[field] = number
            elif value and field in telemetry.CATEGORIES and value in telemetry.CATEGORIES[field]:
                data[field] = value
        groups[index - 1].append(data)
    return groups


def build(report: Record, table: bytes, key: str) -> tuple[Record, dict[str, bytes]]:
    experiments = report["experiments"]
    groups = history(table, len(experiments))
    files: dict[str, bytes] = {}
    descriptions = []
    total = 0
    for item, rows in zip(experiments, groups, strict=True):
        finished = spec.timestamp(item["finished_at"]).timestamp()
        meta, data = scalars.file(rows, finished)
        source = item["metrics"]
        meta.update(
            index=item["index"],
            finished_at=item["finished_at"],
            source_sha256=source["sha256"] if source else None,
            limited=bool(source and source["limited"]),
            warnings=source["warnings"] if source else [],
            file=None,
            bytes=len(data),
            sha256=None,
        )
        if data:
            group = f"experiment-{item['index']:02d}"
            name = f"{group}/events.out.tfevents.{int(finished)}.labmoor"
            meta.update(file=name, sha256=policy.hash_bytes(data))
            total += len(data)
            files[name] = data
        descriptions.append(meta)
    result = dict(
        schema=SCHEMA,
        report_sha256=key,
        precision="float32",
        wall_time="finished_at",
        files=len(files),
        bytes=total,
        experiments=descriptions,
    )
    require(total <= reporting.MAX_REPORT, "REPORT_LIMIT", 3)
    return result, files


def existing(root: Path, files: dict[str, bytes]) -> None:
    """Reject all unrelated entries, including unreviewed files TensorBoard might also load."""
    if not os.path.lexists(root):
        return
    policy.tree(root)
    directories = {key.split("/")[0] for key in files if "/" in key}
    for item in root.iterdir():
        entries: Iterator[Path]
        if item.name in directories:
            policy.plain(item, directory=True)
            entries = item.iterdir()
        else:
            entries = iter([item])
        for path in entries:
            name = path.relative_to(root).as_posix()
            require(name in files, "EVENT_CONFLICT", 3)
            data = files[name]
            require(
                policy.plain(path).st_size == len(data) and policy.stable(path, len(data)) == data,
                "EVENT_CONFLICT",
                3,
            )


def publish(root: Path, payload: dict[str, bytes], manifest: bytes) -> None:
    files = {**payload, MANIFEST: manifest}
    existing(root, files)
    policy.folder(root.parent, root.name)
    for name, data in files.items():
        path = root / name
        if path.parent != root:
            policy.folder(root, path.parent.name)
        policy.publish(path, data)
        require(policy.stable(path, len(data)) == data, "EVENT_CONFLICT", 3)
    existing(root, files)


def prepare(home: Path, key: str, confirm: str | None = None) -> Record:
    home = local_file(home).absolute()
    codec.sha(key)
    if confirm is not None:
        codec.sha(confirm)
    with access.writer(home) if confirm is not None else nullcontext():
        report, table = reporting.restore(home, key)
        result, files = build(report, table, key)
        manifest = encode(result) + b"\n"
        sha = policy.hash_bytes(manifest)
        stamp = wire.h("scalar-export", [str(home), ledger.actor(), sha])
        if confirm is not None:
            require(files, "NO_SCALARS", 3)
            require(stamp == confirm, "REPORT_CHANGED", 3)
            root = home / "research" / "reports" / key / "tensorboard"
            publish(root, files, manifest)
            result.update(directory=root.relative_to(home).as_posix())
        result.update(saved=confirm is not None, confirm=stamp, index_sha256=sha)
        return result
