"""Standard-library framing for a single bounded, read-only metadata survey.

The fixed probe appends this file after the unchanged physical reader. Keep it
independent of the package so that no project or installed environment is loaded.
"""

import json
import sys
import zlib
from collections.abc import Callable
from typing import Any

REQUEST = b"LM-SURVEY-Q1\0"
REPLY = b"LM-SURVEY-R1\0"
INPUT_LIMIT = 16 * 1024
OUTPUT_LIMIT = 64 * 1024
MAX_REQUEST = 224 * 1024
MAX_RESPONSE = 1024 * 1024


def _limits(direction: bytes) -> tuple[int, int]:
    if direction == REQUEST:
        return INPUT_LIMIT, MAX_REQUEST
    if direction == REPLY:
        return OUTPUT_LIMIT, MAX_RESPONSE
    raise ValueError


def pack(data: bytes, direction: bytes) -> bytes:
    wire, expanded = _limits(direction)
    if not data or len(data) > expanded:
        raise ValueError
    frame = direction + zlib.compress(data)
    if len(frame) > wire:
        raise ValueError
    return frame


def unpack(frame: bytes, direction: bytes) -> bytes:
    wire, expanded = _limits(direction)
    if len(frame) > wire or not frame.startswith(direction):
        raise ValueError
    stream = zlib.decompressobj()
    try:
        data = stream.decompress(frame[len(direction) :], expanded + 1)
    except zlib.error as exc:
        raise ValueError from exc
    if (
        not data
        or len(data) > expanded
        or not stream.eof
        or stream.unused_data
        or stream.unconsumed_tail
    ):
        raise ValueError
    return data


def framed_main(
    probe: Callable[[dict[str, Any]], dict[str, Any]],
    fingerprint: Callable[[dict[str, Any]], str],
    denied: type[Exception],
) -> None:
    import signal

    getattr(signal, "alarm")(25)
    try:
        request = json.loads(unpack(sys.stdin.buffer.read(INPUT_LIMIT + 1), REQUEST))
    except (ValueError, RecursionError):
        sys.exit(3)
    key = fingerprint(request)

    def response(result: dict[str, Any], error: str | None) -> bytes:
        reply = dict(request=key, data=result, error=error)
        raw = json.dumps(reply, sort_keys=True, separators=(",", ":"), allow_nan=False)
        return pack(raw.encode() + b"\n", REPLY)

    try:
        data = probe(request)
    except denied as exc:
        packet = response({}, getattr(exc, "code", "UNAVAILABLE"))
    else:
        try:
            packet = response(data, None)
        except ValueError:
            packet = response({}, "SURVEY_RESULT_LIMIT")
    sys.stdout.buffer.write(packet)
