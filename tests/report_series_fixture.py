"""Use the saved-report browser fixture and verify actual downloads with the research CLI."""

from __future__ import annotations

import io
import json
import sys
from contextlib import redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch


class _Finished(Exception):
    """Leave the shared fixture before its unrelated TensorBoard write scenario."""


def exercise(folder: Path) -> None:
    import report_library_fixture
    import transfer_view_fixture as channel

    from labmoor.cli import main
    from labmoor.controller import series_codec
    from labmoor.research import reporting

    home = folder / "控制器"
    cases = [
        ("key", 1, "step", "loss=recorded"),
        ("key", 2, "epoch", "accuracy=val"),
        ("last", 1, "step", "loss=train"),
    ]
    targets = [folder / f"私有 导出 {i}" for i in range(len(cases))]
    for target in targets:
        target.mkdir(mode=0o700)
    send, wait = channel.signal, channel.wait_for
    keys: dict[str, str] = {}

    def signal(data: object) -> None:
        if isinstance(data, dict):
            keys.update(key=data["key"], last=data["last"])
            data = dict(data, targets=list(map(str, targets)))
        send(data)

    def verify() -> None:
        pins = json.loads(sys.stdin.readline())
        for pin, target, (name, index, axis, column) in zip(pins, targets, cases, strict=True):
            argv = [
                "--home",
                str(home),
                "research",
                "report-series",
                "--report",
                keys[name],
                "--experiment",
                str(index),
                "--axis",
                axis,
                "--column",
                column,
                "--expect",
                pin,
                "--check",
                str(target),
                "--json",
            ]
            if column == "loss=recorded":
                argv.append("--allow-limited")
            with redirect_stdout(io.StringIO()) as output:
                assert main(argv) == 0
            result = json.loads(output.getvalue())
            assert result["ok"] and result["verified"]
            preview = result["series"]
            assert preview["digest"] == pin
            raw = (target / "measurements.jsonl").read_bytes()
            assert series_codec.summarize(series_codec.parse(raw, "jsonl")) == preview["summary"]

    def pause(marker: str) -> None:
        if marker == "preview":
            verify()
            return
        assert marker == "published"
        wait("change")
        csv = home / "research" / "reports" / keys["key"] / reporting.CSV_NAME
        csv.write_bytes(csv.read_bytes()[:-2] + b"!!")
        send("changed")
        wait("done")
        raise _Finished

    # Retain the paired service, unchanged-file and audit assertions, and deny remote calls.
    with patch.object(channel, "signal", signal), patch.object(channel, "wait_for", pause):
        try:
            report_library_fixture.exercise(folder)
        except _Finished:
            return
    raise AssertionError("unexpected fixture completion")


if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from transfer_view_fixture import select

    select(sys.argv[1], sys.argv[2])
    with TemporaryDirectory(prefix="lm-report-series-") as tmp:
        exercise(Path(tmp).resolve())
