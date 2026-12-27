"""Bounded cleanup of disposable QA roots, independent of any live controller."""

import os
import runpy
from pathlib import Path
from types import SimpleNamespace

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "tools" / "check-controller-series.py"


def arrange(monkeypatch, tmp_path, *, code=32, fail=1, simulated_os="nt", replace=False):
    module = runpy.run_path(str(SCRIPT))
    dispose = module["disposable"]
    env = dispose.__wrapped__.__globals__
    path = tmp_path / "一次性 & 临时"
    path.mkdir()
    calls = []
    delays = []

    class Directory:
        name = str(path)

        def cleanup(self):
            calls.append(path.stat().st_ino)
            if len(calls) <= fail:
                error = PermissionError("busy")
                error.winerror = code
                raise error
            path.rmdir()

    def wait(delay):
        delays.append(delay)
        if replace:
            path.rename(tmp_path / "previous")
            path.mkdir()
            (path / "keep").write_bytes(b"x")

    # Do not modify os.name, tempfile or time process-wide.
    monkeypatch.setitem(env, "os", SimpleNamespace(name=simulated_os, path=os.path))
    monkeypatch.setitem(env, "time", SimpleNamespace(sleep=wait))
    monkeypatch.setitem(
        env, "tempfile", SimpleNamespace(TemporaryDirectory=lambda prefix: Directory())
    )
    return dispose, path, calls, delays


@pytest.mark.parametrize("code", [5, 32])
def test_only_retries_same_directory_after_windows_sharing_error(monkeypatch, tmp_path, code):
    dispose, path, calls, delays = arrange(monkeypatch, tmp_path, code=code, fail=2)
    with dispose("qa-") as working:
        assert working == path.resolve(strict=True)
    assert len(calls) == 3 and len(set(calls)) == 1
    assert delays == [0.02, 0.04] and not path.exists()


def test_replaced_directory_is_preserved(monkeypatch, tmp_path):
    dispose, path, calls, delays = arrange(monkeypatch, tmp_path, replace=True)
    with pytest.raises(PermissionError), dispose("qa-"):
        pass
    assert len(calls) == 1 and len(delays) == 1
    assert (path / "keep").read_bytes() == b"x"


@pytest.mark.parametrize(
    "platform,code,total", [("nt", 5, 6), ("nt", 33, 1), ("nt", None, 1), ("posix", 32, 1)]
)
def test_errors_remain_visible_after_limit(monkeypatch, tmp_path, platform, code, total):
    dispose, path, calls, delays = arrange(
        monkeypatch, tmp_path, simulated_os=platform, code=code, fail=10
    )
    with pytest.raises(PermissionError), dispose("qa-"):
        pass
    assert len(calls) == total and len(delays) == total - 1
    assert path.is_dir() and sum(delays) < 0.7
