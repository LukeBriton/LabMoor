"""Keep the local installer offline, side by side and separate from private experiments."""

import hashlib
import json
import os
import runpy
import subprocess
import sys
import venv
from pathlib import Path
from unittest.mock import patch

import pytest

from labmoor import __version__, cli, installation
from labmoor.research import compatibility, onboarding

SCRIPT = Path(__file__).resolve().parents[1] / "tools" / "install-local.py"
INSTALLER = runpy.run_path(str(SCRIPT))
REFUSED = INSTALLER["Refused"]
SAMPLE = b"test payload, never installed"
SHA = hashlib.sha256(SAMPLE).hexdigest()


@pytest.fixture
def selection(tmp_path):
    wheel = tmp_path / "labmoor-0.1.0.dev0-py3-none-any.whl"
    wheel.write_bytes(SAMPLE)
    app = tmp_path / "工具 & 空格 '1' !"
    home = tmp_path / "本地 记录"
    return wheel, app, home


def invoke(*args):
    return subprocess.run(
        [sys.executable, "-I", "-B", "-X", "utf8", str(SCRIPT), *map(str, args)],
        capture_output=True,
        timeout=15,
        stdin=subprocess.DEVNULL,
        encoding="utf-8",
    )


def test_bad_arguments_and_missing_home_do_not_echo_paths(selection):
    wheel, app, home = selection
    args = ["--wheel", wheel, "--sha256", SHA, "--app", app, "--home", home]
    for extra, code in [(["--echo-private", home], 2), ([], 3)]:
        actual = invoke(*args, *extra)
        assert actual.returncode == code
        assert not actual.stdout and actual.stderr
        assert home.name not in actual.stderr and app.name not in actual.stderr
        assert not app.exists() and not home.exists()
    home.mkdir()
    actual = invoke(*args)
    assert actual.returncode == 3 and not app.exists() and not list(home.iterdir())


def test_bad_digest_and_existing_venv_leave_controller_and_packages_unchanged(selection):
    wheel, app, home = selection
    onboarding.create(home)
    ledger = home / "execution" / "ledger.sqlite3"
    before = ledger.read_bytes()
    args = ["--wheel", wheel, "--app", app, "--home", home, "--sha256"]
    for value, reason in [("INVALID", "INVALID_DIGEST"), ("0" * 64, "DIGEST_MISMATCH")]:
        result = invoke(*args, value)
        assert result.returncode == 3 and reason in result.stderr and not app.exists()
    assert (
        "OVERLAPPING_ROOTS"
        in invoke("--wheel", wheel, "--app", home / "app", "--home", home, "--sha256", SHA).stderr
    )
    assert not (home / "app").exists()
    assert "DESTINATION_EXISTS" in invoke(*args, SHA, "--initialize").stderr
    app.mkdir()
    saved = app / "keep"
    saved.write_bytes(b"untouched")
    assert "DESTINATION_EXISTS" in invoke(*args, SHA).stderr
    assert ledger.read_bytes() == before
    assert saved.read_bytes() == b"untouched"
    assert wheel.read_bytes() == SAMPLE


def test_wheel_allowlist_link_and_size(selection):
    wheel, app, _ = selection
    verify = INSTALLER["package"]
    assert verify(wheel, SHA.upper()) == SAMPLE
    with pytest.raises(REFUSED, match="INVALID_WHEEL"):
        verify(wheel.with_name("other-9-py3-none-any.whl"), SHA)
    with pytest.raises(REFUSED, match="INVALID_LOCATION"):
        verify(app / ".." / wheel.name, SHA)
    with wheel.open("r+b") as stream:
        stream.truncate(16 * 1024**2 + 1)
    with pytest.raises(REFUSED, match="UNSAFE_WHEEL"):
        verify(wheel, SHA)
    wheel.write_bytes(SAMPLE)
    os.link(wheel, app)
    with pytest.raises(REFUSED, match="UNSAFE_WHEEL"):
        verify(wheel, SHA)


def test_expected_controller_is_exclusive_and_not_free_text(selection):
    wheel, app, home = selection
    args = ["--wheel", wheel, "--app", app, "--home", home, "--sha256", SHA]
    assert invoke(*args, "--initialize", "--expect-controller", "a" * 16).returncode == 2
    bad = invoke(*args, "--expect-controller", "private path/identifier")
    assert bad.returncode == 3 and "INVALID_CONTROLLER_TAG" in bad.stderr
    assert "private path" not in bad.stderr
    assert not app.exists() and not home.exists()


@pytest.mark.skipif(os.name == "nt", reason="POSIX symlink without elevated privileges")
def test_refuse_link_ancestors_and_destinations(selection):
    wheel, app, home = selection
    home.mkdir()
    app.symlink_to(home, target_is_directory=True)
    for new in [False, True]:
        with pytest.raises(REFUSED):
            INSTALLER["directory"](app, new=new)
    with pytest.raises(REFUSED, match="UNSAFE_DIRECTORY"):
        INSTALLER["package"](app / wheel.name, SHA)


@pytest.mark.parametrize("name", ["//example.invalid/controller", r"\\example.invalid\root", ".."])
def test_network_or_parent_location_never_probed(name):
    with patch.object(Path, "lstat", side_effect=AssertionError):
        with pytest.raises(REFUSED, match="INVALID_LOCATION"):
            INSTALLER["directory"](Path(name), new=False)


def test_private_install_commands_are_isolated_and_bounded(monkeypatch):
    monkeypatch.setenv("PIP_INDEX_URL", "not-transferred")
    monkeypatch.setenv("PYTHONPATH", "not-transferred")
    monkeypatch.setenv("HTTP_PROXY", "not-transferred")
    command = INSTALLER["command"]
    with patch.object(subprocess, "run") as run:
        run.return_value = subprocess.CompletedProcess([], 0, b"local\n")
        assert command(Path(sys.executable), ["--version"], "STEP") == "local"
        args = run.call_args.args[0]
        options = run.call_args.kwargs
        assert args[1:] == ["-I", "-B", "-X", "utf8", "--version"]
        assert not set(options["env"]) & {"PIP_INDEX_URL", "PYTHONPATH", "HTTP_PROXY"}
        assert options["env"]["PIP_CONFIG_FILE"] == os.devnull
        assert options["stdin"] == subprocess.DEVNULL and options["timeout"] == 120
        assert options["capture_output"] and not options.get("shell")
        run.side_effect = subprocess.TimeoutExpired("not-transferred", 120)
        with pytest.raises(REFUSED, match="^STEP$"):
            command(Path(sys.executable), [], "STEP")


def test_installed_entry_opens_only_bound_home(selection, capsys):
    _, app, home = selection
    app.mkdir()
    link = app / "controller.local.json"
    entry = app / "workbench.py"
    onboarding.create(home)
    tag = compatibility.identity(home)
    INSTALLER["bind"](app, home, tag, __version__, "test.whl", SHA)

    def launch(*args):
        with patch.object(sys, "argv", [str(entry), *args]):
            with pytest.raises(SystemExit) as raised:
                runpy.run_path(str(entry), run_name="__main__")
            return raised.value.code

    with patch.object(cli, "main", return_value=0) as start, patch.object(installation, "package"):
        assert launch("--check") == 0
        raw = capsys.readouterr().out
        assert json.loads(raw)["controller_tag"] == tag[:16]
        assert str(home) not in raw and str(app) not in raw and tag not in raw
        assert "Only" in launch("--home", "other")
        assert "Only" in launch("--port", "9999")
        start.assert_not_called()
        for args in [[], ["--no-open"]]:
            assert launch(*args) == 0
            start.assert_called_once_with(["--home", str(home), "workbench", *args])
            start.reset_mock()
        other = home.with_name("other")
        onboarding.create(other)
        original = link.read_bytes()
        body = json.loads(original)
        body["home"] = str(other)
        link.write_text(json.dumps(body, sort_keys=True), encoding="ascii")
        assert "BINDING_CHANGED" in launch()
        link.write_bytes(original)
        launcher = app / ("Open-LabMoor.cmd" if os.name == "nt" else "Open-LabMoor")
        before = launcher.read_bytes()
        launcher.write_bytes(before + b"\n")
        assert "LAUNCHER_CHANGED" in launch()
        launcher.write_bytes(before)
        ledger = home / "execution" / "ledger.sqlite3"
        ledger.rename(ledger.with_suffix(".old"))
        (other / "execution" / "ledger.sqlite3").rename(ledger)
        assert "CONTROLLER_CHANGED" in launch("--no-open")
        link.write_text(json.dumps({"home": "../another"}), encoding="ascii")
        assert "Invalid" in launch()
        start.assert_not_called()
        assert "%*" not in INSTALLER["WINDOWS"] and '"$@"' not in INSTALLER["POSIX"]


def test_platform_launcher_uses_its_own_interpreter_without_forwarded_input(selection):
    _, app, _ = selection
    venv.EnvBuilder(with_pip=False).create(str(app))
    (app / "workbench.py").write_text(
        "import sys\n"
        "from pathlib import Path\n"
        "assert sys.flags.isolated and sys.flags.dont_write_bytecode and sys.flags.utf8_mode\n"
        "assert len(sys.argv)==1 and Path(sys.prefix).samefile(Path(__file__).parent)\n"
        "print('selected')\n",
        encoding="ascii",
    )
    if os.name == "nt":
        launcher = app / "Open-LabMoor.cmd"
        launcher.write_text(INSTALLER["WINDOWS"], encoding="ascii")
        args = [os.environ["COMSPEC"], "/d", "/c", "Open-LabMoor.cmd"]
    else:
        launcher = app / "Open-LabMoor"
        launcher.write_text(INSTALLER["POSIX"], encoding="ascii")
        launcher.chmod(0o700)
        args = [str(launcher)]
    result = subprocess.run(
        args, cwd=app, timeout=15, stdin=subprocess.DEVNULL, capture_output=True
    )
    assert result.returncode == 0 and result.stdout.strip() == b"selected"


def test_cpu_install_requires_new_or_explicitly_verified_root(selection):
    wheel, app, home = selection
    result = invoke("--wheel", wheel, "--sha256", SHA, "--app", app, "--home", home, "--local-cpu")
    assert result.returncode == 3 and "CPU_ROOT_REQUIRED" in result.stderr
    assert not app.exists() and not home.exists()


def test_checked_cpu_entry_never_auto_migrates_and_refuses_other_build(selection, capsys):
    from labmoor.controller import identity, lifecycle, store

    _, app, home = selection
    app.mkdir()
    root = store.initialize(home)
    INSTALLER["bind"](app, home, root.id, __version__, "test.whl", SHA, local_cpu=True)
    entry = app / "workbench.py"

    def launch(*args):
        with patch.object(sys, "argv", [str(entry), *args]):
            with pytest.raises(SystemExit) as raised:
                runpy.run_path(str(entry), run_name="__main__")
            return raised.value.code

    before = root.db.read_bytes()
    with (
        patch.object(installation, "package"),
        patch.object(lifecycle, "start") as start,
        patch.object(lifecycle, "open_page", return_value={"opened": True}) as opened,
        patch.object(cli, "main", return_value=0) as command,
    ):
        assert launch("--check") == 0
        report = json.loads(capsys.readouterr().out)
        assert report["target"] == "local-cpu" and report["controller_tag"] == root.id[:16]
        assert report["build"] == identity.build()
        assert not report["migration"] and not report["network"]
        assert launch("--status") == 0
        command.assert_called_once_with(["controller", "--home", str(home), "status"])
        start.assert_not_called()
        start.return_value = {"build": "0" * 64}
        assert "Different service build" in launch()
        opened.assert_not_called()
        start.return_value = {"build": identity.build()}
        assert launch() == 0
        opened.assert_called_once_with(home, browser=True)
        assert launch("--stop") == 0
        command.assert_called_with(["controller", "--home", str(home), "stop"])
    assert root.db.read_bytes() == before
