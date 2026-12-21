"""Read-only training samples. Keep raw logs, result objects and arbitrary labels private."""

from __future__ import annotations

import re
from collections import deque
from typing import Any, TypeGuard

from ..private import Problem, Record, decode, encode
from . import measurement, telemetry

WINDOW = 2 * 1024**2
MAX_LINES = 8192
MAX_ROWS = 1024
MAX_FIELDS = 24
SPLITS = {
    "train": "train",
    "validation": "validation",
    "valid": "validation",
    "val": "validation",
    "dev": "dev",
    "test": "test",
    "eval": "eval",
}
STAGES = frozenset((*SPLITS, "features", "start", "bound", "complete", "predict", "preprocess"))
COUNTERS = (
    "epoch",
    "epochs",
    "step",
    "steps",
    "batch",
    "batches",
    "iteration",
    "iterations",
    "completed",
    "total",
    "samples",
    "round",
    "rounds",
)
SCALARS = frozenset(
    "loss avg_loss loss_mean batch_loss accuracy acc uar f1 wf1 weighted_f1 macro_f1 "
    "micro_f1 precision recall auc top1 top5 mae mse rmse wer cer perplexity "
    "lr learning_rate peak_mib throughput samples_per_second grad_norm".split()
)
# The entire record (including column count and units) must match a known writer.
_UINT = r"([0-9]{1,12})"
_SECONDS = r"([0-9]{1,10}(?:\.[0-9]{1,9})?)"
_PROFILE = re.compile(rf"(large|oof|trained) {_UINT} {_UINT} {_SECONDS} {_UINT}")
_PROCESSED = re.compile(rf"processed {_UINT} {_SECONDS}")
_INFERENCE = re.compile(
    rf"processed {_UINT} (?:original|sound|declared) {_UINT} {_UINT} {_UINT} {_UINT} {_SECONDS}"
)
_FEATURES = re.compile(
    rf"features {_UINT}/{_UINT} targets={_UINT} video_ok={_UINT} audio_ok={_UINT} "
    rf"decode_errors={_UINT} wall_s={_SECONDS} video_wait_s={_SECONDS} "
    rf"sentence_read_s={_SECONDS} projected_feature_s={_SECONDS}"
)
_FIT = re.compile(
    rf"fit [0-9]{{1,12}} epoch {_UINT} / {_UINT} batch_loss "
    rf"({measurement.NUMBER.pattern}) wall_s {_SECONDS}"
)


def _known(value: object, keys: frozenset[str] | dict[str, str]) -> TypeGuard[str]:
    return type(value) is str and value in keys


def _metrics(data: Record, prefix: str | None = "") -> Record:
    """Only one level of declared splits. Conflicting aliases are omitted, never averaged."""
    values: Record = {}
    conflicts: set[str] = set()

    def add(key: str, value: Any) -> None:
        if key in values and values[key] != value:
            conflicts.add(key)
        elif len(values) < MAX_FIELDS:
            values[key] = value

    for key, value in data.items():
        if type(key) is not str:
            continue
        k = key.lower()
        if k in SPLITS and type(value) is dict:
            for metric, scalar in value.items():
                name = metric.lower()
                if name in SCALARS and measurement.finite(scalar):
                    add(f"{SPLITS[k]}.{name}", scalar)
            continue
        if not measurement.finite(value):
            continue
        part, sep, metric = k.partition("_")
        if sep and part in SPLITS and metric in SCALARS:
            add(f"{SPLITS[part]}.{metric}", value)
        elif k in SCALARS:
            shared = k in ("lr", "learning_rate", "peak_mib", "throughput", "samples_per_second")
            if prefix is None and not shared:
                # An unknown or contradictory split cannot supply an unqualified metric.
                continue
            # Some validation rows explicitly carry *both* loss and validation_loss.
            distinct = any(
                p + "_" + k in data or (type(data.get(p)) is dict and k in data[p])
                for p in SPLITS
                if SPLITS[p] == prefix
            )
            add(f"{prefix}.{k}" if prefix and not shared and not distinct else k, value)
    for key in conflicts:
        values.pop(key, None)
    return values


def point(data: Record, *, report: bool = False) -> Record | None:
    """Do not treat the total number of steps as the current step."""
    row: Record = {}
    for key in COUNTERS:
        value = data.get(key)
        if type(value) is int and 0 <= value <= 10**12:
            row[key] = value
    if "step" not in row:
        current = data.get("global_step")
        if type(current) is int and 0 <= current <= 10**12:
            row["step"] = current
    stage = data.get("stage")
    if _known(stage, STAGES):
        row["stage"] = stage
    parts = [data[k] for k in ("split", "part") if k in data]
    splits = {SPLITS[v] if _known(v, SPLITS) else None for v in parts}
    if len(splits) == 1 and None not in splits:
        row["split"] = next(iter(splits))
    for key in ("elapsed_seconds", "eta_seconds"):
        value = data.get(key)
        if value is not None and measurement.finite(value) and 0 <= value <= 10**10:
            row[key] = value
    if report:
        for key in ("seconds", "elapsed"):
            value = data.get(key)
            if value is not None and measurement.finite(value) and 0 <= value <= 10**10:
                row[key] = value
    prefix = row.get("split") if parts else SPLITS.get(row.get("stage", ""), "")
    if not parts and "stage" in data and "stage" not in row:
        prefix = None
    metrics = _metrics(data, prefix)
    if not metrics and not row:
        return None
    if clock := telemetry.clock(data.get("timestamp")):
        row["timestamp"] = clock[1:-2]
    return dict(row, metrics=metrics)


def _positional(text: str) -> Record | None:
    """Fixed-column training profiles are identified explicitly in the UI."""
    if match := _PROFILE.fullmatch(text):
        sample: Record = dict(
            stage="train",
            pattern=match[1],
            elapsed_seconds=float(match[4]),
            metrics=dict(peak_mib=int(match[5])),
        )
        if match[1] == "trained":
            return dict(sample, step=int(match[2]), samples=int(match[3]))
        return dict(sample, epoch=int(match[2]), step=int(match[3]))
    if match := _PROCESSED.fullmatch(text):
        return dict(
            pattern="processed",
            completed=int(match[1]),
            elapsed_seconds=float(match[2]),
            metrics={},
        )
    if match := _INFERENCE.fullmatch(text):
        return dict(
            pattern="inference",
            stage="predict",
            elapsed_seconds=float(match[6]),
            metrics=dict(peak_mib=int(match[5])),
        )
    if match := _FEATURES.fullmatch(text):
        current, total = int(match[1]), int(match[2])
        if 0 < current <= total:
            return dict(
                pattern="features",
                stage="features",
                completed=current,
                total=total,
                samples=int(match[3]),
                elapsed_seconds=float(match[7]),
                metrics=dict(decode_errors=int(match[6]), projected_feature_s=float(match[10])),
            )
    if match := _FIT.fullmatch(text):
        loss = measurement.number("batch_loss", match[3])
        if loss is not None and 0 <= int(match[1]) <= int(match[2]):
            return dict(
                pattern="fit",
                stage="train",
                epoch=int(match[1]),
                epochs=int(match[2]),
                elapsed_seconds=float(match[4]),
                metrics={"train.batch_loss": loss},
            )
    return None


def parse(raw: bytes, blocked: set[str]) -> Record | None:
    if not 0 < len(raw) <= 4096:
        return None
    if raw.lstrip().startswith(b"{"):
        try:
            row = point(decode(raw))
        except Problem:
            return None
    else:
        row = _positional(raw.decode("ascii", errors="replace").strip())
        if not row:
            rendered, fields = telemetry.line(raw)
            if not fields or not rendered or any(w in rendered.casefold() for w in blocked):
                return None
            row = point(fields)
            if row and rendered.startswith("["):
                row["timestamp"] = rendered[1 : rendered.index("]")]
    if row and blocked and any(w in encode(row).decode().casefold() for w in blocked):
        return None
    return row


def progress(row: Record) -> Record | None:
    for index, total in (
        ("step", "steps"),
        ("epoch", "epochs"),
        ("batch", "batches"),
        ("iteration", "iterations"),
        ("completed", "total"),
        ("round", "rounds"),
    ):
        current = row.get(index)
        if current is not None and 0 <= current <= row.get(total, -1) and row[total]:
            return dict(unit=index, value=current, total=row[total])
    # A counter without its denominator is useful but cannot justify a percentage.
    for key in ("step", "epoch", "batch", "iteration", "completed", "round", "samples"):
        if key in row:
            return dict(unit=key, value=row[key], total=None)
    return None


def summary(rows: list[Record]) -> Record:
    """A last value retains its source counter, separate from the latest heartbeat."""
    latest: Record = {}
    for row in reversed(rows):
        for key, value in row["metrics"].items():
            if key not in latest and len(latest) < MAX_FIELDS:
                latest[key] = dict(value=value, at=progress(row))
        if len(latest) == MAX_FIELDS:
            break
    last = rows[-1] if rows else {}
    return dict(latest=last, progress=progress(last), scalars=latest)


def logs(
    raw: bytes,
    start: int,
    verified: bool,
    blocked: set[str],
    *,
    compact: bool = False,
    truncated: bool = False,
) -> Record:
    """Verify the retained line boundaries even if a UTF-8 character crosses a read."""
    pending = bool(raw and not verified and not raw.endswith(b"\n"))
    # Splitting from the right bounds allocations even for millions of empty lines.
    lines = raw.rsplit(b"\n", MAX_LINES + 1)
    limited = start > 0 or len(lines) > MAX_LINES + 1
    if limited:
        lines.pop(0)
    if lines and (not lines[-1] or not verified or truncated):
        lines.pop()
    samples: deque[Record] = deque(maxlen=MAX_ROWS if not compact else 64)
    for line in reversed(lines):
        if len(samples) == samples.maxlen:
            limited = True
            break
        if row := parse(line, blocked):
            samples.appendleft(row)
    rows = list(samples)
    return dict(
        **summary(rows),
        rows=[] if compact else rows,
        count=len(rows),
        limited=limited,
        pending=pending,
    )


def report(raw: bytes, blocked: set[str], *, csv: bool = False) -> Record | None:
    """Standalone verified file. No merging, interpolation or labels from unknown keys."""
    if not raw or len(raw) > measurement.LIMIT:
        return None
    limited = False
    if csv:
        table = telemetry.metric(raw, csv=True)
        if not table:
            return None
        limited = table["limited"]
        obj = {"history": table["history"]}
    else:
        try:
            obj = decode(raw)
        except Problem:
            return None
    history = obj.get("history")
    source = history if type(history) is list else []
    rows = [
        r for item in source[-MAX_ROWS:] if type(item) is dict and (r := point(item, report=True))
    ]
    final = point(obj, report=True)
    # A summary is not a new training step. Keep it off the curves.
    shown = [*rows, final] if final else rows
    if not shown or any(w in encode(shown).decode().casefold() for w in blocked):
        return None
    info = summary(shown)
    if final and not info["progress"] and rows:
        info["progress"] = progress(rows[-1])
    return dict(
        **info,
        rows=rows,
        count=len(shown),
        limited=limited or len(source) > MAX_ROWS,
        pending=False,
    )
