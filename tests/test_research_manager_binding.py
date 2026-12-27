"""Isolated installation routing without installing a wheel, running a service or opening Tk."""

from __future__ import annotations

import hashlib
import json
import os
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import call, patch

import pytest
from test_workbench_background_cli import CHECKSUM, INSTALLER, Bound

from labmoor import __version__, cli, installation, workbench
from labmoor.private import Problem
from labmoor.research import access, compatibility, onboarding
from labmoor.workbench import managed

OPEN = "Open-LabMoor.cmd" if os.name == "nt" else "Open-LabMoor"
MANAGER = "Manage-LabMoor.cmd" if os.name == "nt" else "Manage-LabMoor"
LINK = "controller.local.json"


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


@pytest.fixture
def bound(tmp_path: Path) -> Bound:
    app, home = tmp_path / "应用 & 空格", tmp_path / "研究 & 根"
    app.mkdir()
    onboarding.create(home)
    key = compatibility.identity(home)
    INSTALLER["bind"](app, home, key, __version__, "fixture.whl", CHECKSUM, research_manager=True)
    return Bound(app, home, key)


def test_capability_probe_also_works_on_legacy_packages(capsys: pytest.CaptureFixture[str]) -> None:
    probe = INSTALLER["RESEARCH_CAPABILITY"]
    exec(probe, {})
    assert capsys.readouterr().out == "research-maintenance-1\n"
    with patch.object(installation, "RESEARCH_MANAGER"):
        del installation.RESEARCH_MANAGER
        exec(probe, {})
        assert capsys.readouterr().out == "legacy\n"


@pytest.mark.parametrize(
    "feature,kind",
    [("legacy", "local-2"), ("research-maintenance-1", "local-3"), ("unsupported", None)],
)
def test_only_a_verified_wheel_selects_the_binding(
    tmp_path: Path, feature: str, kind: str | None
) -> None:
    app, home = tmp_path / "app", tmp_path / "home"
    wheel = tmp_path / f"labmoor-{__version__}-py3-none-any.whl"
    wheel.write_bytes(b"synthetic")
    key = "b" * 64
    steps: list[str] = []

    def command(executable: Path, args: list[str], step: str) -> str:
        steps.append(step)
        if step == "INSTALLED_FILES_INVALID":
            assert args[:2] == ["-c", INSTALLER["VERIFY"]]
            return __version__
        if step == "CAPABILITIES_UNAVAILABLE":
            assert steps[-2] == "INSTALLED_FILES_INVALID"
            assert executable == app / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
            assert args == ["-c", INSTALLER["RESEARCH_CAPABILITY"]]
            return feature
        if step == "CONTROLLER_UNAVAILABLE":
            return key
        if step == "APP_CHECK_FAILED":
            assert args == [str(app / "workbench.py"), "--check"]
            return json.dumps(dict(ok=True, version=__version__, controller_tag=key[:16], runs=0))
        return ""

    # Model the isolated parent only in this script's globals. No command is executed.
    install = INSTALLER["install"]
    parent = SimpleNamespace(
        executable=sys.executable,
        version_info=sys.version_info,
        flags=SimpleNamespace(isolated=True),
    )
    with patch.dict(install.__globals__, command=command, sys=parent):
        if kind is None:
            with pytest.raises(INSTALLER["Refused"], match="CAPABILITIES_UNAVAILABLE"):
                install(wheel, digest(wheel), app, home, True)
            assert "INITIALIZATION_FAILED" not in steps and not (app / LINK).exists()
            return
        assert install(wheel, digest(wheel), app, home, True) == __version__
    assert steps.index("CAPABILITIES_UNAVAILABLE") < steps.index("INITIALIZATION_FAILED")
    assert installation.binding(app, digest(app / LINK))["format"] == kind
    assert (app / MANAGER).exists() == (kind == "local-3")


def test_manager_is_a_fixed_isolated_invocation_bound_to_the_entry(bound: Bound) -> None:
    app = bound.app
    link = installation.binding(app, digest(app / LINK))
    assert link["format"] == "local-3" and link["manager"] == digest(app / MANAGER)
    script = (app / MANAGER).read_bytes()
    assert script == (app / OPEN).read_bytes().replace(b'workbench.py"', b'workbench.py" --manage')
    assert script.count(b" --manage") == 1 and b" -I -B -X utf8 " in script
    assert all(token not in script for token in (b"%*", b"$@", str(bound.home).encode()))
    if os.name != "nt":
        assert (app / MANAGER).stat().st_mode & 0o777 == 0o700


def test_manage_can_open_while_running_but_check_stays_offline(
    bound: Bound, capsys: pytest.CaptureFixture[str]
) -> None:
    with (
        patch.object(workbench, "desktop", create=True) as desktop,
        patch.object(workbench, "maintenance", create=True) as maintenance,
        patch.object(installation, "package"),
        patch.object(cli, "main", side_effect=AssertionError),
        patch.object(managed, "run", side_effect=AssertionError),
        patch.object(managed, "return_to_running", side_effect=AssertionError),
    ):
        with access.local_lock(bound.home, "workbench"):
            assert bound.launch("--manage") == 0
            maintenance.Center.assert_called_once_with(bound.app, digest(bound.app / LINK))
            desktop.run.assert_called_once_with(maintenance.Center.return_value)
            assert "CONTROLLER_BUSY" in str(bound.launch("--check"))
            assert not capsys.readouterr().out
        assert bound.launch("--check") == 0
        report = json.loads(capsys.readouterr().out)
        assert report["ok"] is True and report["network"] is False
        assert report["controller_tag"] == bound.controller[:16]


def test_missing_ui_has_a_safe_command_fallback(bound: Bound) -> None:
    with (
        patch.object(workbench, "desktop", create=True) as desktop,
        patch.object(workbench, "maintenance", create=True),
        patch.object(cli, "main", side_effect=AssertionError),
        patch.object(managed, "run", side_effect=AssertionError),
    ):
        desktop.run.side_effect = Problem("MAINTENANCE_UI_UNAVAILABLE", 3)
        message = str(bound.launch("--manage"))
        assert "MAINTENANCE_UI_UNAVAILABLE" in message and "workbench.py --status" in message
        assert str(bound.home) not in message and str(bound.app) not in message
        desktop.run.side_effect = OSError("PRIVATE")
        assert "PRIVATE" not in str(bound.launch("--manage"))


@pytest.mark.parametrize("name", [MANAGER, OPEN, LINK, "workbench.py"])
def test_changed_files_block_management_and_control(bound: Bound, name: str) -> None:
    with (bound.app / name).open("ab") as stream:
        stream.write(b"\n")
    with (
        patch.object(workbench, "maintenance", create=True) as maintenance,
        patch.object(workbench, "desktop", create=True) as desktop,
        patch.object(installation, "package") as package,
    ):
        for args in (("--manage",), ("--check",), ("--stop",), ()):
            assert "CHANGED" in str(bound.launch(*args))
        package.assert_not_called()
        maintenance.Center.assert_not_called()
        desktop.run.assert_not_called()


@pytest.mark.parametrize("cpu,manager", [(False, False), (True, False), (True, True)])
def test_legacy_and_cpu_bindings_cannot_enter_research_management(
    tmp_path: Path, cpu: bool, manager: bool
) -> None:
    root = Bound(tmp_path / "App", tmp_path / "root", "a" * (32 if cpu else 64))
    root.app.mkdir()
    INSTALLER["bind"](
        root.app,
        root.home,
        root.controller,
        __version__,
        "fixture.whl",
        CHECKSUM,
        local_cpu=cpu,
        managed=manager,
    )
    with pytest.raises(Problem, match="INCOMPATIBLE"):
        installation.manage(root.app, digest(root.app / LINK))
    if not manager:
        assert "Only" in str(root.launch("--manage"))
        assert not (root.app / MANAGER).exists()
    assert not root.home.exists()


def test_manage_never_accepts_extra_arguments(bound: Bound) -> None:
    with patch.object(installation, "manage") as enter:
        for arg in ("--no-open", "--check", "--background", "--manage", "PRIVATE"):
            message = str(bound.launch("--manage", arg))
            assert "Only" in message and "PRIVATE" not in message
        enter.assert_not_called()


def test_local_3_keeps_foreground_background_and_return_routes(
    bound: Bound, capsys: pytest.CaptureFixture[str]
) -> None:
    with (
        patch.object(cli, "main", return_value=0) as foreground,
        patch.object(installation, "package") as package,
        patch.object(managed, "run", return_value={"service": "STOPPED"}) as control,
        patch.object(managed, "return_to_running") as revisit,
    ):
        for args in ([], ["--no-open"]):
            assert bound.launch(*args) == 0
            foreground.assert_called_with(["--home", str(bound.home), "workbench", *args])
        with access.local_lock(bound.home, "workbench"):
            assert bound.launch() == 0
            assert capsys.readouterr().out == "revisited true\n"
            assert "CONTROLLER_BUSY" in str(bound.launch("--no-open"))
            revisit.assert_called_once_with(bound.home, expected=bound.controller)
            for flag, action in INSTALLER["BACKGROUND"].items():
                manual = action in ("start", "revisit", "pair")
                package.reset_mock()
                assert bound.launch(flag, *(["--no-open"] if manual else [])) == 0
                assert package.call_args_list == [call(bound.app, "fixture.whl", CHECKSUM)]
                control.assert_called_with(
                    bound.home, action, browser=not manual, expected=bound.controller
                )
                assert json.loads(capsys.readouterr().out) == {"service": "STOPPED"}
        assert foreground.call_count == 2
