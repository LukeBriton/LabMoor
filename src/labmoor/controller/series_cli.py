"""Explicit local selection and resume of approved numeric files. Paths stay in this process."""

from __future__ import annotations

import argparse
import base64
import binascii
import os
import re
import tempfile
from collections.abc import Callable
from pathlib import Path
from typing import TypeVar

from ..private import Problem, Record, decode, digest, encode, local_file, require
from ..snapshot import policy
from . import client, cohort, identity, series, series_codec

Parser = TypeVar("Parser", bound=argparse.ArgumentParser)
CHUNK = series.CHUNK
MIN_PART = series.MIN_CHUNK
MAX_PARTS = (series_codec.MAX_BYTES + MIN_PART - 1) // MIN_PART
MAX_DESIGN = 32 * 1024
MAX_COMPARISON = 128 * 1024
CONTROL = {"series-pause": "PAUSED", "series-resume": "RECEIVING", "series-cancel": "CANCELLED"}
READ = {
    "series-list": ("before", "limit"),
    "series-info": ("series",),
    "series-data": ("series", "after", "limit"),
    "series-curve": ("series", "segment", "split", "metric"),
}


def register(commands: argparse._SubParsersAction[Parser]) -> None:
    for name, description in (
        ("series-cohort", "compare matched seeds or folds at one step"),
        ("series-select", "select steps on validation and describe paired test scores"),
    ):
        group = commands.add_parser(name, help=description)
        group.add_argument("--json", action="store_true", help=argparse.SUPPRESS)
        source = group.add_mutually_exclusive_group(required=True)
        source.add_argument("--design", type=Path, help="private local UTF-8 JSON design")
        source.add_argument(
            "--verify", type=Path, help="replay a complete GUI or CLI evidence file"
        )
        group.add_argument(
            "--reviewed", help="preview digest after checking assignments and sources"
        )

    compare = commands.add_parser("series-compare", help="review two measurements at exact steps")
    compare.add_argument("--json", action="store_true", help=argparse.SUPPRESS)
    for side in ("baseline", "candidate"):
        compare.add_argument("--" + side, required=True, help="ready measurement ID")
        compare.add_argument("--" + side + "-segment", type=int, required=True)
    compare.add_argument("--split", choices=series_codec.SPLITS, required=True)
    compare.add_argument("--metric", choices=series_codec.METRICS, required=True)
    compare.add_argument("--reviewed", help="preview digest after confirming comparable meanings")
    compare.add_argument("--after", type=int, help="last step returned, including zero")
    compare.add_argument("--from-step", type=int, help="first step to include, or the next one")
    compare.add_argument("--limit", type=int, help="1–100 rows (requires review)")
    compare.add_argument("--export", help="reviewed comparison evidence to publish both files")

    for name in ("series-import", "series-export", *READ, *CONTROL):
        op = commands.add_parser(name, help="local numeric measurements (operator only)")
        op.add_argument("--json", action="store_true", help=argparse.SUPPRESS)
        if name != "series-list":
            op.add_argument("--series", required=name != "series-import", help="existing series ID")
        if name in CONTROL or name == "series-import":
            op.add_argument("--request", required=name in CONTROL, help="32-hex ID for this write")
        if name in CONTROL:
            op.add_argument("--revision", type=int, required=True)
        if name == "series-import":
            op.add_argument("--file", type=Path, required=True, help="one local UTF-8 file")
            op.add_argument("--format", choices=("csv", "jsonl"), required=True)
            op.add_argument("--label", required=True, help="private non-sensitive label")
            op.add_argument("--accept", help="reviewed SHA-256, omit for local preview only")
            op.add_argument("--max-parts", type=int, help=f"stop after 1 to {MAX_PARTS} parts")
        if name == "series-export":
            op.add_argument("--out", type=Path, required=True, help="new file in a private folder")
        if name in ("series-list", "series-data"):
            op.add_argument("--limit", type=int)
            op.add_argument("--before" if name == "series-list" else "--after", type=int)
        if name == "series-curve":
            op.add_argument("--segment", type=int, required=True)
            op.add_argument("--split", choices=series_codec.SPLITS, required=True)
            op.add_argument("--metric", choices=series_codec.METRICS, required=True)


def _path(home: Path, selected: Path, *, output: bool) -> Path:
    path = local_file(selected).absolute()
    require(path.name and ".." not in path.parts, "UNSAFE_PATH", 3)
    if os.name == "nt":
        require(
            all(
                ":" not in p
                and p.rstrip(". ") == p
                and not policy.RESERVED.fullmatch(p.split(".")[0].rstrip())
                for p in path.parts[1:]
            ),
            "UNSAFE_PATH",
            3,
        )
    policy.tree(path.parent)
    require(
        not path.is_relative_to(home)
        and not any(
            os.path.lexists(folder / marker)
            for folder in path.parents
            for marker in ("controller.json", "controller.local.json")
        ),
        "UNSAFE_PATH",
        3,
    )
    if output:
        identity.private(path.parent, directory=True)
        require(not os.path.lexists(path), "OUTPUT_EXISTS", 3)
    return path


def _item(home: Path, key: str) -> Record:
    reply = client.call(home, "series-info", {"series": key})
    item = reply.get("series")
    if isinstance(item, dict) and item.get("id") == key:
        return item
    raise Problem("INVALID_RESPONSE", 4)


def _matches(item: Record, meta: Record) -> bool:
    return all(item.get(k) == v for k, v in meta.items())


def _create(home: Path, meta: Record, request: str) -> str:
    try:
        reply = client.call(home, "series-create", dict(meta, request=request))
    except Problem as exc:
        if exc.status != 4:
            raise
        # Matching content after a lost reply is not proof that *this* decision created it.
        page: Record = {"limit": 50}
        for _ in range(3):
            listing = client.call(home, "series-list", page)
            for item in listing["items"]:
                if item["state"] != "CANCELLED" and _matches(item, meta):
                    raise Problem("SERIES_CONFIRM_CREATE", 4) from None
            if listing["next"] is None:
                break
            page["before"] = listing["next"]
        raise Problem("SERIES_UNCONFIRMED", 4) from None
    return identity.identifier(reply["series"]["id"])


def _part(data: bytes, offset: int) -> bytes:
    require(0 <= offset < len(data) and (not offset or data[offset - 1] == 10), "SERIES_CHANGED", 3)
    end = offset + CHUNK
    if end < len(data):
        end = data.rfind(b"\n", offset, end) + 1
        require(end >= offset + MIN_PART, "SERIES_LINE")
    return data[offset:end]


def _upload(home: Path, args: argparse.Namespace) -> Record:
    label = identity.label(args.label)
    path = _path(home, args.file, output=False)
    require(policy.plain(path).st_size <= series_codec.MAX_BYTES, "SERIES_LIMIT")
    data = policy.stable(path, series_codec.MAX_BYTES)
    points = series_codec.parse(data, args.format)
    meta = dict(label=label, format=args.format, size=len(data), sha256=policy.hash_bytes(data))
    limit = MAX_PARTS if args.max_parts is None else identity.number(args.max_parts, 1, MAX_PARTS)
    if args.accept is None:
        return dict(
            preview=dict(
                **meta,
                summary=series_codec.summarize(points),
                retains_source=True,
                retains_received_on_cancel=True,
            )
        )
    require(args.accept == meta["sha256"], "SERIES_DIGEST", 3)
    request = identity.identifier(args.request)
    key = (
        identity.identifier(args.series)
        if args.series is not None
        else _create(home, meta, request)
    )
    # A replay of create returns the original receipt, never the current cursor.
    current = _item(home, key)
    require(_matches(current, meta), "SERIES_CHANGED", 3)
    require(current["state"] in ("RECEIVING", "QUEUED", "READY"), "SERIES_CONFLICT", 3)
    parts = 0
    reconciled = False
    if args.series is None and current["received"]:
        # Reselecting an existing transfer requires the explicit ID.
        return dict(series=current, request=request, parts=0, reconciled=False)
    while current["state"] == "RECEIVING" and parts < limit:
        offset, revision = current["received"], current["revision"]
        chunk = _part(data, offset)
        params = dict(
            series=key,
            revision=revision,
            offset=offset,
            data=base64.b64encode(chunk).decode("ascii"),
            request=digest(["series-append", request, key, revision, offset])[:32],
        )
        try:
            current = client.call(home, "series-append", params)["series"]
        except Problem as exc:
            if exc.status != 4:
                raise
            current = _item(home, key)
            reconciled = True
        end = offset + len(chunk)
        states = ("QUEUED", "READY") if end == len(data) else ("RECEIVING",)
        require(
            current["id"] == key
            and _matches(current, meta)
            and current["received"] == end
            and current["state"] in states
            and current["revision"] == revision + (2 if current["state"] == "READY" else 1),
            "SERIES_UNCONFIRMED",
            4,
        )
        parts += 1
        if reconciled:
            break
    return dict(series=current, request=request, parts=parts, reconciled=reconciled)


def _control(home: Path, args: argparse.Namespace) -> Record:
    key = identity.identifier(args.series)
    request = identity.identifier(args.request)
    revision = identity.number(args.revision, 0, 2**53 - 1)
    params = dict(series=key, request=request, revision=revision)
    try:
        reply = client.call(home, args.operation, params)
    except Problem as exc:
        if exc.status != 4:
            raise
        item = _item(home, key)
        require(
            item["revision"] == revision + 1 and item["state"] == CONTROL[args.operation],
            "SERIES_UNCONFIRMED",
            4,
        )
        return dict(series=item, request=request, reconciled=True)
    return dict(reply, request=request)


def _bytes(home: Path, key: str, item: Record) -> bytes:
    size = identity.number(item.get("size"), 1, series_codec.MAX_BYTES)
    data = bytearray()
    for _ in range(MAX_PARTS):
        offset = len(data)
        reply = client.call(home, "series-source", dict(series=key, offset=offset))
        raw = reply.get("data")
        if not isinstance(raw, str) or not 0 < len(raw) <= 4 * CHUNK // 3:
            raise Problem("SERIES_DIGEST", 5)
        try:
            chunk = base64.b64decode(raw, validate=True)
        except (ValueError, binascii.Error):
            raise Problem("SERIES_DIGEST", 5) from None
        end = offset + len(chunk)
        require(
            type(reply.get("offset")) is int
            and reply["offset"] == offset
            and len(chunk) == min(CHUNK, size - offset)
            and base64.b64encode(chunk).decode("ascii") == raw
            and policy.hash_bytes(chunk) == reply.get("sha256")
            and "next" in reply
            and (
                reply["next"] is None
                if end == size
                else type(reply["next"]) is int and reply["next"] == end
            ),
            "SERIES_DIGEST",
            5,
        )
        data.extend(chunk)
        if end == size:
            break
    require(len(data) == size and policy.hash_bytes(data) == item.get("sha256"), "SERIES_DIGEST", 5)
    return bytes(data)


def _export(home: Path, args: argparse.Namespace) -> Record:
    key = identity.identifier(args.series)
    output = _path(home, args.out, output=True)
    item = _item(home, key)
    require(item["state"] == "READY", "SERIES_NOT_READY", 3)
    data = _bytes(home, key, item)
    with tempfile.TemporaryDirectory(prefix=".lm-series-", dir=output.parent) as tmp:
        stage = Path(tmp) / "payload"
        with os.fdopen(os.open(stage, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), "wb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        require(policy.stable(stage, len(data)) == data, "SERIES_DIGEST", 5)
        _path(home, output, output=True)
        try:
            if os.name == "nt":
                stage.rename(output)
            else:
                os.link(stage, output)
                stage.unlink()
        except FileExistsError:
            raise Problem("OUTPUT_EXISTS", 3) from None
        policy.durable(output.parent)
    return dict(size=len(data), sha256=item["sha256"], verified=True)


def _verify_comparison(
    home: Path, raw: bytes, action: str, fmt: str, validate: Callable[[object], list[str]]
) -> Record:
    """Compare a private download to an independent replay from this controller's sources."""
    changed = "SELECTION_CHANGED" if action == "series-select" else "COHORT_CHANGED"
    try:
        packet = decode(raw, changed)
        if "ok" in packet:
            require(packet.pop("ok") is True, changed, 3)
        require(set(packet) == {"preview", "result"}, changed, 3)
        preview, result = packet["preview"], packet["result"]
        require(type(preview) is dict and type(result) is dict, changed, 3)
        design = preview["design"]
        ids = validate(design)
        reviewed = preview["digest"]
        evidence = result["evidence"]
        require(
            preview["format"] == fmt
            and reviewed == digest({k: v for k, v in preview.items() if k != "digest"})
            and evidence
            == digest(
                dict(preview=preview, result={k: v for k, v in result.items() if k != "evidence"})
            ),
            changed,
            3,
        )
        expected = encode(packet)
    except (Problem, KeyError, TypeError, ValueError, OverflowError, RecursionError):
        raise Problem(changed, 3) from None
    # A self-consistent file alone cannot establish a source, choice or outcome.
    actual = client.call(home, action, dict(design=design, reviewed=reviewed))
    require(encode(actual) == expected and type(result.get("common")) is list, changed, 3)
    return dict(
        verified=True,
        digest=reviewed,
        evidence=evidence,
        sources=len(ids),
        common=len(result["common"]),
    )


def _comparison(home: Path, args: argparse.Namespace) -> Record:
    from . import selection

    if args.operation == "series-select":
        validate, fmt = selection.design, selection.FORMAT
    else:
        validate, fmt = cohort.design, cohort.FORMAT

    # Never forward file paths, undeclared fields or unrelated JSON to a running service.
    if args.verify is not None:
        require(args.reviewed is None, "INVALID_REQUEST")
        path = _path(home, args.verify, output=False)
        require(policy.plain(path).st_size <= MAX_COMPARISON, "FILE_LIMIT")
        return _verify_comparison(
            home, policy.stable(path, MAX_COMPARISON), args.operation, fmt, validate
        )
    path = _path(home, args.design, output=False)
    require(policy.plain(path).st_size <= MAX_DESIGN, "FILE_LIMIT")
    raw = policy.stable(path, MAX_DESIGN)
    try:
        design = decode(raw, "INVALID_REQUEST")
    except Problem:
        raise Problem("INVALID_REQUEST") from None
    validate(design)
    query: Record = dict(design=design)
    if args.reviewed is not None:
        require(re.fullmatch("[0-9a-f]{64}", args.reviewed), "INVALID_REQUEST")
        query["reviewed"] = args.reviewed
    return client.call(home, args.operation, query)


def execute(home: Path, args: argparse.Namespace) -> Record:
    name = args.operation
    if name in ("series-cohort", "series-select"):
        return _comparison(home, args)
    if name == "series-compare":
        from . import alignment_view

        keys = alignment_view.SELECT.split() + ["reviewed", "after", "from_step", "limit"]
        query = {k: getattr(args, k) for k in keys if getattr(args, k) is not None}
        if args.export is not None:
            query["evidence"] = args.export
            name = "series-compare-export"
        return client.call(home, name, query)
    if name == "series-import":
        return _upload(home, args)
    if name == "series-export":
        return _export(home, args)
    if name in CONTROL:
        return _control(home, args)
    require(name in READ, "UNSUPPORTED_OPERATION")
    params = {k: getattr(args, k) for k in READ[name] if getattr(args, k) is not None}
    return client.call(home, name, params)
