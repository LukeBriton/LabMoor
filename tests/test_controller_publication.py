"""Initialization retries only a transient Windows failure of the last rename."""

from __future__ import annotations

import os
from contextlib import closing
from pathlib import Path
from types import SimpleNamespace

import pytest

from labmoor.controller import identity, store
from labmoor.private import Problem

WINDOWS = pytest.mark.skipif(os.name != "nt", reason="Windows directory sharing semantics")


@WINDOWS
@pytest.mark.parametrize("release", [True, False])
def test_native_open_ledger_during_initialization(tmp_path, monkeypatch, release):
    """Hold a real file handle across the first rename or through the entire budget."""
    target = tmp_path / "复验 & 恢复"
    publish = store._publish_initialized
    waits = []

    def publish_with_reader(stage, home):
        with (stage / "execution/ledger.sqlite3").open("rb") as reader:

            def backoff(delay):
                waits.append(delay)
                if release:
                    reader.close()

            monkeypatch.setattr(store, "sleep", backoff)
            publish(stage, home)

    monkeypatch.setattr(store, "_publish_initialized", publish_with_reader)
    if release:
        root = store.initialize(target)
        assert waits == [0.01]
        assert identity.load(target) == root
        with closing(store.connect(root.db, readonly=True)) as db:
            assert store.verify_events(db) == 1
            assert db.execute("SELECT state FROM events").fetchone()[0] == "INITIALIZED"
    else:
        with pytest.raises(PermissionError) as error:
            store.initialize(target)
        assert error.value.winerror in (5, 32)
        assert waits == [0.01, 0.02, 0.04, 0.08]
        assert not list(tmp_path.iterdir())


@WINDOWS
def test_native_publication_never_replaces_an_empty_competing_directory(tmp_path, monkeypatch):
    target = tmp_path / "occupied"
    rename = Path.rename

    def race(stage, home):
        if home == target:
            target.mkdir()
        return rename(stage, home)

    monkeypatch.setattr(Path, "rename", race)
    with pytest.raises(FileExistsError):
        store.initialize(target)
    assert target.is_dir() and not list(target.iterdir())


@pytest.fixture
def staged(tmp_path):
    base = tmp_path / "stage"
    base.mkdir()
    return store.initialize(base / "controller").home, tmp_path / "target"


def failed_rename(monkeypatch, system, code):
    # Change only this module's platform view. Keep pathlib and the filesystem native.
    monkeypatch.setattr(store, "os", SimpleNamespace(name=system, path=os.path))
    attempts = []

    def refuse(stage, home):
        attempts.append((stage, home))
        error = PermissionError(13, "busy")
        if code is not None:
            error.winerror = code
        raise error

    monkeypatch.setattr(Path, "rename", refuse)
    return attempts


@pytest.mark.parametrize(
    ("system", "code"), [("posix", None), ("posix", 5), ("nt", None), ("nt", 3), ("nt", 183)]
)
def test_other_errors_propagate_immediately(staged, monkeypatch, system, code):
    attempts = failed_rename(monkeypatch, system, code)
    monkeypatch.setattr(store, "sleep", lambda _: pytest.fail("unexpected retry"))
    with pytest.raises(PermissionError):
        store._publish_initialized(*staged)
    assert attempts == [staged]


@pytest.mark.parametrize("change", ["destination", "substituted", "modified", "missing"])
def test_recheck_after_sharing_violation(staged, tmp_path, monkeypatch, change):
    stage, home = staged
    other = store.initialize(tmp_path / "replacement").home
    rename = Path.rename
    attempts = failed_rename(monkeypatch, "nt", 32)

    def race(delay):
        assert delay == 0.01
        if change == "destination":
            home.mkdir()
            (home / "owner.txt").write_bytes(b"winner")
        elif change == "modified":
            (stage / "controller.json").write_bytes(b"changed")
        else:
            rename(stage, tmp_path / "original")
            if change == "substituted":
                rename(other, stage)

    monkeypatch.setattr(store, "sleep", race)
    if change == "missing":
        with pytest.raises(FileNotFoundError):
            store._publish_initialized(stage, home)
    else:
        expected = "ROOT_EXISTS" if change == "destination" else "CONTROLLER_CHANGED"
        with pytest.raises(Problem, match=expected):
            store._publish_initialized(stage, home)
    assert attempts == [staged]
    if change == "destination":
        assert (home / "owner.txt").read_bytes() == b"winner"
    else:
        assert not home.exists()
