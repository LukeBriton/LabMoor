"""Reproduce the old 5 GiB cutoff and reopen only disposable fixture ledgers."""

from __future__ import annotations

import io
import json
import os
import re
import sqlite3
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path
from unittest.mock import patch

BASE = "9cbd4980645f66fafe3aa40776412724da346c59"
ROOT = Path(__file__).resolve().parents[3]
MIB = 1024**2
GIB = 1024**3


def offline_only(event: str, args: tuple[object, ...]) -> None:
    if event in {"socket.connect", "socket.getaddrinfo", "subprocess.Popen", "os.system"}:
        raise AssertionError(event)


def old(case: Path, lost: bool) -> None:
    from test_research_control import Local
    from test_research_reading import begin, finish

    from labmoor import transport
    from labmoor.private import Problem
    from labmoor.research import access, control, verification, views

    assert access.MAX_STORAGE == 5 * GIB
    peer = Local(case)
    peer.input.update(log_bytes=61 * MIB, artifact_bytes=16 * MIB)
    with patch.object(transport, "_run", side_effect=peer.receive):
        peer.setup()
        initial = views.index(peer.home)["nodes"][0]["budget"]
        plan, confirm, grant = peer.prepare()
        control.reservation(peer.home, plan["id"], confirm, grant)
        control.abandon_unsent(peer.home, plan["run"])
        assert views.index(peer.home)["nodes"][0]["budget"] == initial
        for k in range(25):
            peer.input.update(argv=["--fixture", str(k)])
            peer.events, peer.live = [], True
            if k == 24 and lost:
                peer.mode = "lose-submit"
                try:
                    begin(peer)
                except Problem as exc:
                    assert exc.code == "SSH_TIMEOUT"
                else:
                    raise AssertionError("missing synthetic interruption")
            else:
                finish(peer, begin(peer))
        assert peer.commands.count("submit") == 25
        assert views.index(peer.home)["nodes"][0]["budget"]["held"] == int(lost)
        peer.update()
        requested = dict(peer.input, argv=["--new"], log_bytes=1, artifact_bytes=1)
        blocked = control.prepare(peer.home, requested)
        candidate = blocked["choice"]["candidates"][0]
        assert not blocked["ready"] and "STORAGE_BUDGET" in candidate["blocked"]
        assert candidate["budget"]["remaining"] < 65 * MIB
        assert verification.verify(peer.home)["ok"]
        declared = candidate["budget"]["storage"] - initial["storage"]
        assert declared % 25 == 0
        data = dict(
            requested=requested, last=peer.input, budget=candidate["budget"], cost=declared // 25
        )
        (case / "example.json").write_text(json.dumps(data), encoding="utf8")


def original(db: sqlite3.Connection) -> list[tuple[object, ...]]:
    return list(db.execute("SELECT id, digest, body FROM research_runs ORDER BY rowid"))


def current(case: Path, lost: bool) -> None:
    from labmoor import transport
    from labmoor.private import Problem
    from labmoor.research import control, offline, storage_budget, verification

    home = case / "控制器"
    data = json.loads((case / "example.json").read_text(encoding="utf8"))
    ledger = home / "execution" / "ledger.sqlite3"

    def change(n: int | None) -> None:
        args = home, "worker", n, n is None
        preview = storage_budget.configure(*args, None)
        assert storage_budget.configure(*args, preview["confirm"])["saved"]

    with patch.object(transport, "_run", side_effect=AssertionError):
        before = ledger.read_bytes()
        with offline.view(home) as db:
            saved = original(db)
            assert len(saved) == 26
        budget = storage_budget.configure(home, "worker", None, False, None)
        assert budget["declared_bytes"] == data["budget"]["storage"]
        assert budget["limit_bytes"] == 100 * GIB
        assert budget["charged_bytes"] < budget["declared_bytes"]
        assert budget["breakdown"]["estimated"]["attempts"] == 25 - int(lost)
        assert budget["breakdown"]["pending"]["attempts"] == int(lost)
        assert budget["pending_bytes"] == data["cost"] * int(lost)
        assert budget["measurement"]["blocked"] == ("DEPLOYMENT_BUSY" if lost else None)
        assert verification.verify(home)["ok"] and ledger.read_bytes() == before
        if lost:
            try:
                control.prepare(home, data["last"])
            except Problem as exc:
                assert exc.code == "RECONCILE_FIRST"
            else:
                raise AssertionError("ambiguous attempt was allowed")
        assert control.prepare(home, data["requested"])["ready"]
        change(5)
        assert control.prepare(home, data["requested"])["ready"]
        change(1)
        low = control.prepare(home, data["requested"])
        assert not low["ready"] and "STORAGE_BUDGET" in low["choice"]["candidates"][0]["blocked"]
        change(None)
        assert control.prepare(home, data["requested"])["ready"]
        assert storage_budget.configure(home, "worker", None, False, None) == budget
        assert verification.verify(home)["ok"]
        with offline.view(home) as db:
            assert original(db) == saved
    print(
        json.dumps(
            dict(
                pending=lost,
                original=budget["declared_bytes"],
                charged=budget["charged_bytes"],
                held=budget["pending_bytes"],
                remaining=budget["remaining_bytes"],
            )
        ),
        flush=True,
    )


def child() -> None:
    sys.addaudithook(offline_only)
    root, case, deps = map(Path, sys.argv[1:4])
    sys.path[:0] = [str(root / "src"), str(root / "tests")]
    sys.path.append(str(deps))
    import labmoor

    assert Path(labmoor.__file__).resolve().is_relative_to(root / "src")
    stage = {"old": old, "current": current}[sys.argv[4]]
    stage(case, sys.argv[5] == "lost")


def main() -> None:
    import pytest

    if len(sys.argv) != 1 or not __debug__:
        raise SystemExit("Run without arguments or optimization. No existing home is accepted.")
    captured = subprocess.run(
        ["git", "archive", "--format=zip", BASE, "src", "tests", "pyproject.toml", "examples"],
        cwd=ROOT,
        env=dict(os.environ, GIT_NO_LAZY_FETCH="1", GIT_ALLOW_PROTOCOL=""),
        capture_output=True,
    )
    if captured.returncode:
        raise SystemExit(f"Requires the local Git snapshot {BASE}. No fetch attempted.")
    with tempfile.TemporaryDirectory(prefix="labmoor-storage-") as folder:
        root = Path(folder).resolve()
        legacy = root / "legacy"
        with zipfile.ZipFile(io.BytesIO(captured.stdout)) as archive:
            archive.extractall(legacy)
        script = "import runpy,sys;runpy.run_path(sys.argv.pop(1))['child']()"
        for scenario in ("closed", "lost"):
            case = root / scenario
            case.mkdir(mode=0o700)
            for stage, source in (("old", legacy), ("current", ROOT)):
                result = subprocess.run(
                    [
                        sys.executable,
                        "-I",
                        "-B",
                        "-X",
                        "utf8",
                        "-c",
                        script,
                        Path(__file__).resolve(),
                        source,
                        case,
                        Path(pytest.__file__).resolve().parents[1],
                        stage,
                        scenario,
                    ],
                    cwd=source,
                    capture_output=True,
                    timeout=300,
                    stdin=subprocess.DEVNULL,
                )
                if result.returncode:
                    frames = re.findall(rb", line ([0-9]{1,8}), in ", result.stderr)
                    lines = [int(n) for n in frames[-5:]]
                    raise SystemExit(f"{scenario}/{stage} failed at fixture lines {lines}")
                if stage == "current":
                    report = json.loads(result.stdout)
                    assert set(report) == {"pending", "original", "charged", "held", "remaining"}
                    assert all(type(value) in (bool, int) for value in report.values())
                    print(json.dumps(report), flush=True)


if __name__ == "__main__":
    main()
