"""No live permissions, arbitrary paths or restore step in private record exports."""

import hashlib
import json
import os
import zipfile
from datetime import timedelta
from pathlib import Path
from unittest.mock import patch

import pytest
from test_research_cli import call
from test_research_control import peer as peer
from test_research_local_drafts import freeze
from test_research_routes import register
from test_research_verification import collected, ledger, offline_state

from labmoor import state, transport
from labmoor.execution import ledger as audit
from labmoor.private import Problem, encode
from labmoor.research import access, backup, offline, onboarding, records
from labmoor.research import backup_archive as archive


@pytest.fixture
def home(tmp_path):
    root = tmp_path / "本机数据 & 私有"
    onboarding.create(root)
    return root


def revoke(root):
    with offline.view(root) as db:
        keys = db.execute("SELECT id FROM research_grants WHERE revoked IS NULL").fetchall()
    for (key,) in keys:
        access.revoke(root, key)


def location(root, key):
    return root / "research" / "backups" / (key + ".zip")


def saved(root):
    stamp = backup.prepare(root, None)["confirm"]
    return backup.prepare(root, stamp)["key"]


def test_only_verified_experiment_records_and_original_frozen_inputs(peer, capsys):
    root = peer.home
    run = collected(peer)
    route = register(peer, run)
    revoke(root)
    for relative in (
        "research/objects/result.bin",
        "research/sessions/view",
        "research/shares/secret.json",
        "research/hosts/other.json",
        "research/snapshots/unreferenced",
        "config.local.toml",
    ):
        path = root / relative
        path.parent.mkdir(exist_ok=True, parents=True)
        path.write_bytes(b"never export me")
    before = offline_state(root)
    with (
        patch.object(transport, "_run", side_effect=AssertionError),
        patch.object(records, "transaction", side_effect=AssertionError),
    ):
        info = call(capsys, root, "backup")["backup"]
        assert not info["saved"] and not info["restore"] and info["sensitive"]
        assert not info["includes_large_objects"] and not info["includes_transport"]
        assert info["sources"] == info["runners"] == info["runs"] == 1
        assert offline_state(root) == before
        result = call(capsys, root, "backup", "--confirm", info["confirm"])["backup"]
        assert not result["includes_transport"]
        path = location(root, result["key"])
        assert path.is_file() and result["saved"] and not result["network"]
        assert result["key"] == hashlib.sha256(path.read_bytes()).hexdigest()
        assert b"never export me" not in path.read_bytes()
        after = offline_state(root)
        verified = call(capsys, root, "backup-check", "--key", result["key"])["backup"]
        assert verified["verified"] and verified["same_ledger_file"]
        assert not verified["includes_transport"]
        assert after == offline_state(root)
        assert all(after.get(k) == v for k, v in before.items())
        assert peer.host.id not in json.dumps(info)
        assert str(root) not in json.dumps(verified)
        assert "confirm" not in result
    with zipfile.ZipFile(path) as archive_file:
        assert archive_file.read("ledger.sqlite3") == ledger(root).read_bytes()
        assert f"routes/{route}.json" in archive_file.namelist()
        names = archive_file.namelist()
        assert len(names) == 7 and names[-1] == "manifest.json"
        assert not any(
            "inventory" in item or "sessions" in item or "transport" in item for item in names
        )
        assert archive_file.testzip() is None
    if os.name != "nt":
        assert path.stat().st_mode & 0o077 == 0


def test_plan_without_execution_keeps_manifest_and_does_not_require_source_bytes(peer):
    plan, _, _ = peer.prepare()
    revoke(peer.home)
    with patch("labmoor.research.workspace.select", side_effect=AssertionError):
        preview = backup.prepare(peer.home, None)
        assert preview["sources"] == 0 and not preview["runs"]
        path = location(peer.home, saved(peer.home))
        with zipfile.ZipFile(path) as contents:
            assert plan["snapshot"].encode() in contents.read("ledger.sqlite3")
            assert not any(k.startswith("sources/") for k in contents.namelist())
    draft = freeze(peer)
    assert draft["snapshot"] == plan["snapshot"]
    assert backup.prepare(peer.home, None)["sources"] == 1
    (peer.home / "research" / "snapshots" / draft["snapshot"]).unlink()
    with pytest.raises(Problem, match="SOURCE_MISMATCH"):
        backup.prepare(peer.home, None)


def test_closed_controller_and_grant_requirement(peer):
    collected(peer)
    with pytest.raises(Problem, match="AUTHORITY_UNSETTLED"):
        backup.prepare(peer.home, None)
    revoke(peer.home)
    for kind in ("writer", "workbench"):
        with access.local_lock(peer.home, kind), pytest.raises(Problem, match="CONTROLLER_BUSY"):
            backup.prepare(peer.home, None)
    with records.transaction(peer.home) as db:
        db.execute("UPDATE research_calls SET finished=NULL")
    with pytest.raises(Problem, match="AUTHORITY_UNSETTLED"):
        backup.prepare(peer.home, None)


def test_ledger_and_binding_are_part_of_the_preview(home):
    stamp = backup.prepare(home, None)["confirm"]
    with records.transaction(home) as db:
        audit.audit(db, "local", "test", "another")
    with pytest.raises(Problem, match="REVIEW_REQUIRED"):
        backup.prepare(home, stamp)
    assert not (home / "research" / "backups").exists()
    current = backup.prepare(home, None)
    with patch.object(state, "now", return_value=state.now() + timedelta(minutes=5)):
        with pytest.raises(Problem, match="APPROVAL_EXPIRED"):
            backup.prepare(home, current["confirm"])


def test_conflicting_destination_and_damaged_zip_are_never_replaced(home):
    stamp = backup.prepare(home, None)["confirm"]
    first = backup.prepare(home, stamp)
    key = first["key"]
    path = location(home, key)
    before = path.stat().st_mtime_ns
    assert backup.prepare(home, stamp) == first
    assert path.stat().st_mtime_ns == before
    path.write_bytes(b"existing")
    with pytest.raises(Problem, match="BACKUP_DIGEST"):
        backup.prepare(home, stamp)
    assert path.read_bytes() == b"existing" and list(path.parent.iterdir()) == [path]
    with pytest.raises(Problem, match="BACKUP_DIGEST"):
        backup.verify(home, key)


def test_archive_can_be_checked_without_a_writable_or_recreated_ledger(home):
    key = saved(home)
    path = location(home, key)
    ledger(home).rename(home / "unavailable")
    result = backup.verify(home, key)
    assert result["verified"] and not result["same_ledger_file"] and not ledger(home).exists()
    other = home.with_name("other")
    onboarding.create(other)
    dest = location(other, key)
    dest.parent.mkdir(parents=True, mode=0o700)
    dest.write_bytes(path.read_bytes())
    with pytest.raises(Problem, match="BACKUP_BINDING"):
        backup.verify(other, key)


@pytest.mark.parametrize("name", ["../unsafe", "/absolute", "ledger.sqlite3", "secret.json"])
def test_member_and_manifest_check_even_with_recomputed_whole_digest(home, name):
    path = home / "hostile"
    with zipfile.ZipFile(path, "w") as target:
        target.writestr(archive.entry(name), b"data")
        target.writestr(archive.entry("manifest.json"), encode(dict(inventory={})))
    with pytest.raises(Problem, match="BACKUP_(DIGEST|MEMBER)"):
        archive.inspect(path, archive.checksum(path))
    assert not (home.parent / "unsafe").exists()


def test_refuse_partial_write_and_changed_member(home):
    body = dict(inventory=archive.inventory([("ledger.sqlite3", [b"before"])]))
    before = list(home.iterdir())
    with pytest.raises(Problem, match="INPUT_CHANGED"):
        archive.publish(home, body, [("ledger.sqlite3", [b"after"])])
    with patch.object(os, "fsync", side_effect=OSError), pytest.raises(OSError):
        archive.publish(home, body, [("ledger.sqlite3", [b"before"])])
    assert before == list(home.iterdir())


def test_bound_and_aliased_files(home):
    with patch.object(archive, "LIMIT", 4096), pytest.raises(Problem, match="BACKUP_LIMIT"):
        backup.prepare(home, None)
    key = saved(home)
    path = location(home, key)
    os.link(path, home / "other")
    with pytest.raises(Problem, match="UNSAFE_PATH"):
        backup.verify(home, key)
    with patch.object(Path, "lstat", side_effect=AssertionError), pytest.raises(Problem):
        backup.verify(home, "../records")


def test_untrusted_changed_registration_and_source(peer):
    collected(peer)
    revoke(peer.home)
    project = next((peer.home / "research" / "projects").glob("*.json"))
    original = project.read_bytes()
    project.write_bytes(original + b" ")
    with pytest.raises(Problem, match="ASSOCIATION_CHANGED"):
        backup.prepare(peer.home, None)
    project.write_bytes(original)
    snapshot = next((peer.home / "research" / "snapshots").iterdir())
    snapshot.write_bytes(b"changed")
    with pytest.raises(Problem):
        backup.prepare(peer.home, None)


@pytest.mark.skipif(os.name == "nt", reason="POSIX permissions")
def test_refuse_group_readable_destination(home):
    info = backup.prepare(home, None)
    root = home / "research" / "backups"
    root.mkdir(parents=True)
    root.chmod(0o755)
    with pytest.raises(Problem, match="UNSAFE_BACKUP"):
        backup.prepare(home, info["confirm"])
    assert not list(root.iterdir())
