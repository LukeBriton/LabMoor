"""Only system interface bindings may persist across local operator identity checks."""

from __future__ import annotations

import sys
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from labmoor import _winstate as win
from labmoor.private import Problem


def test_system_bindings_are_lazy_but_every_failed_read_opens_its_own_query():
    names, queries = [], []

    def fail(*_):
        queries.append(1)
        return False

    def load(name):
        names.append(name)
        return SimpleNamespace(OpenProcessToken=fail)

    win._identity_api.cache_clear()
    try:
        with patch.object(win, "library", load):
            assert not names
            for _ in range(4):
                with pytest.raises(Problem, match="TOKEN_STATE_UNAVAILABLE"):
                    win.token_state()
        assert names == ["advapi32.dll", "kernel32.dll"]
        assert len(queries) == 4
    finally:
        win._identity_api.cache_clear()


def test_library_error_is_not_saved():
    win._identity_api.cache_clear()
    try:
        with patch.object(win, "library", side_effect=OSError) as load:
            for _ in range(2):
                with pytest.raises(OSError):
                    win.token_state()
        assert load.call_count == 2
    finally:
        win._identity_api.cache_clear()


@pytest.mark.skipif(sys.platform != "win32", reason="local Windows process identity")
def test_shared_interfaces_still_return_independent_results_across_threads():
    with ThreadPoolExecutor(max_workers=4) as pool:
        checks = list(pool.map(lambda _: win.token_state(), range(64)))
    assert len({id(row) for row in checks}) == 64
    assert len(set(checks)) == 1
