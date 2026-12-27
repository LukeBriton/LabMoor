"""Real local report replay with synthetic terminal receipts and no remote transport."""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch


def exercise(folder: Path) -> None:
    from test_research_control import Local
    from test_research_reading import begin, finish
    from test_workbench_http import live
    from transfer_view_fixture import signal, wait_for

    from labmoor import transport
    from labmoor.private import encode
    from labmoor.research import control, records, reporting

    peer = Local(folder)
    home = peer.home
    root = home / "research" / "reports"

    def save(*runs: str) -> str:
        items = [dict(run=run, metric=None) for run in runs]
        review = reporting.prepare(home, items)
        return reporting.prepare(home, items, review["confirm"])["sha256"]

    def read(run: str) -> None:
        control.recover(home, run, "read", peer.recovery(run), names=["metrics.json"])

    def terminal(n: int, source: dict) -> str:
        peer.events = []
        peer.live = True
        peer.input.update(outputs=["metrics.json"], argv=["--marker", "private-argv", str(n)])
        peer.payloads["metrics.json"] = encode(dict(source, hidden="/private-never-display"))
        run = begin(peer)
        finish(peer, run)
        return run

    def journal() -> int:
        with records.browse(home) as db:
            return int(db.execute("SELECT count(*) FROM audit").fetchone()[0])

    with patch.object(transport, "_run", side_effect=peer.receive):
        peer.setup()
        rows = [dict(step=i, loss=1 / i, split="train") for i in range(1, 1027)]
        del rows[3]["loss"]
        first = terminal(1, dict(accuracy=0.625, split="test", samples=64, history=rows))
        read(first)
        second = terminal(
            2,
            dict(
                accuracy=0.75,
                split="test",
                samples=64,
                history=[dict(epoch=i, accuracy=i / 32) for i in range(1, 14)],
            ),
        )
        read(second)
        key = save(first, second)
        document, table = reporting.restore(home, key)
        assert document["schema"] == reporting.COMPARISON_SCHEMA
        assert document["comparison"]["warnings"] == []
        assert document["csv"]["rows"] == 1039
        # Same inputs in the earlier, name-only comparison format.
        del document["comparison_sha256"]
        document["schema"] = reporting.SCHEMA
        for name in ("runner_version", "runner_sha256"):
            left, right = [e.pop(name) for e in document["experiments"]]
            assert left == right
            document[name] = left
        raw = encode(document) + b"\n"
        old = hashlib.sha256(raw).hexdigest()
        reporting.publish(home, old, raw, table)
        assert reporting.restore(home, old) == (document, table)

        third = terminal(3, dict(history=[dict(step=1, loss=0.01), dict(step=2, loss=1e-8)]))
        empty = save(third)
        read(third)
        last = save(third)
        assert reporting.restore(home, empty)[0]["csv"]["rows"] == 0
        assert reporting.restore(home, last)[0]["csv"]["rows"] == 2
        damaged = save(second)
        path = root / damaged / reporting.CSV_NAME
        data = path.read_bytes()
        path.write_bytes(data[:10] + b"!" + data[11:])
        for name in ("0" * 64, "f" * 64, "private-never-display"):
            (root / name).mkdir()
        initial = list(peer.commands)

    originals = {p: p.read_bytes() for p in root.glob("*/*") if p.is_file()}
    lines = table.splitlines(keepends=True)
    index = 12
    target = dict(
        line=index + 2,
        offset=sum(map(len, lines[: index + 1])),
        length=len(lines[index + 1]),
        sha256=hashlib.sha256(lines[index + 1]).hexdigest(),
    )
    output = root / key / "tensorboard"
    with patch.object(transport, "_run", side_effect=AssertionError), live(home) as app:
        before = journal()
        signal(
            dict(
                uri=app.session.launcher.as_uri(),
                origin=app.origin,
                key=key,
                old=old,
                last=last,
                empty=empty,
                damaged=damaged,
                first=first,
                target=target,
            )
        )
        wait_for("preview")
        assert not output.exists() and journal() == before
        assert all(p.read_bytes() == data for p, data in originals.items())
        signal("unchanged")
        wait_for("published")
        manifest = json.loads((output / "index.json").read_bytes())
        assert manifest["report_sha256"] == key and manifest["files"] == 2
        for item in manifest["experiments"]:
            data = (output / item["file"]).read_bytes()
            assert hashlib.sha256(data).hexdigest() == item["sha256"]
        assert list(root.glob("*/tensorboard")) == [output]
        assert all(p.read_bytes() == data for p, data in originals.items())
        signal("checked")
        wait_for("change")
        # Same directory, same length, different bytes after the last verified response.
        csv = root / key / reporting.CSV_NAME
        csv.write_bytes(table[:-2] + b"!!")
        signal("changed")
        wait_for("done")
        assert journal() == before and initial == peer.commands


if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from transfer_view_fixture import select

    select(sys.argv[1], sys.argv[2])
    with TemporaryDirectory(prefix="lm-report-library-") as tmp:
        exercise(Path(tmp))
