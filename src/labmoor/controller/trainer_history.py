"""Project a bounded Trainer history into the existing numeric JSONL format."""

from __future__ import annotations

import json
import math
import re
from decimal import Decimal, InvalidOperation

from ..private import Problem, Record, digest, encode, require
from ..snapshot.policy import hash_bytes
from . import series_codec

FORMAT = "trainer-history-1"
OUTPUT = "measurements.jsonl"
INDEX = "provenance.json"
MAX_SOURCE = 4 * 1024**2
MAX_RECORDS = 16384
_MAX_INT = 2**53 - 1
_SPLITS = {
    "train": {"loss": "loss", "learning_rate": "lr"},
    "val": {"eval_loss": "loss", "eval_accuracy": "accuracy", "eval_f1": "f1", "eval_uar": "uar"},
}
_KNOWN = {"step", "epoch", *_SPLITS["train"], *_SPLITS["val"]}
_STRUCTURAL = re.compile(rb'\\.|["{}\[\],]')
_ZERO = re.compile(r"-?0(?:\.0+)?(?:[Ee][+-]?[0-9]+)?")


class _Number(str):
    """Only unquoted number tokens from the JSON decoder may be emitted as numbers."""


def _number(token: str) -> _Number:
    require(len(token) <= 64, "TRAINER_NUMBER")
    value = float(token)
    require(math.isfinite(value) and (value != 0 or _ZERO.fullmatch(token)), "TRAINER_NUMBER")
    return _Number(token)


def _unique(pairs: list[tuple[str, object]]) -> Record:
    result = dict(pairs)
    require(len(result) == len(pairs), "TRAINER_DUPLICATE")
    return result


def _bound(data: bytes) -> None:
    # Bound depth and allocations before decoding, even inside discarded callback metadata.
    depth = items = 0
    quoted = False
    for match in _STRUCTURAL.finditer(data):
        token = match[0]
        if token == b'"':
            quoted = not quoted
        elif not quoted:
            if token in (b"{", b"[", b","):
                items += 1
                depth += token != b","
                require(depth <= 32 and items <= 262144, "TRAINER_LIMIT")
            elif token in (b"}", b"]"):
                depth -= 1
                require(depth >= 0, "TRAINER_FORMAT")


def _history(data: bytes) -> tuple[list[Record], int]:
    require(type(data) is bytes and len(data) <= MAX_SOURCE, "TRAINER_LIMIT")
    _bound(data)
    try:
        state = json.loads(
            data.decode("utf-8"),
            object_pairs_hook=_unique,
            parse_constant=_number,
            parse_int=_number,
            parse_float=_number,
        )
    except (ValueError, RecursionError):
        # JSONDecodeError retains the entire original document. Do not chain it.
        state = None
    require(type(state) is dict and type(state.get("log_history")) is list, "TRAINER_FORMAT")
    history: list[Record] = state["log_history"]
    require(len(history) <= MAX_RECORDS, "TRAINER_LIMIT")
    require(all(type(entry) is dict for entry in history), "TRAINER_FORMAT")
    return history, len(state) - 1


def _step(raw: object) -> int | None:
    if raw is None:
        return None
    if type(raw) is not _Number or not raw.isdecimal():
        raise Problem("TRAINER_STEP")
    step = int(raw)
    require(step <= _MAX_INT, "TRAINER_STEP")
    return step


def _epoch(raw: object) -> Decimal | None:
    if raw is None:
        return None
    if type(raw) is not _Number:
        raise Problem("TRAINER_NUMBER")
    try:
        value = Decimal(raw)
    except InvalidOperation:
        pass
    else:
        require(not value.is_signed() and value <= _MAX_INT, "TRAINER_NUMBER")
        return value
    raise Problem("TRAINER_NUMBER")


def _measurements(entry: Record, omit_zero_lr: bool) -> tuple[dict[str, list[str]], bool]:
    result: dict[str, list[str]] = {}
    omitted = False
    for split, mapping in _SPLITS.items():
        for field, name in mapping.items():
            token = entry.get(field)
            if token is not None:
                require(type(token) is _Number, "TRAINER_NUMBER")
                # Inspect the decimal significand, never a rounded float or a quoted string.
                if omit_zero_lr and name == "lr" and _ZERO.fullmatch(token):
                    omitted = True
                    continue
                result.setdefault(split, []).append(f'"{name}":{token}')
    return result, omitted


def _project(
    history: list[Record], starts: list[int], omit_zero_lr: bool
) -> tuple[bytes, list[int], Record]:
    require(
        len(starts) < series_codec.MAX_GROUPS
        and all(type(n) is int and 1 < n <= len(history) for n in starts)
        and starts == sorted(set(starts)),
        "TRAINER_RESTART",
    )
    ignored = dict(records=0, fields=0, fractional_epochs=0, null_values=0)
    if omit_zero_lr:
        ignored["zero_lr"] = 0
    segment = 0
    previous = -1
    last_epoch = Decimal(0)
    output = bytearray()
    records: list[int] = []
    for index, entry in enumerate(history, 1):
        require(not {"segment", "split"}.intersection(entry), "TRAINER_FIELDS")
        ignored["fields"] += len(entry.keys() - _KNOWN)
        ignored["null_values"] += sum(entry[key] is None for key in entry.keys() & _KNOWN)
        step = _step(entry.get("step"))
        epoch = _epoch(entry.get("epoch"))
        fractional = epoch is not None and epoch != epoch.to_integral_value()
        ignored["fractional_epochs"] += int(fractional)
        rows, omitted = _measurements(entry, omit_zero_lr)
        if omitted:
            ignored["zero_lr"] += 1
        if not rows:
            require(index not in starts, "TRAINER_RESTART")
            ignored["records"] += 1
            continue
        if step is None:
            raise Problem("TRAINER_STEP")
        if index in starts:
            require(records, "TRAINER_RESTART")
            segment += 1
            previous, last_epoch = -1, Decimal(0)
        require(step >= previous, "TRAINER_ORDER")
        previous = step
        suffix = ""
        if epoch is not None:
            require(epoch >= last_epoch, "TRAINER_ORDER")
            last_epoch = epoch
            if not fractional:
                suffix = f',"epoch":{int(epoch)}'
        for split, values in rows.items():
            prefix = f'{{"step":{step},"segment":{segment},"split":"{split}"{suffix},'
            output.extend((prefix + ",".join(values) + "}\n").encode("ascii"))
            records.append(index)
            require(
                len(records) <= series_codec.MAX_ROWS and len(output) <= series_codec.MAX_BYTES,
                "SERIES_LIMIT",
            )
    return bytes(output), records, ignored


def _groups(points: list[Record]) -> list[Record]:
    """Show coverage without disclosing measurement values or source counters."""
    return [
        dict(
            segment=group["segment"],
            split=group["split"],
            rows=group["rows"],
            counts={name: metric["n"] for name, metric in group["metrics"].items()},
        )
        for group in series_codec.summarize(points)["groups"]
    ]


def convert(
    data: bytes, starts: list[int], *, omit_zero_lr: bool = False
) -> tuple[Record, dict[str, bytes]]:
    """Build a deterministic review and its two files entirely in memory."""
    require(type(omit_zero_lr) is bool, "INVALID_REQUEST")
    history, other = _history(data)
    output, records, ignored = _project(history, starts, omit_zero_lr)
    # Use the actual import parser to check original decimal bounds, ordering and limits.
    points = series_codec.parse(output, "jsonl")
    preview: Record = dict(
        format=FORMAT,
        source=dict(size=len(data), sha256=hash_bytes(data), records=len(history)),
        mapping=dict(
            step="integer",
            epoch="integral_only",
            train=dict(_SPLITS["train"]),
            val=dict(_SPLITS["val"]),
            units=dict(
                loss="nonnegative", lr="positive", accuracy="ratio", f1="ratio", uar="ratio"
            ),
        ),
        restart_at=list(starts),
        ignored=dict(ignored, top_level_fields=other),
        groups=_groups(points),
        output=dict(file=OUTPUT, size=len(output), sha256=hash_bytes(output), rows=len(points)),
    )
    if omit_zero_lr:
        preview["mapping"]["omit_zero_lr"] = True
    lines = [
        dict(line=point["line"], record=index, sha256=point["sha256"])
        for point, index in zip(points, records, strict=True)
    ]
    proof = encode(dict(preview, lines=lines))
    preview["provenance"] = dict(file=INDEX, size=len(proof), sha256=hash_bytes(proof))
    preview["digest"] = digest(preview)
    return preview, {INDEX: proof, OUTPUT: output}
