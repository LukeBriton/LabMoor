"""Offline report projections for the paired operator and local research CLI."""

from __future__ import annotations

import argparse
import base64
import re
from pathlib import Path

from ..controller import series_files
from ..private import Problem, Record, encode, local_file, require
from . import report_library, report_series, reporting

CATALOG = "report-series"
PREVIEW = "report-series-preview"
READ = "report-series-read"
ACTIONS = (CATALOG, PREVIEW, READ)
CHUNK = 48 * 1024
INVALID = "INVALID_REQUEST"
CHANGED = "REPORT_SERIES_CHANGED"
_FILES = series_files.Files(
    "REPORT_SERIES", reporting.MAX_REPORT, report_series.INDEX, report_series.OUTPUT, "index"
)


def _trusted(home: Path, args: Record, *, preview: bool) -> tuple[Record, bytes]:
    report_series.validate(args, preview=preview)
    root = local_file(home).absolute()
    require(".." not in root.parts, "INVALID_ROOT", 3)
    return reporting.restore(root, args["report"])


def _bounded(result: Record) -> Record:
    require(len(encode(result)) <= report_library.RESPONSE_LIMIT, "REPORT_LIMIT", 3)
    return result


def _pin(value: object) -> bool:
    return type(value) is str and bool(re.fullmatch("[a-f0-9]{64}", value))


def _convert(home: Path, args: Record) -> tuple[Record, dict[str, bytes]]:
    report, table = _trusted(home, args, preview=True)
    preview, files = report_series.convert(report, table, args)
    return _bounded(preview), files


def inspect(home: Path, action: str, args: Record) -> Record:
    """No browser-provided file names. Every block comes from a newly verified snapshot."""
    require(type(args) is dict and action in ACTIONS, INVALID)
    if action == CATALOG:
        report, table = _trusted(home, args, preview=False)
        return _bounded(report_series.catalog(report, table, args))
    if action == PREVIEW:
        return _convert(home, args)[0]

    query = dict(args)
    part, offset, pin = (query.pop(field, None) for field in ("part", "offset", "digest"))
    require(
        part in ("index", "output")
        and type(part) is str
        and type(offset) is int
        and 0 <= offset < report_series.MAX_INDEX
        and offset % CHUNK == 0
        and _pin(pin),
        INVALID,
    )
    preview, files = _convert(home, query)
    require(preview["digest"] == pin, CHANGED, 3)
    meta = preview[part]
    data = files[meta["file"]]
    require(offset < len(data), INVALID)
    block = data[offset : offset + CHUNK]
    end = offset + len(block)
    return _bounded(
        dict(
            format=report_series.FORMAT,
            digest=pin,
            part=part,
            offset=offset,
            bytes=len(data),
            sha256=meta["sha256"],
            data=base64.b64encode(block).decode("ascii"),
            next=end if end < len(data) else None,
        )
    )


def _deliver(home: Path, query: Record, pin: str, path: Path, *, verify: bool) -> Record:
    preview, files = _convert(home, query)
    require(pin == preview["digest"], CHANGED, 3)
    try:
        target = series_files.destination(path)
        if verify:
            try:
                series_files.verify(target, preview, files, _FILES)
            except (Problem, OSError):
                raise Problem(CHANGED, 3) from None
        # Guard against a changed report while resolving or verifying the output.
        again, content = _convert(home, query)
        require(again == preview and content == files, CHANGED, 3)
        if verify:
            return dict(series=preview, verified=True)
        series_files.publish(target, files, _FILES)
        return dict(series=preview, written=True)
    except FileExistsError:
        error = Problem("OUTPUT_EXISTS", 3)
    except (OSError, ValueError):
        error = Problem("LOCAL_IO", 5)
    raise error


def run(home: Path, args: argparse.Namespace) -> Record:
    query: Record = dict(report=args.report, experiment=args.experiment)
    target = args.output if args.output is not None else args.check
    if args.axis is None:
        require(
            args.column is None
            and args.allow_limited is None
            and target is None
            and args.expect is None,
            INVALID,
        )
        return dict(series=inspect(home, CATALOG, query))
    require(args.column and len(args.column) <= 8, INVALID)
    columns = []
    for spec in args.column:
        require(spec.count("=") == 1, INVALID)
        field, split = spec.split("=")
        columns.append(dict(field=field, split=split))
    query.update(axis=args.axis, columns=columns, allow_limited=bool(args.allow_limited))
    if target is None:
        require(args.expect is None, INVALID)
        return dict(series=inspect(home, PREVIEW, query))
    require(_pin(args.expect), INVALID)
    return _deliver(home, query, args.expect, target, verify=args.check is not None)
