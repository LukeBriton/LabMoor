"""Positive selection for browser telemetry. Raw bytes stay in the private controller."""

from __future__ import annotations

import re
from datetime import UTC, datetime

from ..private import Problem, Record, decode, encode
from . import measurement

NUMERIC = frozenset(
    "step epoch iteration steps epochs batch batches loss train_loss val_loss test_loss "
    "eval_loss validation_loss accuracy acc train_accuracy validation_accuracy val_accuracy "
    "eval_accuracy test_accuracy uar f1 precision recall lr learning_rate elapsed_seconds "
    "train_samples validation_samples train_size validation_size seed width classes samples "
    "best_step completed total duration_seconds peak_mib perplexity top1 top5 mae mse rmse "
    "avg_loss cer wer auc speed progress throughput samples_per_second "
    "loss_before loss_after updated_tensors reload_max_error checkpoint_bytes".split()
)
CATEGORIES = {
    "device": {"cuda", "cpu"},
    "mode": {"compat", "pilot", "train", "test", "eval", "validate"},
    "task": {"synthetic_spirals", "speech_baseline", "classification", "regression"},
    "stage": {"start", "bound", "features", "train", "validation", "test", "complete"},
    "split": {"train", "validation", "valid", "test", "eval"},
    "part": {"train", "validation", "valid", "test", "eval"},
}
# Conventional training lines may be shown only when *every* word is known.
WORDS = NUMERIC | frozenset(
    "train training valid val evaluation eval validation test testing batch it s ms sec "
    "min epoch iteration done start started end finished complete completed saved saving "
    "loading loaded checkpoint best score mean gpu cpu cuda memory mib gib kb mb bytes "
    "warning error info debug running loss accuracy top lr time remaining total progress "
    "step duration examples per second seconds lossless initialized metrics model ready "
    "true false ok hello world nan inf stdout stderr".split()
)
TOKENS = re.compile(r"[A-Za-z][A-Za-z0-9_]*|-?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?")
TEXT = re.compile(r"[a-zA-Z0-9 .,;:{}()\[\]=%+/_\t|\-]+")
INDEX = re.compile(r"(?i)(step|epoch|batch|iteration)(?:\s*[:=]\s*|\s+)(\d{1,12})(?:/(\d{1,12}))?")
PAIR = re.compile(
    r"[\t ,;|]+(?:- )?([a-zA-Z][a-zA-Z0-9_]{0,30})(?:\s*[:=]\s*|\s+)"
    r"(-?\d{1,12}(?:\.\d{1,22})?(?:[eE][+-]?\d{1,3})?%?)"
)
MAX_TAIL = 65536
_TIMESTAMP = (
    r"[0-9]{4}-[0-9]{2}-[0-9]{2}[T ][0-9]{2}:[0-9]{2}:[0-9]{2}"
    r"(?:\.[0-9]{1,6})?(?:Z|[+-](?:(?:0[0-9]|1[0-3]):[0-5][0-9]|14:00))"
)
_PREFIX = re.compile(r"^(\[)?(" + _TIMESTAMP + r")(?(1)\])[ \t]+")
_DATE = re.compile(r"^\[?[0-9]{4}-[0-9]{2}-[0-9]{2}[T ]")


def _clock(value: object) -> str | None:
    if (
        not isinstance(value, str)
        or not re.fullmatch(_TIMESTAMP, value)
        or value.endswith("-00:00")
    ):
        return None
    try:
        at = datetime.fromisoformat(value).astimezone(UTC)
    except (ValueError, OverflowError):
        return None
    return "[" + at.isoformat().replace("+00:00", "Z") + "] "


def values(data: Record) -> Record:
    return {
        k: v
        for k, v in data.items()
        if (k in NUMERIC and measurement.finite(v))
        or (k in CATEGORIES and type(v) is str and v in CATEGORIES[k])
    }


def metric(raw: bytes, *, csv: bool = False) -> Record | None:
    if csv:
        return measurement.csv_history(raw, NUMERIC, CATEGORIES)
    if not raw or len(raw) > measurement.LIMIT:
        return None
    try:
        obj = decode(raw)
    except Problem:
        return None
    fields = values(obj)
    rows = obj.get("history", [])
    if type(rows) is not list:
        rows = []
    history = [values(v) for v in rows[-measurement.HISTORY :] if type(v) is dict]
    history = [row for row in history if row]
    matrix, warnings = measurement.matrix(obj)
    if not fields and not history and not matrix:
        return None
    last = not fields and bool(history)
    return dict(
        values=history[-1] if last else fields,
        history=history,
        limited=len(rows) > measurement.HISTORY,
        matrix=matrix,
        warnings=warnings,
        origin="last_row" if last else "summary",
        format="json",
    )


def conventional(text: str) -> Record | None:
    """Only an entire indexed series of known scalar pairs qualifies as a sample."""
    start = INDEX.match(text)
    if not start:
        return None
    field = start[1].lower()
    point: Record = {field: int(start[2])}
    if start[3] is not None:
        if field not in ("step", "epoch", "batch"):
            return None
        point[field + "s"] = int(start[3])
    offset = start.end()
    if offset == len(text):
        return None
    while offset < len(text):
        pair = PAIR.match(text, offset)
        if not pair:
            return None
        key = pair[1].lower()
        if key not in NUMERIC or key in point or key in measurement.INDICES:
            return None
        scalar = measurement.number(key, pair[2])
        if scalar is None:
            return None
        point[key] = scalar
        offset = pair.end()
    return point


def line(raw: bytes) -> tuple[str | None, Record | None]:
    if not raw or raw.isspace():
        return "", None
    if len(raw) > 4096:
        return None, None
    if raw.lstrip().startswith(b"{"):
        try:
            event = decode(raw)
            fields = values(event)
        except Problem:
            return None, None
        if fields:
            return (_clock(event.get("timestamp")) or "") + encode(fields).decode(), fields
        return None, None
    text = raw.decode(errors="replace").strip()
    stamp = ""
    if _DATE.match(text):
        match = _PREFIX.match(text)
        if match is None or not (stamp := _clock(match[2]) or ""):
            return None, None
        text = text[match.end() :]
    if not TEXT.fullmatch(text) or ".." in text or re.search(r"\d+\.\d+\.\d+", text):
        return None, None
    if "/" in re.sub(r"(?<=\d)/(?=\d)", "", text):
        return None, None
    tokens = TOKENS.findall(text)
    if not tokens or not any(t.lower() in WORDS for t in tokens):
        return None, None
    if any(not measurement.NUMBER.fullmatch(t) and t.lower() not in WORDS for t in tokens):
        return None, None
    return stamp + text, conventional(text)


def tail(
    raw: bytes, verified: bool, blocked: set[str], *, offset: int = 0, latest: bool = True
) -> Record:
    """Never render a cut line or arbitrary exception, path, identifier or log field."""
    end = offset + len(raw)
    data = raw[-MAX_TAIL:]
    first = end - len(data)
    pending = bool(latest and not verified and data and not data.endswith(b"\n"))
    # The first line may start in an earlier window. Defer it in its entirety.
    if first:
        index = data.find(b"\n") + 1
        if not 0 < index < len(data):
            # One oversized line. Move backward without ever rendering a fragment.
            return dict(
                text="", hidden=1, pending=pending, limited=True, samples=[], end=end, before=first
            )
        first += index
        data = data[index:]
    lines = data.split(b"\n")
    if not lines[-1] or not latest or not verified:
        lines.pop()
    if len(lines) > 500:
        first += sum(len(item) + 1 for item in lines[:-500])
        lines = lines[-500:]
    text = []
    skipped = 0
    series = []
    for item in lines:
        rendered, fields = line(item)
        if rendered is None or any(word in rendered.casefold() for word in blocked):
            skipped += 1
            continue
        text.append(rendered)
        if fields is not None:
            series.append(fields)
    return dict(
        text="\n".join(text),
        hidden=skipped,
        pending=pending,
        limited=first > 0,
        end=end,
        before=first or None,
        samples=series,
    )
