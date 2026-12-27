"""CLI and generated app boundaries without a listener, background process or real install."""

from __future__ import annotations

import json
import os
import runpy
import sys
from collections.abc import Iterator
from pathlib import Path
from typing import NamedTuple
from unittest.mock import Mock, patch

import pytest

from labmoor import __version__, cli, installation, workbench
from labmoor.private import Problem
from labmoor.research import access, compatibility, onboarding
from labmoor.workbench import channel, managed, server

INSTALLER = runpy.run_path(str(Path(__file__).resolve().parents[1] / "tools" / "install-local.py"))
INSTANCE = "0123456789abcdef" * 2
CHECKSUM = "1" * 64
SUMMARY = dict(service="ONLINE", controller_tag="a" * 16, build="b" * 64, instance=INSTANCE)


class Bound(NamedTuple):
    app: Path
    home: Path
    controller: str

    def launch(self, *args: str) -> object:
        entry = self.app / "workbench.py"
        with (
            patch.object(sys, "argv", [str(entry), *args]),
            pytest.raises(SystemExit) as stopped,
        ):
            runpy.run_path(str(entry), run_name="__main__")
        return stopped.value.code


@pytest.fixture
def backend() -> Iterator[Mock]:
    with (
        patch.object(workbench, "managed", autospec=True) as backend,
        patch.object(server, "run", side_effect=AssertionError),
    ):
        backend.run.return_value = SUMMARY
        yield backend


@pytest.fixture
def bound(tmp_path: Path) -> Bound:
    app, home = tmp_path / "新应用 & 空格", tmp_path / "原研究根 & 私有"
    app.mkdir()
    onboarding.create(home)
    key = compatibility.identity(home)
    INSTALLER["bind"](app, home, key, __version__, "fixture.whl", CHECKSUM)
    return Bound(app, home, key)


@pytest.mark.parametrize(
    "action,manual,instance",
    [
        ("start", False, None),
        ("start", True, None),
        ("status", False, None),
        ("revisit", False, None),
        ("revisit", True, INSTANCE),
        ("pair", False, INSTANCE),
        ("pair", True, None),
        ("stop", False, INSTANCE),
        ("stop", False, None),
    ],
)
def test_cli_action_only_routes_the_selected_root_and_instance(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    backend: Mock,
    action: str,
    manual: bool,
    instance: str | None,
) -> None:
    home = tmp_path / "原 研究 & 根"
    args = ["--home", str(home), "workbench", action, "--json"]
    if manual:
        args.append("--no-open")
    if instance is not None:
        args.extend(["--instance", instance])
    assert cli.main(args) == 0
    backend.run.assert_called_once_with(home, action, browser=not manual, instance=instance)
    output = capsys.readouterr()
    assert not output.err and json.loads(output.out) == dict(ok=True, schema_version=1, **SUMMARY)
    assert not home.exists()


@pytest.mark.parametrize(
    "options",
    [
        ["unknown"],
        ["--background"],
        ["--instance", INSTANCE],
        ["--port", "0", "start"],
        ["--port", "5555", "stop"],
        ["--no-open", "status"],
        ["start", "--port", "0"],
        ["start", "--no-open", "--no-open"],
        ["start", "--instance", INSTANCE],
        ["status", "--no-open"],
        ["status", "--instance", INSTANCE],
        ["stop", "--no-open"],
        ["stop", "--instance", INSTANCE.upper()],
        ["stop", "--instance", INSTANCE[:-1]],
        ["pair", "--instance", INSTANCE, "--instance", INSTANCE],
        ["pair", "--instance", "PRIVATE"],
        ["pair", "--instance", "g" * 32],
        ["pair", "--no-op"],
        ["revisit", "--pid", "123"],
        ["revisit", "--home", "PRIVATE"],
        ["revisit", "--url", "PRIVATE"],
        ["start", "--cwd", "PRIVATE"],
    ],
)
def test_invalid_commands_never_launch_foreground_or_background(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], backend: Mock, options: list[str]
) -> None:
    args = ["--home", str(tmp_path), "workbench", *options, "--json"]
    assert cli.main(args) == 2
    output = capsys.readouterr()
    assert "PRIVATE" not in output.out and str(tmp_path) not in output.out and not output.err
    assert json.loads(output.out)["error"]["code"] == "INVALID_ARGUMENTS"
    assert not backend.mock_calls


def test_foreground_preserves_explicit_port_and_default_return(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], backend: Mock
) -> None:
    args = ["--home", str(tmp_path), "workbench"]
    with patch.object(server, "run", return_value=True) as run:
        assert cli.main(args) == 0
        run.assert_called_once_with(tmp_path, 0, True)
        assert capsys.readouterr().out == "revisited true\n"
        run.return_value = False
        assert cli.main([*args, "--port", "5555", "--no-open"]) == 0
        run.assert_called_with(tmp_path, 5555, False)
        assert capsys.readouterr().out == "closed true\n"
        assert not backend.mock_calls


def test_explicit_revisit_refusal_never_rotates_or_restarts(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], backend: Mock
) -> None:
    backend.run.side_effect = Problem("BROWSER_NOT_REMEMBERED", 3)
    args = ["--home", str(tmp_path), "workbench", "revisit", "--no-open", "--json"]
    assert cli.main(args) == 3
    backend.run.assert_called_once_with(tmp_path, "revisit", browser=False, instance=None)
    backend.return_to_running.assert_not_called()
    output = json.loads(capsys.readouterr().out)
    assert not output["ok"] and output["error"]["code"] == "BROWSER_NOT_REMEMBERED"


@pytest.mark.parametrize(
    "flag,action,manual",
    [
        ("--background", "start", False),
        ("--background", "start", True),
        ("--status", "status", False),
        ("--pair", "pair", False),
        ("--pair", "pair", True),
        ("--revisit", "revisit", False),
        ("--revisit", "revisit", True),
        ("--stop", "stop", False),
    ],
)
def test_bound_actions_verify_the_live_identity_without_an_offline_audit(
    bound: Bound,
    capsys: pytest.CaptureFixture[str],
    backend: Mock,
    flag: str,
    action: str,
    manual: bool,
) -> None:
    with (
        patch.object(installation, "package") as verify,
        patch.object(installation, "audit", side_effect=AssertionError),
        patch.object(cli, "main", side_effect=AssertionError),
        access.local_lock(bound.home, "workbench"),
    ):
        assert bound.launch(flag, *(["--no-open"] if manual else [])) == 0
    verify.assert_called_once_with(bound.app, "fixture.whl", CHECKSUM)
    backend.run.assert_called_once_with(
        bound.home, action, browser=not manual, expected=bound.controller
    )
    output = capsys.readouterr()
    assert not output.err and json.loads(output.out) == SUMMARY
    assert all(t not in output.out for t in (str(bound.home), str(bound.app), bound.controller))


def test_bound_flags_are_closed_before_any_action(bound: Bound, backend: Mock) -> None:
    with patch.object(installation, "binding", side_effect=AssertionError):
        for options in (
            ("--stop", "--no-open"),
            ("--status", "--no-open"),
            ("--stop", "--instance", INSTANCE),
            ("--revisit", "--json"),
            ("--pair", "--no-open", "--no-open"),
            ("--pair", "--home", "PRIVATE"),
            ("--background", "--check"),
            ("--background", "--port", "443"),
            ("--background", "--stop"),
            ("--no-open", "--revisit"),
            ("--start",),
        ):
            message = bound.launch(*options)
            assert isinstance(message, str) and "Only" in message and "PRIVATE" not in message
    assert not backend.mock_calls


def test_foreground_busy_check_does_not_fall_back_to_new_pairing(
    bound: Bound, capsys: pytest.CaptureFixture[str], backend: Mock
) -> None:
    with (
        access.local_lock(bound.home, "workbench"),
        patch.object(installation, "package") as package,
        patch.object(cli, "main", side_effect=AssertionError),
    ):
        for option in ("--check", "--no-open"):
            assert "CONTROLLER_BUSY" in str(bound.launch(option))
        assert not backend.mock_calls
        package.reset_mock()
        assert bound.launch() == 0 and package.call_count == 2
        backend.return_to_running.assert_called_once_with(bound.home, expected=bound.controller)
        assert capsys.readouterr().out == "revisited true\n"
        backend.run.side_effect = Problem("CONTROLLER_BUSY", 3)
        assert "CONTROLLER_BUSY" in str(bound.launch("--status"))
        backend.return_to_running.assert_called_once()
        backend.run.assert_called_once()


@pytest.mark.parametrize("file", ["launcher", "controller.local.json", "workbench.py"])
def test_bound_status_needs_original_launcher_and_binding(
    bound: Bound, backend: Mock, file: str
) -> None:
    if file == "launcher":
        file = "Open-LabMoor.cmd" if os.name == "nt" else "Open-LabMoor"
    with (bound.app / file).open("ab") as stream:
        stream.write(b"\n")
    with patch.object(installation, "package") as package:
        assert "CHANGED" in str(bound.launch("--status"))
        package.assert_not_called()
    assert not backend.mock_calls


def test_bound_package_and_ledger_change_refuse_even_stop(bound: Bound, backend: Mock) -> None:
    with patch.object(installation, "package", side_effect=Problem("WHEEL_CHANGED", 5)):
        assert "WHEEL_CHANGED" in str(bound.launch("--stop"))
    ledger = bound.home / "execution" / "ledger.sqlite3"
    ledger.rename(ledger.with_suffix(".saved"))
    ledger.write_bytes(ledger.with_suffix(".saved").read_bytes())
    with patch.object(installation, "package"):
        assert "CONTROLLER_CHANGED" in str(bound.launch("--stop"))
    assert not backend.mock_calls


def test_bound_failure_contains_no_untrusted_process_details(
    bound: Bound, capsys: pytest.CaptureFixture[str], backend: Mock
) -> None:
    with patch.object(installation, "package"):
        backend.run.side_effect = Problem("REVIEW_REQUIRED", 3)
        assert "REVIEW_REQUIRED" in str(bound.launch("--pair"))
        backend.run.side_effect = OSError("PRIVATE")
        second = bound.launch("--pair")
    output = capsys.readouterr()
    assert isinstance(second, str) and "PRIVATE" not in second and not output.out and not output.err
    assert backend.run.call_count == 2
    backend.return_to_running.assert_not_called()


def test_real_offline_status_and_refusals_do_not_start_a_service(
    bound: Bound, capsys: pytest.CaptureFixture[str]
) -> None:
    def snapshot() -> dict[Path, bytes | None]:
        return {
            path.relative_to(bound.home): path.read_bytes() if path.is_file() else None
            for path in bound.home.rglob("*")
        }

    before = snapshot()
    base = ["--home", str(bound.home), "workbench"]
    with (
        patch.object(installation, "package"),
        patch.object(channel, "exchange", side_effect=AssertionError),
        patch.object(managed, "_spawn", side_effect=AssertionError),
        patch.object(server, "run", side_effect=AssertionError),
    ):
        assert bound.launch("--status") == 0
        status = json.loads(capsys.readouterr().out)
        assert status.keys() == {"service", "controller_tag", "build"}
        assert status["controller_tag"] == bound.controller[:16] and status["service"] == "STOPPED"
        assert cli.main([*base, "status", "--json"]) == 0
        assert json.loads(capsys.readouterr().out) == dict(ok=True, schema_version=1, **status)
        for verb in ("revisit", "pair", "stop"):
            assert cli.main([*base, verb, "--json"]) == 4
            assert json.loads(capsys.readouterr().out)["error"]["code"] == "SERVICE_UNAVAILABLE"
            assert "SERVICE_UNAVAILABLE" in str(bound.launch("--" + verb))
        assert snapshot() == before
        with access.local_lock(bound.home, "workbench"):
            for flag in ("--background", "--status", "--revisit", "--pair", "--stop"):
                assert "CONTROLLER_BUSY" in str(bound.launch(flag))


@pytest.mark.parametrize("maintenance", [False, True])
def test_cpu_launchers_never_dispatch_research_actions(
    tmp_path: Path, backend: Mock, maintenance: bool
) -> None:
    root = Bound(tmp_path / "App", tmp_path / "cpu", "e" * 32)
    root.app.mkdir()
    INSTALLER["bind"](
        root.app,
        root.home,
        root.controller,
        __version__,
        "fixture.whl",
        CHECKSUM,
        local_cpu=True,
        managed=maintenance,
    )
    with patch.object(installation, "audit", side_effect=AssertionError):
        for arg in ("--revisit", "--pair", "--background"):
            assert "Only" in str(root.launch(arg))
            assert "Only" in str(root.launch(arg, "--no-open"))
    assert not backend.mock_calls and not root.home.exists()
