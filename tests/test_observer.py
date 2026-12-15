"""Only isolated local Python subprocesses, no provider binaries or sockets."""

import sys
import time
from pathlib import Path

import pytest

from labmoor.observer import query
from labmoor.private import Problem


@pytest.mark.parametrize(
    ("script", "error"),
    [
        ("print('x'*65536)", "OBSERVER_OUTPUT_LIMIT"),
        ("raise SystemExit(3)", "OBSERVER_FAILED"),
        ("import time; time.sleep(5)", "OBSERVER_TIMEOUT"),
    ],
)
def test_bounded_observer(script, error):
    limit = 0.2 if error == "OBSERVER_TIMEOUT" else 3
    with pytest.raises(Problem, match=error):
        query(Path(sys.executable), ["-I", "-S", "-c", script], time.monotonic() + limit)


def test_only_stdout():
    script = "import sys;sys.stderr.write('private');print('ok')"
    assert (
        query(Path(sys.executable), ["-I", "-S", "-c", script], time.monotonic() + 3).strip()
        == b"ok"
    )
