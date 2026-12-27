"""Real loopback service and disposable records. Replace only the synthetic transport peer."""

import json
import sys
from importlib import metadata
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch


def select(mode: str, support: str) -> None:
    here = Path(__file__).resolve().parent
    root = here.parent / "src"
    assert mode in ("source", "wheel") and sys.flags.isolated and sys.flags.dont_write_bytecode
    if mode == "source":
        sys.path.insert(0, str(root))
    import labmoor

    file = Path(labmoor.__file__).resolve()
    if mode == "source":
        assert file == root / "labmoor/__init__.py"
    else:
        dist = metadata.distribution("labmoor")
        assert dist.read_text("WHEEL") and dist.version == labmoor.__version__
        assert file == Path(dist.locate_file("labmoor/__init__.py")).resolve()
        assert file.is_relative_to(Path(sys.prefix).resolve()) and root not in file.parents
        if support:
            path = Path(support)
            assert path.is_absolute() and (path / "pytest/__init__.py").is_file()
            sys.path.append(str(path))
    sys.path.insert(0, str(here))


def signal(data: object) -> None:
    print(json.dumps(data), flush=True)


def wait_for(message: str) -> None:
    assert sys.stdin.readline().strip() == message


def dual_copy(folder: Path) -> None:
    from test_research_control import Local
    from test_research_download import Output
    from test_research_reading import advance, start
    from test_workbench_http import live

    from labmoor import transport
    from labmoor.private import Problem, encode
    from labmoor.research import checkpoint_claim, control, records, sync_tasks
    from labmoor.research import protocol as wire

    peer = Local(folder)
    # A late statement conflicts with an otherwise valid checkpoint replica.
    content = encode(
        {
            checkpoint_claim.FIELD: {"epoch.pt": dict(bytes=8192, sha256="0" * 64)},
            "loss": 0.5,
            "extra": "private-marker",
        }
    ).ljust(wire.CHUNK + 17, b" ")
    peer.payloads.update({"metrics.json": content, "stdout": b"progress\n", "stderr": b""})
    with patch.object(transport, "_run", side_effect=peer.receive):
        peer.setup()
        model = Output(peer, size=8192)
        raw = Output(peer, kind="artifact", existing_run=model.run)
        raw.payload = peer.payloads[raw.name] = content
        for file in (raw, model):
            with patch.object(transport, "_run", side_effect=file.read):
                assert advance(file.app, file.open())["outcome"] == "VERIFIED"
            assert file.target.read_bytes() == file.payload

        def count() -> int:
            with records.browse(peer.home) as db:
                return int(db.execute("SELECT count(*) FROM audit").fetchone()[0])

        index = sync_tasks.listing(peer.home, "all", 0, model.run)["items"]
        keys = {i["name"]: i["key"] for i in index}
        initial = len(peer.commands)
        with live(peer.home) as service:
            before = count()
            signal(
                dict(
                    uri=service.session.launcher.as_uri(),
                    origin=service.origin,
                    run=model.run,
                    keys=keys,
                )
            )
            wait_for("offline")
            assert count() == before and len(peer.commands) == initial
            # A changed synthetic text response must not invalidate the independent raw replica.
            peer.payloads[raw.name] = b"changed"
            try:
                advance(raw.app, start(raw.app, raw.run, "collect", [raw.name]))
            except Problem as error:
                assert error.code == "OUTPUT_CHANGED"
            else:
                raise AssertionError
            assert raw.target.read_bytes() == content
            signal("changed")
            wait_for("clear-warning")
            peer.payloads[raw.name] = content
            control.recover(peer.home, raw.run, "status", peer.recovery(raw.run))
            initial = len(peer.commands)
            signal("restored")
            wait_for("withdraw")
            saved = sync_tasks.listing(peer.home, "saved", 0, model.run)["items"]
            assert len(saved) == 2 and len(peer.commands) == initial
            err = next(i for i in saved if i["name"] == "stderr")
            sync_tasks.change(peer.home, model.run, err["key"], err["stamp"], False)
            signal("withdrawn")
            wait_for("pause-text")
            assert peer.commands[initial:] == ["hello", "read"]
            step = advance(raw.app, start(raw.app, raw.run, "collect", [raw.name]))
            assert step["bytes"] == wire.CHUNK and step["ticket"]
            raw.app.handle("stop", dict(ticket=step["ticket"]))
            assert raw.target.read_bytes() == content
            signal("paused")
            wait_for("conflict")
            assert peer.commands[initial:] == ["hello", "read"] * 3
            assert raw.row("artifact")["saved_copy"] and model.row()["verified"]
            assert raw.target.read_bytes() == content
            assert model.target.read_bytes() == model.payload
            # Corrupt just this fixture's published copy outside the browser.
            raw.target.write_bytes(b"x" * len(content))
            before = count()
            signal("damaged")
            wait_for("next")
            assert count() == before and peer.commands[initial:] == ["hello", "read"] * 3


def checkpoint(folder: Path, *, sealed: bool) -> None:
    from test_research_control import Local
    from test_research_download import Output
    from test_workbench_http import live

    from labmoor import transport
    from labmoor.research import object_files, sync_tasks

    peer = Local(folder)
    with patch.object(transport, "_run", side_effect=peer.receive):
        peer.setup()
        model = Output(peer)
    sync_tasks.change(peer.home, model.run, model.key, None, True)
    with patch.object(transport, "_run", side_effect=model.read):
        if sealed:
            # Preserve real segment/assembly evidence; simulate interruption before publication.
            model.open()
            reader = model.app.reader.current
            with patch.object(object_files, "release", side_effect=OSError("interrupted")):
                try:
                    reader.advance(peer.home)
                except OSError:
                    pass
                else:
                    raise AssertionError
            assert model.row()["can_finalize"] and not model.target.exists()
        with live(peer.home) as service:
            signal(
                dict(
                    uri=service.session.launcher.as_uri(),
                    origin=service.origin,
                    run=model.run,
                    key=model.key,
                )
            )
            wait_for("done" if sealed else "next")
            assert len(model.calls) == 1 and model.target.read_bytes() == model.payload
            assert model.row()["verified"]


if __name__ == "__main__":
    select(sys.argv[1], sys.argv[2] if len(sys.argv) > 2 else "")
    with TemporaryDirectory(prefix="lm-dual-copy-") as path:
        dual_copy(Path(path))
    for publish in (False, True):
        with TemporaryDirectory(prefix="lm-single-file-") as path:
            checkpoint(Path(path), sealed=publish)
