"""Keep OS-assigned loopback listeners usable under normal browser port blocking."""

from http.server import ThreadingHTTPServer
from unittest.mock import patch

import pytest

from labmoor.private import Problem
from labmoor.workbench import server


@pytest.mark.parametrize("port", sorted(server.BLOCKED_PORTS))
def test_explicit_port_refused_without_binding(tmp_path, port):
    with patch.object(server, "Server", side_effect=AssertionError):
        with pytest.raises(Problem, match="BROWSER_PORT_BLOCKED"), server.serving(tmp_path, port):
            pass
    assert not list(tmp_path.iterdir())


def test_os_assignment_skipped_before_listen_and_pairing(tmp_path):
    sockets = []
    original = ThreadingHTTPServer.server_bind

    def bind(app):
        original(app)
        sockets.append(app.socket)
        if len(sockets) < 3:
            app.server_port = 6000

    with patch.object(ThreadingHTTPServer, "server_bind", bind):
        with server.serving(tmp_path) as app:
            assert app.server_port == app.socket.getsockname()[1]
            assert app.server_port not in server.BLOCKED_PORTS
            assert app.host == f"127.0.0.1:{app.server_port}"
            assert len(sockets) >= 3 and all(s.fileno() == -1 for s in sockets[:-1])
            assert list(app.session.launcher.parent.iterdir()) == [app.session.launcher]
    assert all(s.fileno() == -1 for s in sockets)


def test_port_exhaustion_is_bounded_and_releases_workbench_lock(tmp_path):
    sockets = []
    original = ThreadingHTTPServer.server_bind

    def blocked(app):
        original(app)
        sockets.append(app.socket)
        app.server_port = 10080

    with (
        patch.object(ThreadingHTTPServer, "server_bind", blocked),
        patch.object(ThreadingHTTPServer, "server_activate", side_effect=AssertionError),
        patch.object(server, "Session", side_effect=AssertionError),
        pytest.raises(Problem, match="BROWSER_PORT_BLOCKED"),
        server.serving(tmp_path),
    ):
        pass
    assert len(sockets) == server.MAX_BINDS and all(s.fileno() == -1 for s in sockets)
    with server.serving(tmp_path) as app:
        assert app.session.launcher.is_file()


def test_bind_conflict_never_retried(tmp_path):
    with patch.object(server, "Server", side_effect=OSError) as create:
        with pytest.raises(OSError), server.serving(tmp_path):
            pass
    create.assert_called_once()
