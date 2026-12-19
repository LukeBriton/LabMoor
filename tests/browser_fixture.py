"""Disposable transport-only browser fixture. No real credentials, SSH, GPU or operator state."""

import json
import sys
import tempfile
from datetime import timedelta
from pathlib import Path
from unittest.mock import patch


def main() -> None:
    here = Path(__file__).resolve().parent
    sys.path[:0] = [str(here.parent / "src"), str(here)]
    from test_research_control import Local, capacity
    from test_research_reading import finish
    from test_workbench_http import live

    from labmoor import state, transport
    from labmoor.research import access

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
            # The job exits normally before the cancellation request is confirmed.
            fixture.payloads["stdout"] = (
                fixture.raw + b"step 3\n" * 79000 + b"step 7042\n" + b"step 4\n" * 1000
            )
            fixture.payloads["metrics.json"] = json.dumps(
                dict(
                    accuracy=0.75,
                    step=36,
                    samples=24,
                    uar=0.75,
                    split="test",
                    best_step=9,
                    confusion=[[7, 1, 0], [0, 6, 2], [1, 2, 5]],
                    history=[
                        dict(
                            step=i,
                            steps=36,
                            loss=round(0.4 + 1 / i, 5),
                            accuracy=round(0.88 - 0.003 * abs(i - 9), 3),
                        )
                        for i in range(1, 37)
                    ],
                )
            ).encode()
            fixture.payloads["trend.csv"] = b"epoch,accuracy,extra\n1,31%,private\n2,62.5%,hidden\n"
            finish(fixture, fixture.ref["run"], outputs=("metrics.json", "trend.csv"))
            with live(fixture.home) as app:
                print(app.session.launcher.as_uri(), flush=True)
                if sys.stdin.readline().strip() != "continue":
                    return
            # Reopen against a changed working file. Let a real review expire in the browser.
            count = len(fixture.commands)
            (Path(folder) / "项目" / "run.py").write_bytes(b"print('changed')\n")
            access.keep(
                fixture.home,
                fixture.host,
                "system",
                fixture.binding,
                capacity(),
                at=(state.now() - timedelta(seconds=108)).isoformat(),
            )
            with live(fixture.home) as app:
                print(app.session.launcher.as_uri(), flush=True)
                if sys.stdin.readline().strip() != "continue":
                    return
            assert len(fixture.commands) == count
            assert fixture.commands.count("submit") == 1
            assert fixture.commands.count("cancel") == 1
            assert fixture.commands.count("read") == 4
            print("isolated-browser-ok", flush=True)


if __name__ == "__main__":
    main()
