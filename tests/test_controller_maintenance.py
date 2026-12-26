"""Real service and maintenance decisions against disposable local CPU roots."""

from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch

import pytest
from test_controller_decisions import project, tree, write
from test_controller_decisions import root as root

from labmoor import __version__
from labmoor.controller import (
    API,
    SCHEMA,
    TARGET,
    backup,
    client,
    identity,
    lifecycle,
    maintenance,
    store,
)
from labmoor.private import Problem, encode


def report(root):
    return dict(
        ok=True,
        controller_tag=root.id[:16],
        version=__version__,
        api=API,
        target=TARGET,
        schema=SCHEMA,
        build=identity.build(),
        wheel_sha256="9" * 64,
    )


@pytest.fixture
def center(root):
    return maintenance.Center(root.home, root.id, report(root))


def turn(center, action):
    current = center.overview()
    assert action in current["actions"]
    return center.control(action, current["ticket"])


def stop_if_running(root):
    if lifecycle.status(root.home)["service"] == "ONLINE":
        lifecycle.stop(root.home)


@pytest.mark.parametrize(
    "changes",
    [
        dict(build="a" * 64),
        dict(version="unknown"),
        dict(wheel_sha256="bad"),
        dict(api="other"),
        dict(schema=1),
        dict(target="research"),
        dict(controller_tag="wrong"),
        dict(ok=False),
    ],
)
def test_invalid_installation_report(root, changes):
    with pytest.raises(Problem):
        maintenance.Center(root.home, root.id, dict(report(root), **changes))
    with pytest.raises(Problem, match="CONTROLLER_CHANGED"):
        maintenance.Center(root.home, identity.new_id(), report(root))


def test_opening_and_inspection_do_not_start_bind_or_lock(center, root, tmp_path):
    before = tree(root.home)
    with (
        patch.object(lifecycle, "start", side_effect=AssertionError),
        patch.object(client, "exchange", side_effect=AssertionError),
    ):
        summary = center.overview()
        assert summary["service"] == "STOPPED" and summary["actions"] == ["start"]
        assert not any(summary["counts"].values())
        assert summary["controller_tag"] == root.id[:16]
        review = center.inspect(root.home)
        assert review["schema"] == SCHEMA and review["counts"]["events"] == 1
        with pytest.raises(Problem, match="REVIEW_REQUIRED"):
            center.control("open", summary["ticket"])
        with pytest.raises(Problem, match="REVIEW_REQUIRED"):
            center.control("start", summary["ticket"])
        with pytest.raises(Problem, match="CONTROLLER_MISSING"):
            center.inspect(tmp_path / "absent")
        assert not (tmp_path / "absent").exists()
    serialized = encode([summary, review])
    assert encode(str(root.home)) not in serialized and encode(root.id) not in serialized
    assert tree(root.home) == before


def test_mixed_service_instance_actions_do_not_target_replacements(center, root):
    try:
        assert turn(center, "start") == dict(action="start")
        assert center.overview()["service"] == "ONLINE"
        assert turn(center, "pause") == dict(action="pause")
        assert center.overview()["mode"] == "PAUSED"
        assert turn(center, "resume") == dict(action="resume")
        with patch.object(lifecycle.webbrowser, "open", return_value=False) as browser:
            data = turn(center, "open")
        assert data["action"] == "open" and data["opened"] is False
        assert (root.home / data["launcher"]).is_file() and browser.call_count == 1
        with pytest.raises(Problem, match="CONTROLLER_BUSY"):
            center.inspect(root.home)
        old = center.overview()
        first = lifecycle.status(root.home)
        second = lifecycle.restart(root.home)
        assert first["instance"] != second["instance"]
        with pytest.raises(Problem, match="REVIEW_REQUIRED"):
            center.control("stop", old["ticket"])
        with pytest.raises(Problem, match="REVIEW_REQUIRED"):
            lifecycle.open_page(root.home, browser=False, expected=first)
        with pytest.raises(Problem, match="REVIEW_REQUIRED"):
            lifecycle.reviewed(root.home, "pause", first)
        assert lifecycle.status(root.home)["instance"] == second["instance"]
        assert turn(center, "stop") == dict(action="stop")
        assert center.overview()["service"] == "STOPPED"
    finally:
        stop_if_running(root)


def test_reviewed_mode_checked_at_write_and_pairing_boundary(center, root):
    try:
        turn(center, "start")
        prior = lifecycle.status(root.home)
        ticket = center.overview()["ticket"]
        client.call(root.home, "pause", dict(request=identity.new_id()))
        for action in ("stop", "resume", "drain", "open"):
            if action == "stop":
                with pytest.raises(Problem, match="REVIEW_REQUIRED"):
                    center.control("stop", ticket)
            else:
                with pytest.raises(Problem, match="REVIEW_REQUIRED"):
                    lifecycle.reviewed(root.home, action, prior)
        assert lifecycle.status(root.home)["mode"] == "PAUSED"
        assert not list(root.home.rglob("open-*.html"))
        ticket = center.overview()["ticket"]
        with ThreadPoolExecutor(max_workers=2) as pool:
            calls = [pool.submit(center.control, "resume", ticket) for _ in range(2)]
        assert sum(call.exception() is None for call in calls) == 1
        assert sum(isinstance(call.exception(), Problem) for call in calls) == 1
        assert lifecycle.status(root.home)["mode"] == "RUNNING"
    finally:
        stop_if_running(root)


def test_start_review_rechecked_inside_writer_after_intervening_service(center, root):
    ticket = center.overview()["ticket"]
    with store.authority(root) as active:
        project(active)
    original = tree(root.home)
    with pytest.raises(Problem, match="REVIEW_REQUIRED"):
        center.control("start", ticket)
    assert lifecycle.status(root.home)["service"] == "STOPPED" and tree(root.home) == original


def test_recover_requires_explicit_action_after_unclean_exit(center, root):
    with store.authority(root) as active:
        write(active, "pause")
        active.shutdown(failed=True)
    before = tree(root.home)
    info = center.overview()
    assert info["service"] == "UNCONFIRMED" and info["actions"] == ["recover"]
    with pytest.raises(Problem, match="REVIEW_REQUIRED"):
        center.control("start", info["ticket"])
    assert tree(root.home) == before
    try:
        assert turn(center, "recover") == dict(action="recover")
        assert center.overview()["mode"] == "PAUSED"
        events = client.call(root.home, "events", {})["items"]
        assert sum(row["state"] == "UNCLEAN_EXIT" for row in events) == 1
    finally:
        stop_if_running(root)


def test_active_different_build_is_informational_only(center, root):
    try:
        turn(center, "start")
        live = lifecycle.status(root.home)
        with patch.object(identity, "build", return_value="0" * 64):
            status = center.overview()
            assert status["service"] == "DIFFERENT_BUILD" and not status["actions"]
            with pytest.raises(Problem, match="REVIEW_REQUIRED"):
                center.control("stop", status["ticket"])
        assert lifecycle.status(root.home)["instance"] == live["instance"]
    finally:
        stop_if_running(root)


def test_backup_review_stale_source_or_input_does_not_create_archive(center, root, tmp_path):
    source = store.initialize(tmp_path / "另一处")
    package = tmp_path / "复核归档.lmb"
    with pytest.raises(Problem, match="REVIEW_REQUIRED"):
        center.export(root.home, package, center.inspect(source.home)["ticket"])
    review = center.inspect(source.home)
    with store.authority(source) as active:
        write(active, "pause")
    with pytest.raises(Problem, match="REVIEW_REQUIRED"):
        center.export(source.home, package, review["ticket"])
    assert not package.exists()
    approved = center.inspect(source.home)
    with pytest.raises(Problem, match="CONTROLLER_BUSY"), store.authority(source):
        center.export(source.home, package, approved["ticket"])
    assert not package.exists()
    assert center.home == root.home


def test_stopped_export_verify_dry_run_and_no_automatic_rebinding(center, root, tmp_path):
    old = store.initialize(tmp_path / "原目录")
    with store.authority(old) as active:
        project(active)
    before = tree(old.home)
    file = tmp_path / "私有历史.lmb"
    target = tmp_path / "恢复 & 新"
    source = center.inspect(old.home)
    verified = center.export(old.home, file, source["ticket"])
    sha = verified["sha256"]
    assert center.verify(file, sha) == verified
    with pytest.raises(Problem):
        center.verify(file, "0" * 64)
    preview = center.rehearse(file, sha, target)
    assert preview["dry_run"] and not target.exists()
    restored = center.restore(file, sha, target, preview["ticket"])
    assert restored["counts"] == preview["counts"]
    assert restored["controller_tag"] not in (old.id[:16], root.id[:16])
    assert restored["service"] == "STOPPED" and restored["mode"] == "PAUSED"
    assert tree(old.home) == before
    assert center.home == root.home and center.overview()["controller_tag"] == root.id[:16]
    assert store.offline(identity.load(target))["service"] == "STOPPED"
    with pytest.raises(Problem, match="REVIEW_REQUIRED"):
        center.restore(file, sha, target, preview["ticket"])


@pytest.mark.parametrize(
    "changed", ["file", "digest", "target", "window", "verify", "occupied", "bytes"]
)
def test_restore_rehearsal_is_bound_to_reviewed_choices(center, root, tmp_path, changed):
    file = tmp_path / "source.lmb"
    sha = backup.export(root.home, file)["sha256"]
    target = tmp_path / "restore"
    ticket = center.rehearse(file, sha, target)["ticket"]
    if changed == "file":
        copy = tmp_path / "copy.lmb"
        copy.write_bytes(file.read_bytes())
        file = copy
    elif changed == "digest":
        sha = "b" * 64
    elif changed == "target":
        target = tmp_path / "another"
    elif changed == "window":
        center = maintenance.Center(root.home, root.id, report(root))
    elif changed == "verify":
        center.verify(file, sha)
    elif changed == "occupied":
        target.mkdir()
    elif changed == "bytes":
        file.write_bytes(file.read_bytes()[:-1])
    with pytest.raises(Problem):
        center.restore(file, sha, target, ticket)
    with pytest.raises(Problem, match="REVIEW_REQUIRED"):
        center.restore(file, sha, target, ticket)
    assert not target.exists() or not list(target.iterdir())
