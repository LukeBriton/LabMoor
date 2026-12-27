"""Loopback re-pairing is a local foreground action. Only the research transport is synthetic."""

import io
import sys
import threading
import time
from http.client import HTTPConnection
from unittest.mock import patch

import pytest
from test_research_control import peer as peer
from test_research_reading import begin, start
from test_workbench_http import action, auth, call, code, live

from labmoor.private import Problem, encode
from labmoor.research import records
from labmoor.workbench import console, server


def rotate(app):
    # A TCP peer may see the response just before its server thread releases the last slot.
    deadline = time.monotonic() + 2
    while True:
        try:
            app.reopen()
            return
        except Problem as exc:
            if exc.code != "WORKBENCH_BUSY" or time.monotonic() >= deadline:
                raise
            time.sleep(0.01)


def test_literal_reopen_parser_and_redirected_input():
    with patch.object(sys, "stdin", None), patch.object(sys, "__stdin__", None):
        assert not console.Reopen().enabled
    stream = io.StringIO("R\n")
    with patch.object(sys, "stdin", stream):
        control = console.Reopen()
        assert not control.enabled and not control.requested() and stream.tell() == 0
    for invalid in ("", " R", "rr", "yes", "r ", "r\x00", "\x00R", "r" * 5000):
        assert not any(control.line(char) for char in invalid + "\r\n")
    for key, intent in (("R", console.ConsoleRequest.REPAIR), ("O", console.ConsoleRequest.OPEN)):
        for char in (key, key.lower()):
            assert not control.line(char)
            assert control.line("\r") is intent
            assert not control.line("\n")
    assert not any(control.line(char) for char in "or\nRO\n O\nO \n")


def test_return_on_foreground_terminal_has_no_implicit_pairing_or_mutation(peer, capsys):
    with server.serving(peer.home) as app:
        current = app.session
        original = app.app
        app.auto_open = True
        with patch.object(server.webbrowser, "open", return_value=True) as launch:
            server.open_return(app)
            assert app.session is current and current.launcher.is_file()
            assert "No remembered browser" in capsys.readouterr().err
            launch.assert_not_called()
            bearer = "Bearer " + current.pair(code(app))
            current.browser(dict(op="remember"), bearer)
            with patch.object(
                console.Reopen, "requested", return_value=console.ConsoleRequest.OPEN
            ):
                app.terminal = console.Reopen()
                app.service_actions()
            launch.assert_called_once_with(app.origin + "/", new=2, autoraise=True)
            app.auto_open = False
            server.open_return(app)
            assert launch.call_count == 1
            output = capsys.readouterr().err
            assert app.origin + "/" in output and "pair=" not in output and bearer not in output
        assert app.session is current and app.app is original and not current.launcher.exists()
        current.verify(bearer)


def test_revoke_pending_pair_file_and_only_print_relative_name(peer, capsys):
    with server.serving(peer.home) as app:
        first = app.session.launcher
        original = code(app)
        app.reopen()
        assert not first.exists() and app.session.launcher != first
        assert code(app) != original and app.terminal is None
        with patch.object(server.webbrowser, "open") as opened:
            server.open_page(app)
            opened.assert_not_called()
        captured = capsys.readouterr()
        assert app.session.launcher.relative_to(peer.home).as_posix() in captured.err
        assert not captured.out and str(peer.home) not in captured.err
        assert original not in captured.err and code(app) not in captured.err
        with pytest.raises(Problem, match="PAIRING_DENIED"):
            app.session.pair(original)
        last = app.session.launcher
    assert not last.exists()


def test_rotation_revokes_old_browser_proposals_and_series(peer):
    run = begin(peer)
    before = list(peer.commands)
    with live(peer.home) as app:
        original = code(app)
        bearer = auth(app)
        active = start(app.app, run)
        grant = app.app.reader.current.grant
        old = app.app
        key = action(app, bearer, "index")["nodes"][0]["key"]
        proposal = action(app, bearer, "review", operation="observe", params=dict(host=key))
        assert old.reviews
        assert call(app, body=dict(action="reopen", args={}), bearer=bearer)[0] == 400
        assert app.app is old
        rotate(app)
        assert app.app is not old and old.reader.closed and not old.reviews
        assert call(app, "/v1/pair", dict(code=original))[0] == 401
        assert call(app, body=dict(action="index", args={}), bearer=bearer)[0] == 401
        current = auth(app)
        assert current != bearer
        assert action(app, current, "index")["nodes"][0]["key"] == key
        for control, args, expected in (
            ("approve", {k: proposal[k] for k in ("id", "digest")}, "APPROVAL_CLOSED"),
            ("pull", dict(ticket=active["ticket"]), "SERIES_CLOSED"),
        ):
            assert call(app, body=dict(action=control, args=args), bearer=current) == (
                400,
                dict(error=expected),
            )
        with records.transaction(peer.home) as db:
            assert db.execute(
                "SELECT revoked FROM research_grants WHERE id=?", (grant,)
            ).fetchone()[0]
    assert peer.commands == before


def test_partial_authenticated_post_prevents_rotation(peer):
    with live(peer.home) as app:
        token = auth(app)
        pending = HTTPConnection("127.0.0.1", app.server_port, timeout=6)
        verified = threading.Event()
        verify = app.session.verify

        def signal(header):
            verify(header)
            verified.set()

        try:
            body = encode(dict(action="index", args={}))
            with patch.object(app.session, "verify", side_effect=signal):
                pending.putrequest("POST", "/v1/action")
                pending.putheader("Origin", app.origin)
                pending.putheader("X-LabMoor", "workbench")
                pending.putheader("Authorization", "Bearer " + token)
                pending.putheader("Content-Type", "application/json")
                pending.putheader("Content-Length", str(len(body)))
                pending.endheaders(body[:-1])
                assert verified.wait(3)
                for _ in range(3):
                    with pytest.raises(Problem, match="WORKBENCH_BUSY"):
                        app.reopen()
                pending.send(body[-1:])
                response = pending.getresponse()
                assert response.status == 200 and response.read()
        finally:
            pending.close()
        assert action(app, token, "index")["nodes"]
        rotate(app)
        assert call(app, body=dict(action="index", args={}), bearer=token)[0] == 401


def test_private_authorizer_cannot_rotate_into_interactive_mode(peer):
    with server.serving(peer.home, authorize=lambda _: None) as app:
        before = app.session
        with pytest.raises(Problem, match="INTERACTIVE_ONLY"):
            app.reopen()
        assert app.session is before and app.app.authorize is not None


def test_failed_replacement_preserves_session_and_releases_all_slots(peer):
    with server.serving(peer.home) as app:
        old = app.session
        before = code(app)
        with patch.object(server, "Session", side_effect=OSError), pytest.raises(OSError):
            app.reopen()
        assert app.session is old and code(app) == before
        app.reopen()
        assert code(app) != before
