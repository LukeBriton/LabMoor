"""Private, deterministic comparison files. No caller-provided directory names."""

from __future__ import annotations

import csv
import io
import re
from pathlib import Path

from ..private import Record, require
from ..snapshot import policy
from . import alignment, identity, reports

MAX_DIRECTORIES = 32
MAX_BYTES = 96 * 1024**2
TABLE = "aligned.csv"
PROOF = "comparison.json"
LIMIT = "COMPARISON_EXPORT_LIMIT"


def _columns(row: Record | None) -> tuple[object, ...]:
    if row is None:
        return (None,) * 4
    return row["line"], row["offset"], row["length"], row["value"]


def _csv(rows: list[Record]) -> bytes:
    stream = io.StringIO(newline="")
    writer = csv.writer(stream, lineterminator="\r\n")
    writer.writerow(
        [
            "index",
            "step",
            "baseline_line",
            "baseline_offset",
            "baseline_length",
            "baseline",
            "candidate_line",
            "candidate_offset",
            "candidate_length",
            "candidate",
            "delta",
        ]
    )
    for row in rows:
        writer.writerow(
            [
                row["index"],
                row["step"],
                *_columns(row["baseline"]),
                *_columns(row["candidate"]),
                row["delta"],
            ]
        )
    return stream.getvalue().encode("ascii")


def _space(base: Path, evidence: str, files: dict[str, bytes]) -> None:
    # Charge the full new pair once, even when recovering a partially published pair.
    total = sum(map(len, files.values()))
    count = 1
    require(total <= MAX_BYTES, LIMIT, 3)
    for directory in base.iterdir():
        require(re.fullmatch(r"[0-9a-f]{64}", directory.name), "REPORT_FILE_CHANGED", 5)
        identity.private(directory, directory=True)
        if directory.name == evidence:
            reports._existing(directory, files, complete=False)
            continue
        count += 1
        require(count <= MAX_DIRECTORIES, LIMIT, 3)
        for child in directory.iterdir():
            require(child.name in files, "REPORT_FILE_CHANGED", 5)
            identity.private(child)
            total += policy.plain(child).st_size
            require(total <= MAX_BYTES, LIMIT, 3)


def publish(root: identity.Root, preview: Record, comparison: Record, rows: list[Record]) -> Record:
    raw = alignment.evidence_bytes(preview, comparison, rows)
    evidence = policy.hash_bytes(raw)
    require(evidence == comparison["evidence"], "COMPARISON_CHANGED", 5)
    files = {TABLE: _csv(rows), PROOF: raw}
    identity.private(root.home, directory=True)
    base = policy.folder(root.home, "comparisons")
    identity.private(base, directory=True)
    _space(base, evidence, files)
    path = policy.folder(base, evidence)
    identity.private(path, directory=True)
    reports._existing(path, files, complete=False)
    for name, body in files.items():
        policy.publish(path / name, body)
    reports._existing(path, files, complete=True)
    return dict(
        evidence=evidence,
        directory=path.relative_to(root.home).as_posix(),
        json=reports._metadata(PROOF, raw),
        csv=reports._metadata(TABLE, files[TABLE]),
    )
