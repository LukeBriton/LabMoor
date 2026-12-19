"""Positive selection for browser telemetry. Raw bytes stay in the private controller."""

from __future__ import annotations

import math
import re

from ..private import Problem, Record, decode, encode

NUMERIC = frozenset(
    "step epoch iteration steps epochs batch batches loss train_loss val_loss test_loss "
    "eval_loss validation_loss accuracy acc train_accuracy validation_accuracy val_accuracy "
    "eval_accuracy test_accuracy uar f1 precision recall lr learning_rate elapsed_seconds "
    "train_samples validation_samples train_size validation_size seed width classes samples "
    "best_step completed total duration_seconds peak_mib perplexity top1 top5 mae mse rmse "
    "avg_loss cer wer auc speed progress throughput samples_per_second".split()
)
CATEGORIES = {
    "device": {"cuda", "cpu"},
    "mode": {"compat", "pilot", "train", "test", "eval"},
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
NUM = re.compile(r"-?\d{1,12}(?:\.\d{1,22})?(?:[eE][+-]?\d{1,3})?")
MAX_TAIL = 65536


def numeric(value: object) -> bool:
    return (
        type(value) in (int, float)
        and isinstance(value, (float, int))
        and -1e15 < value < 1e15
        and math.isfinite(value)
    )


def values(data: Record) -> Record:
    return {
        k: v
        for k, v in data.items()
        if (k in NUMERIC and numeric(v))
        or (k in CATEGORIES and type(v) is str and v in CATEGORIES[k])
    }


def metric(raw: bytes) -> Record | None:
    if not raw or len(raw) > 2 * 1024**2:
        return None
    try:
        obj = decode(raw)
    except Problem:
        return None
    fields = values(obj)
    rows = obj.get("history", [])
    if type(rows) is not list:
        rows = []
    history = [values(v) for v in rows[-1024:] if type(v) is dict]
    history = [row for row in history if row]
    if not fields and not history:
        return None
    return dict(values=fields, history=history, limited=len(rows) > 1024)


def line(raw: bytes) -> tuple[str | None, Record | None]:
    if not raw or raw.isspace():
        return "", None
    if len(raw) > 4096:
        return None, None
    if raw.lstrip().startswith(b"{"):
        try:
            fields = values(decode(raw))
        except Problem:
            return None, None
        if fields:
            return encode(fields).decode(), fields
        return None, None
    text = raw.decode(errors="replace").strip()
    if not TEXT.fullmatch(text) or ".." in text or re.search(r"\d+\.\d+\.\d+", text):
        return None, None
    if "/" in re.sub(r"(?<=\d)/(?=\d)", "", text):
        return None, None
    tokens = TOKENS.findall(text)
    if not tokens or not any(t.lower() in WORDS for t in tokens):
        return None, None
    if any(not NUM.fullmatch(t) and t.lower() not in WORDS for t in tokens):
        return None, None
    return text, None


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
