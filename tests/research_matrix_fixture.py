"""Loopback research service, temporary frozen source and a synthetic protocol peer only."""

from __future__ import annotations

import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch


def exercise(folder: Path) -> None:
    from test_research_control import Local
    from test_research_local_drafts import freeze
    from test_workbench_http import live
    from transfer_view_fixture import signal, wait_for

    from labmoor import transport
    from labmoor.research import drafts, matrix, records, workspace

    sample = (
        b"import argparse\np = argparse.ArgumentParser()\n"
        b"p.add_argument('--lr', type=float, required=True)\n"
        b"p.add_argument('--seed', type=int)\n"
        b"p.add_argument('--fold', type=int)\n"
        b"p.add_argument('--epochs', type=int)\n"
        b"raise RuntimeError('fixture never runs')\n"
    )
    # The peer checks that a later approved submit uses these exact frozen bytes.
    peer = Local(folder)
    with (
        patch("test_research_control.SAMPLE", sample),
        patch.object(transport, "_run", side_effect=peer.receive),
    ):
        peer.setup()
        peer.profile["resources"] = {f"Weights{i:02d}": f"/fixture/model/v{i}" for i in range(64)}
        workspace.associate(
            peer.home, peer.host.id, peer.profile, install=peer.plan["target"]["folder"]
        )
        peer.update()
        initial = list(peer.commands)
        argv = ["--lr", "1e-3", "--seed", "0", "--fold", "2", "--epochs", "100", "中文 <b>"]
        (folder / "项目" / "run.py").write_bytes(sample)
        parent = freeze(peer, argv=argv)
        (folder / "项目" / "run.py").write_bytes(b"print('changed')\n")

        def audit() -> int:
            with records.browse(peer.home) as db:
                assert not records.keys(db)
                return int(db.execute("SELECT count(*) FROM audit").fetchone()[0])

        def count() -> int:
            with records.browse(peer.home) as db:
                return int(db.execute("SELECT count(*) FROM research_plans").fetchone()[0])

        with live(peer.home) as app:
            before = audit()
            signal(
                dict(
                    uri=app.session.launcher.as_uri(),
                    origin=app.origin,
                    parent=parent["id"],
                    snapshot=parent["snapshot"],
                    confirm=parent["confirm"],
                    argv=argv,
                )
            )
            wait_for("preview")
            assert before == audit() and count() == 1 and peer.commands == initial
            signal("untouched")
            key = sys.stdin.readline().strip()
            saved = matrix.view(peer.home, key)
            assert saved["count"] == 4 and count() == 5
            assert saved["parent"] == parent["id"] and saved["snapshot"] == parent["snapshot"]
            assert all(row["phase"] == "DRAFT" for row in saved["rows"])
            assert peer.commands == initial
            signal("saved")
            wait_for("replanned")
            first = matrix.view(peer.home, key)["rows"]
            assert [r["phase"] for r in first] == ["REPLANNED", "WITHDRAWN", "DRAFT", "DRAFT"]
            assert count() == 7 and peer.commands == initial
            # Only the separately approved, re-evaluated plan may reach this synthetic peer.
            assert not records_present(peer.home)
            signal(dict(plan=first[0]["current"], confirm=first[0]["confirm"]))
            wait_for("submitted")
            row = matrix.view(peer.home, key)["rows"][0]
            assert row["run"] and row["attempt"] and peer.commands.count("submit") == 1
            sent = list(peer.commands)
            signal(dict(run=row["run"], attempt=row["attempt"], phase=row["phase"]))
            wait_for("stale")
            item = first[2]
            drafts.change(peer.home, "withdraw", item["current"], item["confirm"])
            signal("changed")
            second = sys.stdin.readline().strip()
            fold = matrix.view(peer.home, second)
            assert fold["count"] == 16 and count() == 23 and fold["axis"] == "fold"
            assert all(r["phase"] == "DRAFT" for r in fold["rows"])
            assert peer.commands == sent
            signal("checked")
            wait_for("done")
            assert count() == 23 and peer.commands == sent


def records_present(home: Path) -> bool:
    from labmoor.research import records

    with records.browse(home) as db:
        return bool(records.keys(db))


if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from transfer_view_fixture import select

    select(sys.argv[1], sys.argv[2])
    with TemporaryDirectory(prefix="lm-research-matrix-") as tmp:
        exercise(Path(tmp))
