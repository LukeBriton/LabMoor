"""Local lifecycle of a disposable research workbench, including process handoff."""

from __future__ import annotations

import os
import re
import subprocess
import sys
import webbrowser
from collections.abc import Iterator
from contextlib import contextmanager
from http.client import HTTPConnection
from pathlib import Path
from unittest.mock import Mock, call, patch

import pytest

from labmoor.private import Problem, Record, decode, encode
from labmoor.research import access, compatibility, onboarding
from labmoor.snapshot import policy
from labmoor.workbench import channel, managed, revisit


@pytest.fixture
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    folder = tmp_path.resolve()
    for name in ("HOME", "USERPROFILE", "TEMP", "TMP", "TMPDIR"):
        monkeypatch.setenv(name, str(folder))
    root = folder / "研究 & test"
    onboarding.create(root)
    return root


def _launch(home: Path) -> Record:
    """The launching interpreter must finish while the new service remains usable."""
    entry = """
import sys, webbrowser
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,sys.argv[1])
from labmoor.private import encode
from labmoor.workbench import managed
with patch.object(webbrowser, "open", side_effect=AssertionError):
    sys.stdout.buffer.write(encode(managed.run(Path(sys.argv[2]), "start", browser=False)))
"""
    result = subprocess.run(
        [
            sys.executable,
            "-I",
            "-B",
            "-X",
            "utf8",
            "-c",
            entry,
            str(Path(managed.__file__).absolute().parents[2]),
            str(home),
        ],
        cwd=home.parent,
        env={key: os.environ[key] for key in managed._ENV if key in os.environ},
        stdin=subprocess.DEVNULL,
        capture_output=True,
        timeout=40,
    )
    assert result.returncode == 0 and not result.stderr
    return decode(result.stdout)


def _remember(page: Path, port: int) -> None:
    """Explicit opt-in using the original synthetic page and its loopback service."""

    def post(path: str, body: Record, bearer: str = "") -> Record:
        headers = {
            "Content-Type": "application/json",
            "Origin": f"http://127.0.0.1:{port}",
            "X-LabMoor": "workbench",
        }
        if bearer:
            headers["Authorization"] = "Bearer " + bearer
        conn = HTTPConnection("127.0.0.1", port, timeout=6)
        try:
            conn.request("POST", path, encode(body), headers)
            response = conn.getresponse()
            assert response.status == 200
            result: Record = decode(response.read())["result"]
            return result
        finally:
            conn.close()

    paired = re.search(r"#pair=([0-9a-f]{64})", page.read_text("utf-8"))
    assert paired is not None
    first = post("/v1/pair", dict(code=paired[1]))
    assert not page.exists()
    post("/v1/session", dict(op="remember"), first["bearer"])


def test_outlives_client_return_pair_and_stop(
    home: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    owner = channel.scope(home)
    ledger = home / "execution" / "ledger.sqlite3"
    before = ledger.read_bytes()
    idle = managed.run(home, "status")
    first = _launch(home)
    instance = first["instance"]
    try:
        active = channel.endpoint(owner)
        assert active and active.instance == instance
        page = home / first["launcher"]
        assert first == dict(
            active.state(False), launcher=first["launcher"], opened=False, already=False
        )
        assert managed.run(home, "status", expected=owner.controller) == active.state(False)
        with patch.object(webbrowser, "open", return_value=True) as opened:
            assert managed.run(home, "start") == dict(active.state(False), already=True)
            with pytest.raises(Problem, match="BROWSER_NOT_REMEMBERED"):
                managed.return_to_running(home)
            opened.assert_not_called()
            _remember(page, active.port)
            assert managed.run(home, "start") == dict(active.state(True), already=True)
            url = f"http://127.0.0.1:{active.port}/"
            assert managed.run(home, "revisit", browser=False, instance=instance) == dict(
                active.state(True), return_url=url, opened=False
            )
            opened.assert_not_called()
            managed.return_to_running(home, expected=owner.controller)
            opened.assert_called_once_with(url, new=2, autoraise=True)
            opened.reset_mock()
            opened.side_effect = OSError("private browser diagnostic")
            with pytest.raises(Problem, match="BROWSER_OPEN_FAILED"):
                managed.return_to_running(home)
            assert capsys.readouterr() == ("", f"Open in the remembered browser: {url}\n")
            opened.assert_called_once_with(url, new=2, autoraise=True)
            assert managed.run(home, "status") == active.state(True)
            opened.reset_mock()
            opened.side_effect = None
            fresh = managed.run(home, "pair", instance=instance)
            new_page = home / fresh["launcher"]
            assert new_page != page and new_page.is_file()
            assert fresh == dict(active.state(False), launcher=fresh["launcher"], opened=True)
            opened.assert_called_once_with(new_page.as_uri(), new=2, autoraise=True)
            with pytest.raises(Problem, match="BROWSER_NOT_REMEMBERED"):
                managed.run(home, "revisit")
            assert new_page.is_file() and opened.call_count == 1
    finally:
        stopped = managed.run(home, "stop", instance=instance, expected=owner.controller)
    assert stopped == dict(idle, instance=instance)
    assert not list(page.parent.iterdir()) and managed.run(home, "status") == idle
    assert ledger.read_bytes() == before
    assert compatibility.review(home)["runs"] == 0


def test_no_implicit_owners_and_foreground_conflict(home: Path) -> None:
    before = set(home.rglob("*"))
    owner = channel.scope(home)
    with patch.object(channel, "exchange") as exchange, patch.object(managed, "_spawn") as spawn:
        assert managed.run(home, "status") == dict(
            service="STOPPED", controller_tag=owner.controller[:16], build=owner.build
        )
        for action in ("pair", "stop", "revisit"):
            with pytest.raises(Problem, match="SERVICE_UNAVAILABLE") as err:
                managed.run(home, action)
            assert err.value.status == 4
        assert set(home.rglob("*")) == before
        with access.local_lock(home, "workbench"):
            for action in ("start", "status", "stop", "pair", "revisit"):
                with pytest.raises(Problem, match="CONTROLLER_BUSY") as err:
                    managed.run(home, action)
                assert err.value.status == 3
        exchange.assert_not_called()
        spawn.assert_not_called()


def test_foreground_routing_does_not_require_a_ledger(tmp_path: Path) -> None:
    root = tmp_path.resolve()
    with patch.object(revisit, "revisit") as foreground:
        managed.return_to_running(root, expected="a" * 64)
        foreground.assert_called_once_with(root, expected="a" * 64)
    assert not list(root.iterdir())


@contextmanager
def _marked(home: Path) -> Iterator[channel.Endpoint]:
    """Keep only the ordinary local lock and a fixture record. Never contact this port."""
    with access.local_lock(home, "workbench"):
        policy.folder(home, "research", "sessions")
        yield channel.publish(channel.scope(home), "a" * 32, 55123)


def test_start_recovers_only_a_released_matching_record(home: Path) -> None:
    with _marked(home) as prior:
        owner = prior.owner
    with (
        patch.object(channel, "exchange") as exchange,
        patch.object(revisit, "revisit") as foreground,
    ):
        assert managed.run(home, "status") == dict(
            service="STALE", controller_tag=owner.controller[:16], build=owner.build
        )
        with pytest.raises(Problem, match="SERVICE_UNAVAILABLE"):
            managed.return_to_running(home)
        assert channel.endpoint(owner) == prior
        foreground.assert_not_called()
        exchange.assert_not_called()

    # Losing the initial read receipt permits another read of the same pending page.
    original = channel.exchange
    seen: list[channel.Endpoint] = []

    def initial(marker: channel.Endpoint, action: str) -> Record:
        assert action == "initial" and marker.instance != prior.instance
        seen.append(marker)
        reply = original(marker, action)
        if len(seen) == 1:
            raise Problem("SERVICE_UNAVAILABLE", 4)
        return reply

    with patch.object(webbrowser, "open", return_value=False) as opened:
        try:
            with patch.object(channel, "exchange", initial):
                result = managed.run(home, "start")
            assert len(seen) == 2 and seen[0] == seen[1]
            assert not result["already"] and not result["opened"]
            opened.assert_called_once_with(
                (home / result["launcher"]).as_uri(), new=2, autoraise=True
            )
            assert managed.run(home, "status") == seen[0].state(False)
        finally:
            active = channel.endpoint(owner)
            if active and active.instance != prior.instance:
                managed.run(home, "stop", instance=active.instance)
    assert not channel.present(home)


@pytest.mark.parametrize(
    ("action", "options"),
    [
        ("restart", {}),
        ("initial", {}),
        ("status", {"browser": False}),
        ("stop", {"browser": False}),
        ("start", {"browser": 1}),
        ("start", {"instance": "a" * 32}),
        ("status", {"instance": "a" * 32}),
        ("pair", {"instance": "A" * 32}),
        ("revisit", {"instance": True}),
        ("stop", {"instance": "a" * 31}),
    ],
)
def test_bad_request_before_opening_a_root(tmp_path: Path, action: str, options: Record) -> None:
    with patch.object(channel, "scope") as scope, pytest.raises(Problem, match="INVALID_REQUEST"):
        managed.run(tmp_path, action, **options)
    scope.assert_not_called()


def test_child_uses_fixed_interpreter_minimum_env_and_no_terminal(home: Path) -> None:
    scope = channel.scope(home)
    with (
        patch.dict(os.environ, {"HTTP_PROXY": "unused", "PYTHONPATH": "unused", "PATH": "unused"}),
        patch.object(subprocess, "Popen", side_effect=OSError("private detail")) as spawn,
        pytest.raises(Problem, match="START_FAILED") as err,
    ):
        managed.run(home, "start", expected=scope.controller)
    assert err.value.status == 4 and "private detail" not in str(err.value)
    spawn.assert_called_once()
    args, kw = spawn.call_args
    (argv,) = args
    assert argv[:6] == [sys.executable, "-I", "-B", "-X", "utf8", "-c"]
    assert argv[6] == managed._ENTRY and str(home) not in argv[6]
    assert argv[7] == str(Path(managed.__file__).absolute().parents[2])
    assert argv[8:-1] == [str(home), scope.controller, scope.build]
    assert re.fullmatch("[0-9a-f]{32}", argv[-1])
    assert not kw.get("shell") and kw["close_fds"]
    assert kw["cwd"] == Path(sys.executable).absolute().parent
    assert kw["stdin"] == kw["stdout"] == kw["stderr"] == subprocess.DEVNULL
    assert kw["start_new_session"] == (os.name != "nt")
    if sys.platform == "win32":
        assert kw["creationflags"] == subprocess.CREATE_NO_WINDOW
    assert kw["env"].keys() <= {
        "SystemRoot",
        "WINDIR",
        "ProgramData",
        "TEMP",
        "TMP",
        "TMPDIR",
        "LANG",
        "LC_ALL",
        "HOME",
        "USERPROFILE",
    }
    assert kw["env"]["HOME"] == kw["env"]["USERPROFILE"] == str(home.parent)
    assert not channel.present(home)


def test_no_launch_during_writer_transaction(home: Path) -> None:
    with (
        access.writer(home),
        patch.object(managed, "_spawn") as create,
        pytest.raises(Problem, match="CONTROLLER_BUSY"),
    ):
        managed.run(home, "start")
    create.assert_not_called()


@pytest.mark.parametrize(
    ("exit_code", "code", "status"),
    [
        (3, "CONTROLLER_BUSY", 3),
        (5, "START_FAILED", 4),
        (0, "START_FAILED", 4),
        (None, "START_UNCONFIRMED", 4),
    ],
)
def test_early_exit_or_timeout_never_relaunches_or_signals(
    home: Path, exit_code: int | None, code: str, status: int
) -> None:
    with (
        patch.object(managed, "_spawn") as create,
        patch.object(managed, "START_TIMEOUT", 0 if exit_code is None else 20),
        pytest.raises(Problem, match=code) as failure,
    ):
        child = create.return_value
        child.poll.return_value = exit_code
        managed.run(home, "start")
    assert failure.value.status == status
    create.assert_called_once()
    assert child.method_calls == ([] if exit_code is None else [call.poll()])


def test_another_launch_is_never_treated_as_our_pairing(home: Path) -> None:
    child = Mock()
    child.poll.return_value = None

    def compete(scope: channel.Scope, launch: str) -> Mock:
        with _marked(home) as other:
            assert other.owner == scope and other.launch != launch
        return child

    with (
        patch.object(managed, "_spawn", compete),
        patch.object(channel, "exchange") as exchange,
        patch.object(webbrowser, "open") as opened,
        pytest.raises(Problem, match="CONTROLLER_BUSY"),
    ):
        managed.run(home, "start")
    exchange.assert_not_called()
    opened.assert_not_called()
    assert child.method_calls == [call.poll()]
    assert channel.present(home)


def test_pinned_instance_and_installation_cannot_follow_another_owner(home: Path) -> None:
    with _marked(home) as marker, patch.object(channel, "exchange") as exchange:
        wrong = "1" * 32 if marker.instance != "1" * 32 else "2" * 32
        for action in ("pair", "revisit", "stop"):
            with pytest.raises(Problem, match="REVIEW_REQUIRED"):
                managed.run(home, action, instance=wrong)
        for action in ("start", "status", "revisit", "pair", "stop"):
            with pytest.raises(Problem, match="CONTROLLER_CHANGED"):
                managed.run(home, action, expected="f" * 64)
        exchange.assert_not_called()


@pytest.mark.parametrize("code", ["SERVICE_UNAVAILABLE", "INVALID_RESPONSE", "WORKBENCH_BUSY"])
def test_unconfirmed_owner_never_replays_or_falls_back(home: Path, code: str) -> None:
    failure = Problem(code, 3 if code == "WORKBENCH_BUSY" else 4)
    with (
        _marked(home) as marker,
        patch.object(channel, "exchange", side_effect=failure) as exchange,
        patch.object(webbrowser, "open") as opened,
        patch.object(managed, "_spawn") as launch,
        patch.object(revisit, "revisit") as foreground,
    ):
        for action in ("start", "status", "pair", "revisit", "stop"):
            with pytest.raises(Problem, match=code):
                managed.run(home, action)
            exchange.assert_called_once_with(marker, "status" if action == "start" else action)
            exchange.reset_mock()
        with pytest.raises(Problem, match=code):
            managed.return_to_running(home)
        exchange.assert_called_once_with(marker, "revisit")
        foreground.assert_not_called()
        opened.assert_not_called()
        launch.assert_not_called()


def test_stopping_receipt_waits_for_lock_and_never_stops_successor(home: Path) -> None:
    with (
        _marked(home) as marker,
        patch.object(managed, "STOP_TIMEOUT", 0.03),
        patch.object(channel, "exchange", return_value=marker.state(False, stopping=True)) as stop,
        pytest.raises(Problem, match="STOP_UNCONFIRMED"),
    ):
        managed.run(home, "stop", instance=marker.instance)
    stop.assert_called_once_with(marker, "stop")

    def replaced(endpoint: channel.Endpoint, action: str) -> Record:
        with _marked(home) as newer:
            assert newer.instance != endpoint.instance
        return endpoint.state(False, stopping=True)

    with (
        patch.object(channel, "exchange", side_effect=replaced) as stop,
        pytest.raises(Problem, match="STOP_UNCONFIRMED"),
    ):
        managed._stop(marker.owner, marker)
    stop.assert_called_once_with(marker, "stop")
    assert channel.present(home)
