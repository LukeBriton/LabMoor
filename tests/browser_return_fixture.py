"""Serve a new, empty workbench only for the isolated browser-return test subprocess."""

from __future__ import annotations

import json
import sys
import tempfile
import threading
import time
from contextlib import ExitStack
from importlib import metadata
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch


def edition(mode: str) -> str:
    src = Path(__file__).resolve().parents[1] / "src"
    if mode == "--source":
        sys.path.insert(0, str(src))
    import labmoor
    from labmoor import capabilities

    package = Path(labmoor.__file__).resolve()
    if mode == "--source":
        assert package == src / "labmoor" / "__init__.py"
        assert capabilities.edition() == "development"
    else:
        dist = metadata.distribution("labmoor")
        assert mode == "--require-wheel" and capabilities.edition() == "candidate"
        assert dist.read_text("WHEEL") and dist.version == labmoor.__version__
        assert package == Path(str(dist.locate_file("labmoor/__init__.py"))).resolve()
        assert package.is_relative_to(Path(sys.prefix).resolve()) and src not in package.parents
    return labmoor.__version__


def main() -> None:
    if not __debug__ or not sys.flags.isolated or not sys.dont_write_bytecode:
        raise SystemExit(2)
    mode, role = sys.argv[1:]
    assert role in ("research", "controller")
    base = Path.cwd().resolve()
    assert base == Path(tempfile.gettempdir()).resolve() and base.name.startswith("lm-return-")
    assert not sys.stdin.isatty() and not sys.stdout.isatty()
    home = base / (role + " & 回访")
    assert not home.exists()
    version = edition(mode)
    from labmoor import transport
    from labmoor.controller import server as controller
    from labmoor.controller import store
    from labmoor.private import Problem
    from labmoor.research import records
    from labmoor.workbench import pairing, server

    # Only pairing in this subprocess sees a time jump. No OS or application clocks change.
    shift = 0
    clock = SimpleNamespace(monotonic=lambda: time.monotonic() + shift)
    assert pairing.SESSION_SECONDS == 8 * 3600
    with (
        patch.object(transport, "_run", side_effect=AssertionError) as network,
        patch.object(pairing, "time", clock),
        ExitStack() as stack,
    ):
        app: server.Server
        if role == "controller":
            service = stack.enter_context(store.authority(store.initialize(home)))
            app = stack.enter_context(controller.listening(service))
            app.open_page({})
        else:
            home.mkdir(mode=0o700)
            with records.transaction(home):
                pass
            app = stack.enter_context(server.serving(home))
        assert app.server_address[0] == "127.0.0.1"
        thread = threading.Thread(target=app.serve_forever, kwargs={"poll_interval": 0.05})
        thread.start()
        try:
            # Only public test metadata on the parent pipe. Chromium opens the launcher itself.
            print(json.dumps(dict(port=app.server_port, version=version)), flush=True)
            for line in sys.stdin:
                command = line.strip()
                if command == "stop":
                    break
                if command == "advance":
                    shift += 8 * 3600 + 90
                elif command == "near-end":
                    shift += 8 * 3600 - 50
                elif command == "one-minute":
                    shift += 60
                elif command == "reopen":
                    if isinstance(app, controller.Local):
                        app.open_page({})
                    else:
                        # The previous TCP reply can briefly precede release of its request slot.
                        end = time.monotonic() + 3
                        while True:
                            try:
                                app.reopen()
                                break
                            except Problem as exc:
                                if exc.code != "WORKBENCH_BUSY" or time.monotonic() >= end:
                                    raise
                                time.sleep(0.02)
                else:
                    raise ValueError
                assert thread.is_alive()
                print(json.dumps(command), flush=True)
        finally:
            app.shutdown()
            thread.join(timeout=5)
            assert not thread.is_alive()
        network.assert_not_called()


if __name__ == "__main__":
    try:
        main()
    except Exception:
        raise SystemExit("Browser-return fixture failed.") from None
