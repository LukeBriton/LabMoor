"""Closed, read-only upgrade checks with disposable ledgers."""

import json
import os
import sqlite3
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

import pytest

from labmoor import cli, installation
from labmoor.execution import ledger
from labmoor.private import Problem
from labmoor.research import access, compatibility, onboarding, records


@pytest.fixture
def root(tmp_path):
    home = tmp_path / "本机 记录 · 数据"
    onboarding.create(home)
    return home


def database(home):
    return home / "execution" / "ledger.sqlite3"


def test_identify_without_migration_or_unintended_setup(root, capsys):
    before = database(root).read_bytes()
    listing = list(root.rglob("*"))
    assert cli.main(["--home", str(root), "research", "check-controller", "--json"]) == 0
    raw = capsys.readouterr().out
    assert root.name not in raw
    data = json.loads(raw)["compatibility"]
    tag = compatibility.identity(root)
    assert data == dict(
        controller_tag=tag[:16], runs=0, deployments=0, schema=1, migration=False, network=False
    )
    assert database(root).read_bytes() == before and list(root.rglob("*")) == listing
    with records.transaction(root) as db:
        ledger.audit(db, "test", "test", "ok")
    assert compatibility.review(root)["controller"] == tag
    other = root.with_name("another")
    onboarding.create(other)
    assert compatibility.identity(other) != tag


@pytest.mark.parametrize("kind", ["workbench", "writer"])
def test_refuse_open_controller_and_reopen_after_release(root, kind):
    with access.local_lock(root, kind):
        with pytest.raises(Problem, match="CONTROLLER_BUSY"):
            compatibility.review(root)
    assert compatibility.review(root)["runs"] == 0


@pytest.mark.parametrize("suffix", ["-journal", "-wal", "-shm"])
def test_no_automatic_transaction_recovery(root, suffix):
    path = Path(str(database(root)) + suffix)
    path.write_bytes(b"pending")
    with patch.object(sqlite3, "connect", side_effect=AssertionError):
        with pytest.raises(Problem, match="LEDGER_SIDECAR"):
            compatibility.review(root)
    assert path.read_bytes() == b"pending"


@pytest.mark.parametrize(
    ("statement", "code"),
    [
        ("PRAGMA user_version=42", "LEDGER_VERSION"),
        ("DROP TABLE research_runs", "RESEARCH_LEDGER_MISSING"),
        ("DROP TABLE research_plan_closures", "LEDGER_SCHEMA"),
        ("DROP TABLE queue_history", "LEDGER_SCHEMA"),
        ("ALTER TABLE research_runs ADD COLUMN extra TEXT", "LEDGER_SCHEMA"),
        ("INSERT INTO audit VALUES('','another','','','')", "CONTROLLER_OWNER_CHANGED"),
        ("PRAGMA journal_mode=WAL", "LEDGER_FORMAT"),
    ],
)
def test_refuse_future_foreign_or_incompatible_ledger(root, statement, code):
    with closing(sqlite3.connect(database(root))) as db:
        db.execute(statement)
        db.commit()
    before = database(root).read_bytes()
    with pytest.raises(Problem, match=code):
        compatibility.review(root)
    assert database(root).read_bytes() == before


def test_reject_nonlocal_or_aliased_ledger_and_corruption(root):
    with patch.object(Path, "lstat", side_effect=AssertionError):
        with pytest.raises(Problem):
            compatibility.review(Path("//example.invalid/home"))
    link = root / "alias"
    os.link(database(root), link)
    with pytest.raises(Problem, match="UNSAFE_PATH"):
        compatibility.review(root)
    link.unlink()
    database(root).write_bytes(b"invalid")
    with pytest.raises(Problem, match="LEDGER_FORMAT"):
        compatibility.review(root)


def test_check_all_frozen_recovery_paths():
    installation.frozen()
    with patch.object(installation.deployment, "command", return_value="wrong"):
        with pytest.raises(Problem, match="RECOVERY_FILES_CHANGED"):
            installation.frozen()
