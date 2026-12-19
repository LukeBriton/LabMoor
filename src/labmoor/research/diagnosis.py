"""Closed hints for failed attempts. Application text cannot create or change execution facts."""

from __future__ import annotations

from ..private import Record

_TRACE = b"Traceback (most recent call last):"
_CLASSES = {
    b"ModuleNotFoundError": "IMPORT_MISSING",
    b"ImportError": "IMPORT_INCOMPATIBLE",
    b"FileNotFoundError": "PATH_MISSING",
    b"NotADirectoryError": "PATH_MISSING",
    b"PermissionError": "ACCESS_DENIED",
    b"MemoryError": "MEMORY",
    b"TypeError": "TYPE",
    b"KeyError": "INDEX",
    b"IndexError": "INDEX",
    b"AssertionError": "ASSERTION",
    b"ZeroDivisionError": "ARITHMETIC",
    b"FloatingPointError": "ARITHMETIC",
    b"OverflowError": "ARITHMETIC",
    b"SyntaxError": "SYNTAX",
    b"IndentationError": "SYNTAX",
}


def classify(raw: bytes, offset: int) -> str | None:
    """Match a final Python summary and its preceding traceback, never return captured text."""
    if offset:
        raw = raw.partition(b"\n")[2]
    lines = raw.replace(b"\r\n", b"\n").rstrip(b"\n").split(b"\n")
    if len(lines) < 3 or not 1 <= len(lines[-1]) <= 4096:
        return None
    try:
        if not lines[-1].decode("utf-8").isprintable():
            return None
        start = len(lines) - lines[::-1].index(_TRACE)
    except ValueError:
        return None
    if not any(line.startswith(b'  File "') and b'", line ' in line for line in lines[start:-1]):
        return None
    kind, _, message = lines[-1].partition(b":")
    text = message.strip().lower()
    if kind in (b"RuntimeError", b"torch.OutOfMemoryError", b"torch.cuda.OutOfMemoryError"):
        if text.startswith(b"cuda out of memory"):
            return "CUDA_MEMORY"
        if text.startswith((b"cuda error:", b"cuda driver", b"cuda initialization")):
            return "CUDA_RUNTIME"
        if text.startswith(
            (
                b"sizes of tensors",
                b"the size of tensor",
                b"stack expects each tensor",
                b"mat1 and mat2 shapes",
                b"size mismatch",
                b"given groups=",
            )
        ):
            return "SHAPE"
    if kind == b"OSError" and text.startswith(b"[errno 28]"):
        return "STORAGE"
    if kind == b"ValueError":
        if b"mismatch" in text or b"inconsistent" in text:
            return "VALUE_MISMATCH"
        return "VALUE"
    return _CLASSES.get(kind)


def describe(entry: Record, tail: bytes, offset: int) -> Record | None:
    if entry["phase"] != "FAILED":
        return None
    status = entry["status"]
    cursor = entry["copies"].get("stderr")
    file = next((f for f in status["files"] if f["name"] == "stderr"), None)
    info: Record = dict(hint=None, sha256=None, examined_bytes=0)
    if not file or file["error"]:
        return dict(info, state="UNAVAILABLE")
    if not cursor or not cursor["verified"]:
        return dict(info, state="PARTIAL" if cursor else "NOT_RETRIEVED")
    info["sha256"] = cursor["sha256"]
    if file["truncated"]:
        return dict(info, state="TRUNCATED")
    if not tail:
        return dict(info, state="EMPTY")
    hint = classify(tail, offset)
    if hint in ("CUDA_RUNTIME", "CUDA_MEMORY") and not entry["submission"]["contract"]["gpu"]:
        hint = "CUDA_NOT_REQUESTED"
    return dict(
        state="HINT" if hint else "UNCLASSIFIED",
        hint=hint,
        sha256=cursor["sha256"],
        examined_bytes=len(tail),
    )
