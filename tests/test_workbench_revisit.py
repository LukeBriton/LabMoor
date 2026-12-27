"""Foreground return never re-pairs, forwards an address or takes the authority lock."""

from __future__ import annotations

import os
import runpy
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from unittest.mock import Mock, patch

import pytest
from test_local_installer import INSTALLER, SHA
from test_workbench_http import code

from labmoor import __version__, cli, installation
from labmoor.private import Problem
from labmoor.research import compatibility, onboarding
from labmoor.workbench import revisit as rv
from labmoor.workbench import server


@pytest.fixture
def home(tmp_path):
    root = tmp_path.resolve() / "私有 & v1"
    onboarding.create(root)
    return root


@contextmanager
def running(home):
    with server.serving(home) as app, rv.listening(app.app.home, True) as inbox:
        assert inbox is not None
        app.inbox = inbox
        app.auto_open = True
        thread = threading.Thread(target=app.serve_forever, args=(0.02,), daemon=True)
        thread.start()
        try:
            yield app
        finally:
            app.shutdown()
            thread.join(3)
            assert not thread.is_alive()


def remember(app):
    header = "Bearer " + app.session.pair(code(app))
    binding = app.session.browser({"op": "remember"}, header)["binding"]
    return header, binding


def test_cli_uses_origin_and_keeps_edits_reader_and_other_tabs(home, capsys):
    args = ["--home", str(home), "workbench"]
    with (
        running(home) as app,
        patch.object(server.webbrowser, "open", return_value=True) as browser,
    ):
        first, state = app.session, app.app
        assert cli.main(args) == 3
        refused = capsys.readouterr()
        assert rv.MISSING in refused.out and "R + Enter" in refused.err
        assert first.launcher.exists()
        browser.assert_not_called()
        header, binding = remember(app)
        app.app.reviews["prior"] = object()
        for count in (1, 2):
            assert cli.main(args) == 0
            output = capsys.readouterr()
            assert output.out == "revisited true\n"
            assert not output.err
            assert browser.call_count == count
            browser.assert_called_with(app.origin + "/", new=2, autoraise=True)
            assert first is app.session and state is app.app
            assert "prior" in app.app.reviews
            first.verify(header)
        for opt in (["--no-open"], ["--port", str(app.server_port)]):
            assert cli.main(args + opt) == 3
            assert rv.BUSY in capsys.readouterr().out
            first.verify(header)
        assert browser.call_count == 2
        with patch.object(server.webbrowser, "open", side_effect=OSError("private detail")):
            assert cli.main(args) == 3
        failed = capsys.readouterr()
        assert rv.FAILED in failed.out and app.origin + "/" in failed.err
        assert "private detail" not in failed.err
        new = first.browser({"op": "forget", "binding": binding}, header)["bearer"]
        assert cli.main(args) == 3
        refused = capsys.readouterr()
        assert rv.MISSING in refused.out and "original page" in refused.err
        first.verify("Bearer " + new)
        assert not first.launcher.exists()
        assert browser.call_count == 2
    logs = capsys.readouterr()
    assert not any(secret in logs.out + logs.err for secret in (str(home), binding, new, header))
    assert not list((home / "research" / "sessions").iterdir())


def test_real_bound_entry_checks_installation_before_asking(home, tmp_path, capsys):
    app = tmp_path / "新 App"
    app.mkdir()
    tag = compatibility.identity(home)
    INSTALLER["bind"](app, home, tag, __version__, "fixture.whl", SHA)
    entry = app / "workbench.py"

    def launch(*args):
        with patch.object(sys, "argv", [str(entry), *args]), pytest.raises(SystemExit) as stopped:
            runpy.run_path(str(entry), run_name="__main__")
        return stopped.value.code

    with (
        running(home) as original,
        patch.object(installation, "package") as verify,
        patch.object(cli, "main") as start,
        patch.object(server.webbrowser, "open", return_value=True) as browser,
    ):
        assert launch() == 3
        assert rv.MISSING in capsys.readouterr().err
        header, _ = remember(original)
        for opt in ("--check", "--no-open", "--status", "--stop"):
            assert rv.BUSY in launch(opt)
        browser.assert_not_called()
        verify.reset_mock()
        assert launch() == 0
        assert capsys.readouterr().out == "revisited true\n"
        assert verify.call_count == 2
        browser.assert_called_once_with(original.origin + "/", new=2, autoraise=True)
        with patch.object(installation, "package", side_effect=[None, Problem("WHEEL_CHANGED", 5)]):
            assert launch() == 5
            assert "WHEEL_CHANGED" in capsys.readouterr().err
        other = tmp_path / "other"
        onboarding.create(other)
        ledger = home / "execution" / "ledger.sqlite3"
        ledger.rename(ledger.with_name("original.sqlite3"))
        (other / "execution" / "ledger.sqlite3").rename(ledger)
        assert launch() == 3
        assert "CONTROLLER_CHANGED" in capsys.readouterr().err
        original.session.verify(header)
        assert browser.call_count == 1
        start.assert_not_called()


def test_disabled_missing_older_and_mismatched_workbenches_cannot_notify(home):
    with server.serving(home) as app, patch.object(server.webbrowser, "open") as opened:
        remember(app)
        folder = app.session.launcher.parent
        assert not list(folder.iterdir())
        with rv.listening(home, False) as inbox:
            assert inbox is None
            with pytest.raises(Problem, match=rv.BUSY):
                server.run(home, 0, True)
        assert not list(folder.iterdir())
        with rv.listening(home, True) as owner:
            original = set(folder.iterdir())
            assert original == {owner.marker.path}
            with patch.object(rv.identity, "build", return_value="0" * 64):
                with pytest.raises(Problem, match=rv.BUSY):
                    server.run(home, 0, True)
            with pytest.raises(Problem, match="CONTROLLER_CHANGED"):
                rv.revisit(home, expected="x")
            assert set(folder.iterdir()) == original
        assert not list(folder.iterdir())
        opened.assert_not_called()


def test_simultaneous_second_launcher_excludes_a_third(home):
    with running(home) as app, ThreadPoolExecutor(max_workers=1) as pool:
        header, _ = remember(app)
        notified = threading.Event()
        release = threading.Event()

        def visit(*args, **kwargs):
            notified.set()
            return release.wait(3)

        with patch.object(server.webbrowser, "open", side_effect=visit) as opened:
            second = pool.submit(server.run, home, 0, True)
            try:
                assert notified.wait(3)
                with pytest.raises(Problem, match=rv.BUSY):
                    server.run(home, 0, True)
            finally:
                release.set()
            assert second.result(timeout=5) is True
            opened.assert_called_once_with(app.origin + "/", new=2, autoraise=True)
            app.session.verify(header)


def ask(inbox, issued=None, nonce="1" * 32):
    number = time.monotonic_ns() if issued is None else issued
    return rv.Note.create(inbox.slot, f"{inbox.instance} {nonce} {number}\n".encode())


def test_lost_response_has_no_replay_and_respects_original_instance(home):
    with server.serving(home), rv.listening(home, True) as owner:
        visit = Mock(return_value=rv.OPENED)
        note = ask(owner)
        with patch.object(rv.Note, "create", side_effect=OSError):
            owner.poll(visit)
        owner.poll(visit)
        note.remove()
        rv.Note.create(owner.slot, note.data)
        owner.poll(visit)
        visit.assert_called_once_with()
        assert owner.reply is None
        first_marker = owner.marker
        assert first_marker.current()
    with server.serving(home), rv.listening(home, True) as second:
        assert second.marker.data != first_marker.data
        first_marker.remove()
        assert second.marker.current()
        rv.Note.create(second.slot, note.data)
        second.poll(visit)
        visit.assert_called_once_with()


def test_different_control_identity_replacement_or_path_denies_delivery(home):
    with server.serving(home), rv.listening(home, True) as owner:
        visit = Mock(return_value=rv.OPENED)
        request = ask(owner)
        with patch.object(compatibility, "identity", return_value="a" * 64):
            owner.poll(visit)
        marker = owner.marker.path
        marker.rename(marker.with_suffix(".replaced"))
        substitute = rv.Note.create(marker, owner.marker.data)
        owner.poll(visit)
        request.remove()
        visit.assert_not_called()
    assert substitute.current()


@pytest.mark.parametrize(
    "invalid", ["future", "expired", "text", "nonce", "long", "linked", "foreign"]
)
def test_untrusted_requests_never_control_a_url_and_do_not_revoke_a_session(home, invalid):
    with server.serving(home) as app, rv.listening(home, True) as owner:
        header, _ = remember(app)
        now = time.monotonic_ns()
        if invalid == "future":
            ask(owner, now + rv.WINDOW_NS)
        elif invalid == "expired":
            ask(owner, now - rv.WINDOW_NS)
        elif invalid == "text":
            rv.Note.create(owner.slot, b"open file:///private\n")
        elif invalid == "nonce":
            ask(owner, nonce="../destination")
        elif invalid == "long":
            rv.Note.create(owner.slot, b"R")
            owner.slot.write_bytes(b"R" * (rv.LIMIT + 1))
        elif invalid == "linked":
            ask(owner)
            os.link(owner.slot, owner.slot.with_suffix(".second"))
        else:
            ask(owner)
            owner.slot.write_bytes(b"0" * 32 + owner.slot.read_bytes()[32:])
        visit = Mock(return_value=rv.OPENED)
        owner.poll(visit)
        owner.poll(visit)
        visit.assert_not_called()
        app.session.verify(header)
        assert app.session.remembered()
        assert not list(owner.slot.parent.glob("*.reply"))
        if invalid in ("future", "expired"):
            assert not owner.slot.exists()
        else:
            assert owner.slot.exists()


def test_interrupted_owner_restarts_only_recognized_marker(home):
    with server.serving(home):
        abandoned = rv.Inbox(home)
        assert abandoned.marker.current()
    with server.serving(home), rv.listening(home, True) as owner:
        assert owner.instance != abandoned.instance
        abandoned.close()
        assert owner.marker.current()
        owner.marker.path.write_bytes(b"some other application")
    with server.serving(home) as original, rv.listening(home, True) as inbox:
        assert inbox is None and original.session.launcher.exists()
        with pytest.raises(Problem, match=rv.BUSY):
            rv.revisit(home)
        assert owner.marker.path.read_bytes() == b"some other application"


def test_timeout_and_unrelated_reply_preserve_files_and_never_submit_again(home, monkeypatch):
    with server.serving(home), rv.listening(home, True) as owner:
        monkeypatch.setattr(rv, "WINDOW_NS", 70_000_000)
        with pytest.raises(Problem, match=rv.BUSY):
            rv.revisit(home)
        assert not owner.slot.exists()
        nonce = "5" * 32
        reply = rv.Note.create(rv._reply(owner.marker, nonce), b"unexpected")
        with (
            patch.object(rv, "token_hex", return_value=nonce),
            pytest.raises(Problem, match=rv.BUSY),
        ):
            rv.revisit(home)
        assert reply.current() and not owner.slot.exists()
