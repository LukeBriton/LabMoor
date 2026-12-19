"""Redacted hints never override a receipt or infer facts from incomplete stderr."""

import json
from unittest.mock import patch

import pytest
from test_research_cli import call
from test_research_control import peer as peer
from test_research_reading import begin, finish

from labmoor import transport
from labmoor.private import Problem
from labmoor.research import control, diagnosis, records, views
from labmoor.workbench.service import Service

TRACE = b'Traceback (most recent call last):\n  File "private-folder/x.py", line 9\n    f()\n'


@pytest.mark.parametrize(
    ("line", "hint"),
    [
        (b"ValueError: attribute mismatch", "VALUE_MISMATCH"),
        (b"ValueError: something else", "VALUE"),
        (b"ModuleNotFoundError: No module named secret", "IMPORT_MISSING"),
        (b"ImportError: broken link", "IMPORT_INCOMPATIBLE"),
        (b"FileNotFoundError: private-folder", "PATH_MISSING"),
        (b"PermissionError: private-folder", "ACCESS_DENIED"),
        (b"RuntimeError: CUDA out of memory.", "CUDA_MEMORY"),
        (b"torch.OutOfMemoryError: CUDA out of memory.", "CUDA_MEMORY"),
        (b"RuntimeError: CUDA error: device-side assert triggered", "CUDA_RUNTIME"),
        (b"RuntimeError: mat1 and mat2 shapes cannot be multiplied", "SHAPE"),
        (b"RuntimeError: stack expects each tensor to be equal size", "SHAPE"),
        (b"OSError: [Errno 28] No space left on device", "STORAGE"),
        (b"AssertionError", "ASSERTION"),
        (b"MemoryError", "MEMORY"),
        (b"KeyError: value", "INDEX"),
        (b"FloatingPointError: overflow", "ARITHMETIC"),
        (b"TypeError: values", "TYPE"),
        (b"UnknownError: CUDA out of memory", None),
        (b"RuntimeError: report other CUDA out of memory", None),
        (b"ValueError: input mismatch\nnext line", None),
        (b"ValueError: input mismatch\x1b[0m", None),
        (b"ValueError: " + b"x" * 4096, None),
        (b"ValueError: \xff", None),
    ],
)
def test_only_final_traceback_with_a_fixed_classification(line, hint):
    data = TRACE + line + b"\n"
    assert diagnosis.classify(data, 0) == hint
    assert diagnosis.classify(data.replace(b"\n", b"\r\n"), 0) == hint
    assert diagnosis.classify(b"discard\n" + data, 100) == hint
    assert diagnosis.classify(data, 1) is None
    assert diagnosis.classify(line, 0) is None
    assert (
        diagnosis.classify(TRACE + line + b"\nTraceback (most recent call last):\nValueError", 0)
        is None
    )


def terminal(peer, code=1, truncated=False):
    run = begin(peer)
    peer.payloads["stderr"] = TRACE + b"ValueError: input mismatch <script>exploit()</script>\n"
    finish(peer, run, code=code, truncated=truncated)
    return run


def test_advice_only_after_verified_failure_and_never_exposes_exception(peer, capsys):
    run = terminal(peer)
    before = views.detail(peer.home, run)
    assert before["execution"] == "FAILED" and before["code"] == 1
    assert before["diagnosis"] == dict(
        state="NOT_RETRIEVED", hint=None, sha256=None, examined_bytes=0
    )
    control.recover(peer.home, run, "read", peer.recovery(run), names=["stderr"])
    commands = list(peer.commands)
    with patch.object(transport, "_run", side_effect=AssertionError):
        after = Service(peer.home).handle("detail", dict(run=run))
        diagnostic = after["diagnosis"]
        assert diagnostic["state"] == "HINT" and diagnostic["hint"] == "VALUE_MISMATCH"
        assert diagnostic["examined_bytes"] == len(peer.payloads["stderr"])
        assert diagnostic["sha256"] == next(
            item["sha256"] for item in after["files"] if item["name"] == "stderr"
        )
        out = call(capsys, peer.home, "detail", "--run", run)
        assert out["experiment"]["diagnosis"] == diagnostic
        for text in ("private-folder", "ValueError", "exploit", "<script>"):
            assert text not in json.dumps([out, after])
        assert after["phase"] == before["phase"] and not after["can_cancel"]
        with records.transaction(peer.home) as db:
            db.execute("UPDATE research_segments SET body=? WHERE name='stderr'", (b"altered",))
        with pytest.raises(Problem, match="CURSOR_CORRUPT"):
            views.detail(peer.home, run)
    assert peer.commands == commands


@pytest.mark.parametrize(
    ("exit_code", "truncated", "state"), [(0, False, None), (1, True, "TRUNCATED")]
)
def test_even_a_valid_trace_cannot_invent_failure_or_bypass_truncation(
    peer, exit_code, truncated, state
):
    run = terminal(peer, code=exit_code, truncated=truncated)
    control.recover(peer.home, run, "read", peer.recovery(run), names=["stderr"])
    result = views.detail(peer.home, run)
    if state:
        assert result["diagnosis"]["state"] == state and not result["diagnosis"]["hint"]
    else:
        assert result["diagnosis"] is None and result["execution"] == "SUCCEEDED"


def test_partial_or_empty_data_is_never_classified():
    cursor = dict(verified=False)
    file = dict(name="stderr", truncated=False, error=None)
    entry = dict(phase="FAILED", status=dict(files=[file]), copies=dict(stderr=cursor))
    raw = TRACE + b"ValueError: mismatch"
    assert diagnosis.describe(entry, raw, 0)["state"] == "PARTIAL"
    cursor.update(verified=True, sha256="0" * 64)
    assert diagnosis.describe(entry, b"", 0)["state"] == "EMPTY"
    file["error"] = "IO"
    assert diagnosis.describe(entry, raw, 0)["state"] == "UNAVAILABLE"


@pytest.mark.parametrize(
    ("gpu", "hint"), [(None, "CUDA_NOT_REQUESTED"), ({"uuid": "bound"}, "CUDA_MEMORY")]
)
def test_gpu_words_cannot_create_device_evidence(gpu, hint):
    raw = TRACE + b"RuntimeError: CUDA out of memory."
    cursor = dict(verified=True, sha256="0" * 64)
    file = dict(name="stderr", truncated=False, error=None)
    entry = dict(
        phase="FAILED",
        status=dict(files=[file]),
        copies=dict(stderr=cursor),
        submission=dict(contract=dict(gpu=gpu)),
    )
    assert diagnosis.describe(entry, raw, 0)["hint"] == hint
    assert entry["submission"]["contract"]["gpu"] == gpu
