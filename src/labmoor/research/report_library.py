"""Offline discovery is only a locator. Every result comes from a fresh audited restore."""

from __future__ import annotations

import os
import re
from pathlib import Path

from ..execution import codec
from ..private import Problem, Record, decode, encode, local_file, require
from ..snapshot import policy
from . import evidence, measurement, offline, reporting

FORMAT = "research-report-library-1"
RESPONSES = {
    "report-list": "reports",
    "report-show": "report",
    "report-rows": "rows",
    "report-curve": "curve",
}
OPTIONS = {
    "report-list": ("after", "limit"),
    "report-show": (),
    "report-rows": ("after", "limit"),
    "report-curve": (),
}
INDEX_LIMIT = 4096
DOCUMENT_LIMIT = 512 * 1024
RESPONSE_LIMIT = 120 * 1024
_KEY = re.compile("[0-9a-f]{64}")
_INVALID = "INVALID_REQUEST"


def _positive(value: object, maximum: int, *, low: int = 1) -> bool:
    return type(value) is int and low <= value <= maximum


def _key(value: object) -> bool:
    return type(value) is str and bool(_KEY.fullmatch(value))


def _validate(action: str, args: Record) -> None:
    require(type(action) is str and action in RESPONSES and type(args) is dict, _INVALID)
    if action == "report-list":
        require(set(args) <= set(OPTIONS[action]), _INVALID)
        require("after" not in args or _key(args["after"]), _INVALID)
        require(_positive(args.get("limit", 6), 12), _INVALID)
        return
    required = {"report"}
    if action != "report-show":
        required.add("experiment")
        require(_positive(args.get("experiment"), 4), _INVALID)
    if action == "report-rows":
        require(_positive(args.get("limit", 12), 32), _INVALID)
        require(_positive(args.get("after", 0), measurement.HISTORY + 1, low=0), _INVALID)
    if action == "report-curve":
        required.add("field")
        field = args.get("field")
        require(type(field) is str and 1 <= len(field) <= 64, _INVALID)
    require(required <= args.keys() <= required.union(OPTIONS[action]), _INVALID)
    require(_key(args["report"]), _INVALID)


def _entry(folder: Path, key: str) -> Record:
    """Check only the header and file identities, never read or trust a score here."""
    directory = folder / key
    try:
        raw = policy.stable(directory / reporting.JSON_NAME, DOCUMENT_LIMIT)
        require(policy.hash_bytes(raw) == key, "REPORT_FILE_CHANGED", 3)
        saved = decode(raw)
        schema = saved["schema"]
        require(schema in (reporting.SCHEMA, reporting.MIXED_SCHEMA, reporting.COMPARISON_SCHEMA))
        experiments = saved["experiments"]
        require(type(experiments) is list and 1 <= len(experiments) <= 4)
        heads: list[Record] = []
        runs: set[str] = set()
        for index, entry in enumerate(experiments, 1):
            require(type(entry) is dict and type(entry["index"]) is int and entry["index"] == index)
            run = entry["run"]
            codec.uuid(run)
            require(run not in runs and entry["execution"] in evidence.TERMINAL)
            runs.add(run)
            codec.timestamp(entry["finished_at"])
            heads.append(
                dict(run=run, execution=entry["execution"], finished_at=entry["finished_at"])
            )
        metadata = saved["csv"]
        codec.fields(metadata, "file sha256 rows bytes")
        codec.sha(metadata["sha256"])
        require(metadata["file"] == reporting.CSV_NAME)
        require(_positive(metadata["rows"], len(heads) * (measurement.HISTORY + 1), low=0))
        require(_positive(metadata["bytes"], reporting.MAX_REPORT - len(raw)))
        require(policy.plain(directory / reporting.CSV_NAME).st_size == metadata["bytes"])
        return dict(
            sha256=key, state="FILES_ONLY", schema=schema, rows=metadata["rows"], experiments=heads
        )
    except (
        Problem,
        OSError,
        KeyError,
        IndexError,
        TypeError,
        ValueError,
        OverflowError,
        RecursionError,
    ):
        return dict(sha256=key, state="UNAVAILABLE", schema=None, rows=None, experiments=[])


def _listing(home: Path, args: Record) -> Record:
    # A missing or unreadable ledger must not be interpreted as an empty shelf.
    with offline.view(home):
        pass
    folder = home / "research" / "reports"
    try:
        policy.tree(folder)
    except FileNotFoundError:
        return dict(format=FORMAT, items=[], total=0, skipped=0, next=None)
    identity = policy.identity(policy.plain(folder, directory=True))
    keys: list[str] = []
    skipped = 0
    with os.scandir(folder) as entries:
        for entry in entries:
            require(len(keys) + skipped < INDEX_LIMIT, "REPORT_INDEX_LIMIT", 3)
            if _key(entry.name):
                keys.append(entry.name)
            else:
                skipped += 1
    limit = args.get("limit", 6)
    after = args.get("after", "")
    pending = sorted(key for key in keys if key > after)
    page = [_entry(folder, key) for key in pending[:limit]]
    policy.tree(folder)
    require(
        identity == policy.identity(policy.plain(folder, directory=True)),
        "REPORT_INDEX_UNAVAILABLE",
        3,
    )
    return dict(
        format=FORMAT,
        items=page,
        total=len(keys),
        skipped=skipped,
        next=pending[limit - 1] if len(pending) > limit else None,
    )


def inspect(home: Path, action: str, args: Record) -> Record:
    _validate(action, args)
    root = local_file(home).absolute()
    require(".." not in root.parts, "INVALID_ROOT", 3)
    if action == "report-list":
        try:
            result = _listing(root, args)
        except OSError as exc:
            raise Problem("REPORT_INDEX_UNAVAILABLE", 3) from exc
    else:
        from . import report_projection

        report, table = reporting.restore(root, args["report"])
        result = report_projection.project(action, args, report, table)
    require(len(encode(result)) <= RESPONSE_LIMIT, "REPORT_LIMIT", 3)
    return result
