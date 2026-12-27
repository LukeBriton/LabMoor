"""Project sparse Lightning CSV records into numeric JSONL with per-field provenance."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from decimal import Decimal
from io import BytesIO

from ..private import Problem, Record, digest, encode, require
from ..snapshot.policy import hash_bytes
from . import series_codec, trainer_history

FORMAT = "lightning-csv-1"
OUTPUT = "measurements.jsonl"
INDEX = "provenance.json"
MAX_SOURCE = 4 * 1024**2
MAX_INDEX = 8 * 1024**2
MAX_LINE = 16 * 1024
MAX_RECORDS = 16384
MAX_COLUMNS = 128

_CONTROL = re.compile(r"[\x00-\x1f\x7f-\x9f]")
# A quoted field only admits doubled internal quotes. An unquoted one admits none.
_CELL = re.compile(r'(?:"((?:[^"]|"")*+)"|([^",]*+))(,|\Z)')
_MAP = re.compile(r"([1-9][0-9]{0,2}):([a-z]+):([a-z0-9_]+)")
_METRICS = set(series_codec.METRICS) - {"epoch"}
_DEFAULTS = {
    split + separator + name: (split, "accuracy" if name == "acc" else name)
    for split in series_codec.SPLITS
    for separator in ("_", "/")
    for name in _METRICS | {"acc"}
}
_DEFAULTS["lr"] = ("train", "lr")


def _cells(raw: bytes) -> list[str]:
    require(len(raw) <= MAX_LINE, "LIGHTNING_LIMIT")
    body = raw[:-2] if raw.endswith(b"\r\n") else raw.removesuffix(b"\n")
    try:
        text = body.decode("utf-8")
    except UnicodeDecodeError:
        # Do not retain an exception carrying the input bytes.
        text = ""
    require(text.strip() and not _CONTROL.search(text), "LIGHTNING_FORMAT")
    cells: list[str] = []
    pos = 0
    while True:
        require(len(cells) < MAX_COLUMNS, "LIGHTNING_LIMIT")
        match = _CELL.match(text, pos)
        if match is None:
            raise Problem("LIGHTNING_FORMAT")
        quoted, plain, comma = match.groups()
        cells.append(quoted.replace('""', '"') if quoted is not None else plain)
        if not comma:
            return cells
        pos = match.end()


def _columns(header: list[str], mappings: list[str] | None) -> list[Record]:
    selected: dict[int, tuple[str, str]] = {}
    if mappings is None:
        for column, name in enumerate(header, 1):
            if name in _DEFAULTS:
                selected[column] = _DEFAULTS[name]
    else:
        require(type(mappings) is list and len(mappings) <= MAX_COLUMNS, "LIGHTNING_MAPPING")
        for spec in mappings:
            require(type(spec) is str and len(spec) <= 32, "LIGHTNING_MAPPING")
            match = _MAP.fullmatch(spec)
            if match is None:
                raise Problem("LIGHTNING_MAPPING")
            number, split, metric = match.groups()
            column = int(number)
            require(
                column <= len(header)
                and column not in selected
                and header[column - 1] not in ("step", "epoch")
                and split in series_codec.SPLITS
                and metric in _METRICS,
                "LIGHTNING_MAPPING",
            )
            selected[column] = split, metric
    require(selected and len(set(selected.values())) == len(selected), "LIGHTNING_MAPPING")
    return [
        dict(column=column, split=split, metric=metric)
        for column, (split, metric) in sorted(selected.items())
    ]


def _measurements(cells: list[str], mapping: Record, ignored: Record) -> dict[str, dict[str, str]]:
    values: dict[str, dict[str, str]] = {}
    for item in mapping["columns"]:
        token = cells[item["column"] - 1]
        if not token:
            continue
        metric = item["metric"]
        if (
            metric == "lr"
            and mapping["omit_zero_lr"]
            and len(token) <= 64
            and series_codec._ZERO.fullmatch(token)
        ):
            ignored["zero_lr"] += 1
            continue
        # Validate even repeated tokens that won't appear in the output.
        series_codec._measurement(metric, series_codec._Number(token))
        values.setdefault(item["split"], {})[metric] = token
    return values


def _exact(token: str) -> Decimal:
    # Even an exponent beyond Decimal's range is valid on a zero significand.
    return Decimal(0) if series_codec._ZERO.fullmatch(token) else Decimal(token)


@dataclass
class _Row:
    segment: int
    split: str
    step: int
    tokens: dict[str, str] = field(default_factory=dict)
    fields: dict[str, list[int]] = field(default_factory=dict)

    def contribute(self, line: int, values: dict[str, str], epoch: str) -> int:
        if epoch:
            values["epoch"] = epoch
        duplicates = 0
        for name, token in values.items():
            if name in self.tokens:
                require(_exact(token) == _exact(self.tokens[name]), "LIGHTNING_CONFLICT")
                duplicates += name != "epoch"
            else:
                self.tokens[name] = token
            self.fields.setdefault(name, []).append(line)
        return duplicates

    def render(self) -> bytes:
        prefix = f'{{"step":{self.step},"segment":{self.segment},"split":"{self.split}"'
        values = "".join(
            f',"{name}":{self.tokens[name]}' for name in series_codec.METRICS if name in self.tokens
        )
        return (prefix + values + "}\n").encode("ascii")


def _origin(line: int, source: BytesIO, raw: bytes) -> Record:
    return dict(line=line, offset=source.tell() - len(raw), length=len(raw), sha256=hash_bytes(raw))


def _project(
    data: bytes, starts: list[int], mappings: list[str] | None, omit_zero_lr: bool
) -> tuple[Record, list[_Row], list[Record]]:
    source = BytesIO(data)
    raw = source.readline(MAX_LINE + 1)
    header = _cells(raw)
    require("step" in header and len(set(header)) == len(header), "LIGHTNING_FIELDS")
    mapping: Record = dict(
        step=header.index("step") + 1,
        epoch=header.index("epoch") + 1 if "epoch" in header else None,
        columns=_columns(header, mappings),
        omit_zero_lr=omit_zero_lr,
    )
    used = {mapping["step"], mapping["epoch"], *(item["column"] for item in mapping["columns"])}
    unused = [i for i in range(len(header)) if i + 1 not in used]
    ignored: Record = dict(records=0, columns=len(unused), cells=0, zero_lr=0)
    origins = [_origin(1, source, raw)]
    rows: list[_Row] = []
    cursors: dict[tuple[int, str], _Row] = {}
    segment = merged = duplicates = 0
    line = 1
    while raw := source.readline(MAX_LINE + 1):
        line += 1
        require(line <= MAX_RECORDS + 1, "LIGHTNING_LIMIT")
        cells = _cells(raw)
        require(len(cells) == len(header), "LIGHTNING_FIELDS")
        step = series_codec._integer(series_codec._Number(cells[mapping["step"] - 1]))
        epoch = cells[mapping["epoch"] - 1] if mapping["epoch"] else ""
        if epoch:
            series_codec._integer(series_codec._Number(epoch))
        ignored["cells"] += sum(bool(cells[i]) for i in unused)
        values = _measurements(cells, mapping, ignored)
        if line in starts:
            require(rows and values, "LIGHTNING_RESTART")
            segment += 1
        if not values:
            ignored["records"] += 1
            continue
        origins.append(_origin(line, source, raw))
        for split in series_codec.SPLITS:
            if split not in values:
                continue
            previous = cursors.get((segment, split))
            if previous is None or step > previous.step:
                row = _Row(segment, split, step)
                rows.append(row)
                cursors[segment, split] = row
                require(
                    len(rows) <= series_codec.MAX_ROWS and len(cursors) <= series_codec.MAX_GROUPS,
                    "SERIES_LIMIT",
                )
            else:
                require(step == previous.step, "SERIES_ORDER")
                row = previous
                merged += 1
            duplicates += row.contribute(line, values[split], epoch)
    require(segment == len(starts), "LIGHTNING_RESTART")
    preview: Record = dict(
        format=FORMAT,
        source=dict(size=len(data), sha256=hash_bytes(data), records=line - 1, columns=len(header)),
        mapping=mapping,
        restart_at=list(starts),
        ignored=ignored,
        merged=merged,
        duplicates=duplicates,
    )
    return preview, rows, origins


def convert(
    data: bytes,
    starts: list[int],
    *,
    mappings: list[str] | None = None,
    omit_zero_lr: bool = False,
) -> tuple[Record, dict[str, bytes]]:
    """Build an offline review, private origin index and import-ready numeric series."""
    require(type(omit_zero_lr) is bool and type(data) is bytes, "INVALID_REQUEST")
    require(len(data) <= MAX_SOURCE, "LIGHTNING_LIMIT")
    require(not data.startswith(b"\xef\xbb\xbf"), "LIGHTNING_FORMAT")
    require(
        type(starts) is list
        and len(starts) < series_codec.MAX_GROUPS
        and all(type(n) is int and 3 <= n <= MAX_RECORDS + 1 for n in starts)
        and starts == sorted(set(starts)),
        "LIGHTNING_RESTART",
    )
    preview, rows, origins = _project(data, starts, mappings, omit_zero_lr)
    output = b"".join(row.render() for row in rows)
    points = series_codec.parse(output, "jsonl")
    preview["groups"] = trainer_history._groups(points)
    preview["output"] = dict(
        file=OUTPUT, size=len(output), sha256=hash_bytes(output), rows=len(points)
    )
    lines = [
        dict(line=point["line"], sha256=point["sha256"], fields=row.fields)
        for point, row in zip(points, rows, strict=True)
    ]
    proof = encode(dict(preview, lines=lines, source_lines=origins))
    require(len(proof) <= MAX_INDEX, "LIGHTNING_LIMIT")
    preview["provenance"] = dict(file=INDEX, size=len(proof), sha256=hash_bytes(proof))
    preview["digest"] = digest(preview)
    return preview, {INDEX: proof, OUTPUT: output}
