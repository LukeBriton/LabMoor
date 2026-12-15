import os
import subprocess
import sys
import time
from types import SimpleNamespace

import pytest

from labmoor import _probe, state
from labmoor.observations import validate
from labmoor.private import Problem

ROW = b"GPU-00000001-aaaa-bbbb-cccc-000000000001, Synthetic, 1024, 0, [N/A], 555.1"
ERROR = (
    b"Failed to initialize NVML: Driver/library version mismatch\n"
    b"NVML library version: 580.196\nprivate"
)
SCOPE = dict(system=True, gpu=True, envs=[])


@pytest.fixture
def inspect(monkeypatch):
    monkeypatch.setattr(
        _probe.os,
        "uname",
        lambda: SimpleNamespace(sysname="Linux", machine="x86_64"),
        raising=False,
    )
    monkeypatch.setattr(_probe.os, "cpu_count", lambda: 8)

    def run(result, details=False, more=None, cap=b"CUDA Version : 12.5"):
        tools = [result]
        if isinstance(result, tuple) and result[1].startswith(ROW[:12]) and not result[0]:
            tools.append((0, cap, b"", False))
        if details:
            tools.append((0, b"Cuda compilation tools, release 12.4, V12.4.131", b"", False))

        def capture(args, deadline):
            assert args in _probe.OPS.values() and deadline <= time.monotonic() + 2
            item = tools.pop(0)
            if isinstance(item, Exception):
                raise item
            return item

        monkeypatch.setattr(_probe, "capture", capture)
        files = {"meminfo": "MemTotal: 4096 kB", **(more or {})}
        monkeypatch.setattr(_probe, "metadata", lambda base, rel: files.get(rel, ""))
        scope = {**SCOPE, **({"gpu_details": True} if details else {})}
        data = _probe.inspect(scope)
        validate(data, state.scope_info(scope))
        assert data["cpu"] == 8 and data["memory_mib"] == 4 and "private" not in str(data)
        return data

    return run


@pytest.mark.parametrize(
    ("result", "category"),
    [
        (FileNotFoundError(), "NOT_FOUND"),
        (PermissionError(), "NOT_EXECUTABLE"),
        (OSError(), "UNKNOWN_FAILURE"),
        (subprocess.TimeoutExpired("test", 2), "TIMEOUT"),
        ((-1, b"", b"", True), "OUTPUT_LIMIT"),
        ((18, b"", b"private", False), "UNKNOWN_FAILURE"),
        ((9, b"", ERROR, False), "SMI_DRIVER_UNAVAILABLE"),
        ((4, b"", b"", False), "SMI_PERMISSION_DENIED"),
        ((12, b"", b"", False), "SMI_NVML_UNAVAILABLE"),
        ((3, b"", b"", False), "SMI_UNSUPPORTED_QUERY"),
    ],
)
def test_failures(inspect, result, category):
    data = inspect(result)
    assert data["tools"][0]["category"] == category and data["gpus"] is None


@pytest.mark.parametrize(
    "bad",
    [
        b"",
        b"\xff",
        b"0",
        ROW + b", more",
        ROW.rsplit(b",", 1)[0],
        ROW + b"\n" + ROW.replace(b"aaaa", b"AAAA"),
        ROW.replace(b"1024, 0", b"4, 5"),
        ROW.replace(b"555.1", b"invalid"),
        ROW[1:],
        ROW.replace(b"[N/A]", b"101"),
    ],
)
def test_invalid(inspect, bad):
    data = inspect((0, bad, b"", False))
    assert data["tools"][0]["category"] == "INVALID_OUTPUT" and data["gpus"] is None


def test_count_and_optional_values(inspect):
    assert inspect((0, b"No devices were found\n", b"", False))["gpus"] == []
    data = inspect((0, ROW, b"", False), cap=b"unsupported")
    assert data["driver_cuda"] is None and data["tools"][1]["category"] == "INVALID_OUTPUT"
    assert data["gpus"][0]["free_mib"] == 0 and data["gpus"][0]["utilization"] is None
    assert inspect((0, ROW.replace(b", 0,", b", N/A,"), b"", False))["gpus"][0]["free_mib"] is None


def test_independent_versions(inspect):
    data = inspect((18, b"", ERROR, False), True)
    assert data["tools"][0]["nvml"] == "580.196" and data["kernel_driver"] is None
    assert (data["nvcc_release"], data["nvcc"], data["toolkit"]) == ("12.4", "12.4.131", None)
    data = inspect(
        (18, ERROR, b"", False),
        True,
        {
            "driver/nvidia/version": "NVRM version: NVIDIA UNIX x86_64 Kernel Module  555.2  test",
            "cuda/version.json": '{"cuda":{"version":"11.8"}}',
        },
    )
    assert data["kernel_driver"] == "555.2" and data["toolkit"] == "11.8"
    assert data["driver_cuda"] is None and data["gpus"] is None


@pytest.mark.parametrize(
    "changes",
    [
        dict(operation="compiler"),
        dict(category="OK"),
        dict(exit=True),
        dict(available=1),
        dict(nvml="private"),
        dict(duration_ms=-1),
        dict(stderr="private"),
    ],
)
def test_untrusted_wire(inspect, changes):
    data = inspect((18, b"", ERROR, False))
    data["tools"][0].update(changes)
    with pytest.raises(Problem):
        validate(data, state.scope_info(SCOPE))


@pytest.mark.skipif(os.name != "posix", reason="Linux pipe selectors")
def test_concurrent_pipe_limits():
    def call(code, limit=2):
        return _probe.capture((sys.executable, "-I", "-S", "-c", code), time.monotonic() + limit)

    assert call("import sys;sys.stderr.write('e');print('o')") == (0, b"o\n", b"e", False)
    assert call("print('x'*32768)")[-1]
    assert call("import sys;sys.stderr.write('x'*4097)")[-1]
    with pytest.raises(subprocess.TimeoutExpired):
        call("import time;time.sleep(10)", 0.1)
