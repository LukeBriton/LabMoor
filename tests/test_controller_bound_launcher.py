"""Managed launcher template and real controller behavior. Only package transport is stubbed."""

from __future__ import annotations

import hashlib
import json
import os
import runpy
import sys
from pathlib import Path
from unittest.mock import patch

import pytest
from test_controller_decisions import root as root
from test_controller_decisions import tree

from labmoor import __version__, installation
from labmoor.controller import desktop, identity, lifecycle, store
from labmoor.private import Problem

INSTALLER = runpy.run_path(str(Path(__file__).resolve().parents[1] / "tools" / "install-local.py"))
MANAGER = "Manage-LabMoor.cmd" if os.name == "nt" else "Manage-LabMoor"
OPEN = "Open-LabMoor.cmd" if os.name == "nt" else "Open-LabMoor"


@pytest.fixture
def app(root, tmp_path):
    folder = tmp_path / "应用 & 助手!"
    folder.mkdir()
    INSTALLER["bind"](
        folder, root.home, root.id, __version__, "test.whl", "9" * 64, local_cpu=True, managed=True
    )
    with patch.object(installation, "package"):
        yield folder


def launch(app, *args):
    entry = app / "workbench.py"
    with patch.object(sys, "argv", [str(entry), *args]), pytest.raises(SystemExit) as caught:
        runpy.run_path(str(entry), run_name="__main__")
    return caught.value.code


def test_manager_is_bound_and_checks_without_pairing(app, root, capsys):
    binding = json.loads((app / "controller.local.json").read_text("ascii"))
    assert binding["format"] == "local-cpu-2"
    raw = (app / MANAGER).read_bytes()
    assert raw.count(b"--manage") == 1 and (app / OPEN).read_bytes() == raw.replace(
        b" --manage", b""
    )
    assert hashlib.sha256(raw).hexdigest() == binding["manager"]
    assert str(root.home).encode() not in raw
    before = tree(root.home)
    assert launch(app, "--check") == 0
    data = json.loads(capsys.readouterr().out)
    assert data["controller_tag"] == root.id[:16]
    assert not {"review", "home", "controller", "ticket", "manager"}.intersection(data)
    with (
        patch.object(desktop, "run") as opened,
        patch.object(lifecycle, "start", side_effect=AssertionError),
    ):
        assert launch(app, "--manage") == 0
        center = opened.call_args.args[0]
        assert center.home == root.home
        assert center.overview()["service"] == "STOPPED"
        assert opened.call_count == 1
    assert tree(root.home) == before and not capsys.readouterr().out


@pytest.mark.parametrize("file", [MANAGER, OPEN, "workbench.py", "controller.local.json"])
def test_changed_managed_files_refuse_even_status(app, root, file):
    target = app / file
    with target.open("ab") as stream:
        stream.write(b"\n")
    before = tree(root.home)
    for arg in ("--check", "--status", "--no-open", "--manage", "--stop"):
        reason = launch(app, arg)
        assert isinstance(reason, str) and ("CHANGED" in reason)
    assert tree(root.home) == before


@pytest.mark.parametrize(
    "args",
    [
        ("--manage", "--stop"),
        ("--home", "other"),
        ("--manage", "path"),
        ("--background",),
    ],
)
def test_no_arbitrary_parameters(app, args):
    with patch.object(installation, "audit", side_effect=AssertionError):
        assert "Only" in launch(app, *args)


def test_missing_gui_leaves_cli_usable(app, root, capsys):
    with patch.object(desktop, "run", side_effect=Problem("MAINTENANCE_UI_UNAVAILABLE", 3)):
        assert "MAINTENANCE_UI_UNAVAILABLE" in launch(app, "--manage")
    assert launch(app, "--status") == 0
    assert json.loads(capsys.readouterr().out)["service"] == "STOPPED"
    assert store.offline(root)["service"] == "STOPPED"


def test_noninteractive_start_reuse_guard_and_graceful_stop(app, root, capsys):
    with patch.object(lifecycle.webbrowser, "open", side_effect=AssertionError):
        try:
            assert launch(app, "--no-open") == 0
            assert "open-" in capsys.readouterr().out
            live = lifecycle.status(root.home)
            assert launch(app, "--no-open") == 0
            assert "open-" in capsys.readouterr().out
            assert lifecycle.status(root.home)["instance"] == live["instance"]
            sessions = set(root.home.rglob("open-*.html"))
            with patch.object(identity, "build", return_value="1" * 64):
                for arg in ("--stop", "--no-open"):
                    assert "DIFFERENT_BUILD" in launch(app, arg)
                assert launch(app, "--status") == 0
                assert json.loads(capsys.readouterr().out)["instance"] == live["instance"]
            assert set(root.home.rglob("open-*.html")) == sessions
            assert launch(app, "--stop") == 0
            stopped = json.loads(capsys.readouterr().out)
            assert stopped["ok"] and stopped["service"] == "STOPPED"
            assert stopped["instance"] == live["instance"]
        finally:
            if lifecycle.status(root.home)["service"] == "ONLINE":
                lifecycle.stop(root.home)


def test_open_refuses_unconfirmed_exit_and_requires_operator_choice(app, root):
    with store.authority(root) as active:
        active.shutdown(failed=True)
    before = tree(root.home)
    for arg in ("--no-open", "--stop"):
        assert "RECOVERY_REQUIRED" in launch(app, arg)
    assert tree(root.home) == before


def test_do_not_bind_manager_to_research_root(tmp_path):
    with pytest.raises(INSTALLER["Refused"], match="CPU_ROOT_REQUIRED"):
        INSTALLER["bind"](
            tmp_path,
            tmp_path / "legacy",
            "f" * 64,
            __version__,
            "test.whl",
            "9" * 64,
            local_cpu=False,
            managed=True,
        )
    assert not list(tmp_path.iterdir())
