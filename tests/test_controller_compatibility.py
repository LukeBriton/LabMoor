"""Closed, read-only upgrade checks with disposable ledgers."""

import json
import os
import sqlite3
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from threading import Event
from unittest.mock import patch

import pytest

from labmoor import cli, installation
from labmoor.execution import ledger
from labmoor.private import Problem
from labmoor.research import access, compatibility, offline, onboarding, records


@pytest.fixture
def root(tmp_path):
    home = tmp_path / "本机 记录 · 数据"
    onboarding.create(home)
    return home


def database(home):
    return home / "execution" / "ledger.sqlite3"


def test_unsuccessful_first_query_does_not_strand_a_new_controller(tmp_path, capsys):
    home = tmp_path / "首次查询"
    with patch("labmoor.transport._run", side_effect=AssertionError):
        assert cli.main(["--home", str(home), "status", "unknown", "--json"]) != 0
        assert json.loads(capsys.readouterr().out)["error"]["code"] == "UNKNOWN_RUN"
        assert cli.main(["--home", str(home), "runs", "list", "--json"]) == 0
        assert json.loads(capsys.readouterr().out)["runs"] == []
    with records.transaction(home) as db:
        assert not records.keys(db)


def test_first_use_is_not_visible_until_the_base_ledger_commits(tmp_path):
    home = tmp_path / "多个客户端"
    original = ledger.ensure
    started = Event()
    resume = Event()

    def wait_once(db, *tables):
        original(db, *tables)
        if not started.is_set():
            started.set()
            assert resume.wait(15)

    def record(subject):
        with records.transaction(home) as db:
            ledger.audit(db, subject, "test", "ok")

    with patch.object(ledger, "ensure", wait_once), ThreadPoolExecutor(2) as pool:
        first = pool.submit(record, "first")
        try:
            assert started.wait(10)
            assert not database(home).parent.exists()
            pool.submit(record, "second").result(timeout=10)
            original_identity = compatibility.identity(home)
        finally:
            resume.set()
        first.result(timeout=10)
    assert compatibility.identity(home) == original_identity
    assert list(home.iterdir()) == [database(home).parent]
    with offline.view(home) as db:
        assert db.execute("SELECT subject FROM audit ORDER BY rowid").fetchall() == [
            ("second",),
            ("first",),
        ]


@pytest.mark.parametrize("stage", ["base", "operation"])
def test_process_exit_during_first_use_preserves_only_committed_schema(tmp_path, stage):
    home = tmp_path / "初次中断"
    child = """
import os, sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
from labmoor.execution import ledger
from labmoor.research import records
if sys.argv[3] == 'base':
    original = ledger.ensure
    def stop(db, *tables):
        original(db, *tables)
        os._exit(17)
    ledger.ensure = stop
with records.transaction(Path(sys.argv[2])) as db:
    ledger.audit(db, "unfinished", "test", "ok")
    os._exit(17)
"""
    result = subprocess.run(
        [sys.executable, "-I", "-B", "-c", child, Path(ledger.__file__).parents[2], home, stage],
        timeout=20,
    )
    assert result.returncode == 17
    assert database(home).exists() == (stage == "operation")
    with records.transaction(home) as db:
        assert db.execute("PRAGMA quick_check").fetchone() == ("ok",)
        assert db.execute("PRAGMA user_version").fetchone() == (1,)
        assert not db.execute("SELECT * FROM audit").fetchall()
        ledger.audit(db, "retry", "test", "ok")
    assert compatibility.review(home)["runs"] == 0


def test_existing_empty_execution_directory_is_not_a_first_use(tmp_path):
    home = tmp_path / "已存在"
    database(home).parent.mkdir(mode=0o700, parents=True)
    with pytest.raises(Problem, match="LEDGER_MISSING"):
        ledger.runs(home)
    assert not list(database(home).parent.iterdir())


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


@pytest.mark.parametrize(
    "ddl",
    [
        "DROP TABLE research_runs; CREATE TABLE research_runs "
        "(id TEXT PRIMARY KEY, attempt TEXT, plan TEXT UNIQUE, digest TEXT, body BLOB)",
        "DROP TABLE plans; CREATE TABLE plans "
        "(id TEXT PRIMARY KEY, digest TEXT UNIQUE, source TEXT, body TEXT)",
        "CREATE TABLE research_objects_v1(id TEXT, stamp TEXT, body BLOB NOT NULL)",
        "CREATE TABLE future_grants(secret TEXT)",
        "CREATE UNIQUE INDEX extra ON audit(subject)",
        "CREATE TRIGGER mirror AFTER INSERT ON audit BEGIN DELETE FROM research_runs; END",
        "CREATE VIEW masquerade AS SELECT * FROM research_calls",
        "PRAGMA application_id=123",
    ],
)
def test_same_version_with_incompatible_constraints_never_reaches_a_writer(root, ddl):
    with closing(sqlite3.connect(database(root))) as db:
        db.executescript(ddl)
    before = database(root).read_bytes()
    with pytest.raises(Problem, match="LEDGER_SCHEMA"):
        compatibility.review(root)
    with pytest.raises(Problem, match="LEDGER_SCHEMA"), offline.view(root):
        pytest.fail("untrusted ledger reached a reader")
    for writer in (ledger.transaction, access.transaction, records.transaction):
        with pytest.raises(Problem, match="LEDGER_SCHEMA"), writer(root):
            pytest.fail("untrusted ledger reached a writer")
    assert database(root).read_bytes() == before


@pytest.mark.parametrize(
    "ddl",
    [
        "CREATE TABLE unrelated(value INTEGER)",
        "PRAGMA application_id=456",
        "CREATE TABLE orphan(value TEXT); DROP TABLE orphan",
    ],
)
def test_foreign_or_interrupted_version_zero_is_not_a_new_ledger(root, ddl):
    home = root.with_name("另一个工具")
    path = database(home)
    path.parent.mkdir(parents=True, mode=0o700)
    path.touch(mode=0o600)
    with closing(sqlite3.connect(path)) as db:
        db.executescript(ddl)
    before = path.read_bytes()
    with pytest.raises(Problem, match="LEDGER_SCHEMA"), records.transaction(home):
        pytest.fail("foreign database initialized as a controller")
    assert path.read_bytes() == before


@pytest.mark.parametrize("table", ["research_runs", "research_grants", "queue_history"])
def test_no_implicit_reconstruction_of_partial_research_schema(root, table):
    with closing(sqlite3.connect(database(root))) as db:
        db.execute(f"DROP TABLE {table}")
    before = database(root).read_bytes()
    with pytest.raises(Problem, match="LEDGER_MISSING|LEDGER_SCHEMA"), records.transaction(root):
        pytest.fail("partial tables silently recreated")
    assert database(root).read_bytes() == before


def test_optional_feature_cannot_be_reinitialized_after_loss(root):
    with records.transaction(root) as db:
        ledger.audit(db, "item", "research-object-v1", "saved")
    before = database(root).read_bytes()
    with pytest.raises(Problem, match="RESEARCH_LEDGER_MISSING"), records.transaction(root):
        pytest.fail("lost transfer evidence")
    assert database(root).read_bytes() == before


def test_interrupted_upgrade_rolls_back_and_successful_future_upgrade_blocks_writer(root):
    with closing(sqlite3.connect(database(root), isolation_level=None)) as db:
        db.execute("BEGIN IMMEDIATE")
        db.execute("ALTER TABLE research_runs ADD COLUMN extra TEXT")
        db.execute("PRAGMA user_version=2")
    assert compatibility.review(root)["schema"] == 1
    with records.transaction(root) as db:
        ledger.audit(db, "transition", "test", "ok")
    with closing(sqlite3.connect(database(root))) as db:
        db.execute("PRAGMA user_version=2")
    before = database(root).read_bytes()
    with pytest.raises(Problem, match="LEDGER_VERSION"), records.transaction(root):
        pytest.fail("future version accepted")
    assert database(root).read_bytes() == before


@pytest.mark.parametrize("damage", ["removed", "truncated", "alias", "moved_folder"])
def test_dashboard_or_writer_must_not_reset_a_damaged_ledger(root, damage):
    path = database(root)
    if damage == "removed":
        path.unlink()
    if damage == "truncated":
        path.write_bytes(b"")
    if damage == "alias":
        os.link(path, root / "other")
    if damage == "moved_folder":
        (root / "research" / "archives").mkdir(parents=True)
        path.parent.rename(root / "moved")
    before = list(root.rglob("*"))
    for operation in (records.browse, ledger.transaction):
        with pytest.raises(
            Problem, match="LEDGER_MISSING|LEDGER_VERSION|LEDGER_SCHEMA|UNSAFE_PATH"
        ):
            with operation(root):
                pytest.fail("a lost ledger was accepted")
    assert list(root.rglob("*")) == before


def test_write_fails_before_exposing_foreign_operator_ledger(root):
    with records.transaction(root) as db:
        ledger.audit(db, "run", "test", "ok")
    before = database(root).read_bytes()
    with patch.object(ledger, "actor", return_value="other"):
        with pytest.raises(Problem, match="OPERATOR_MISMATCH"), ledger.transaction(root):
            pytest.fail("foreign ledger reached writer")
    assert database(root).read_bytes() == before
