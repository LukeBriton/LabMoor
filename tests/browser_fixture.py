"""Disposable transport-only browser fixture. No real credentials, SSH, GPU or operator state."""

import sys
import tempfile
from pathlib import Path
from unittest.mock import patch


def main() -> None:
    here = Path(__file__).resolve().parent
    sys.path[:0] = [str(here.parent / "src"), str(here)]
    from test_research_control import Local
    from test_workbench_http import live

    from labmoor import transport

    with tempfile.TemporaryDirectory() as folder:
        fixture = Local(Path(folder))
        fixture.raw = b'{"step":1,"loss":1.2}\n<script>prompt(1)</script>\n{"step":2,"loss":0.3}\n'
        with patch.object(transport, "_run", side_effect=fixture.receive):
            fixture.setup()
            for _ in range(2):
                with live(fixture.home) as app:
                    print(app.session.launcher.as_uri(), flush=True)
                    if sys.stdin.readline().strip() != "continue":
                        return
            assert fixture.commands.count("submit") == 1
            assert fixture.commands.count("cancel") == 1
            assert fixture.commands.count("read") == 1
            print("isolated-browser-ok", flush=True)


if __name__ == "__main__":
    main()
