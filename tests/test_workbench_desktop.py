"""Detached desktop control uses the original local root, independent of browser sessions."""

from __future__ import annotations

import http.client
import os
import socket
import sys
import threading
import time
from contextlib import contextmanager
from dataclasses import replace
from unittest.mock import patch

import pytest
from test_workbench_http import auth, call, code, live

from labmoor.controller import client, identity
from labmoor.private import Problem, decode, encode
from labmoor.research import access, compatibility, onboarding
from labmoor.snapshot import policy
from labmoor.workbench import background, channel
from labmoor.workbench import server as web


@pytest.fixture
def root(tmp_path):
    home = tmp_path.resolve() / "研究 & 试运行"
    onboarding.create(home)
    return home


@contextmanager
def desktop(home):
    owner = channel.scope(home)
    with background.listening(owner, identity.new_id()) as server:
        thread = threading.Thread(target=server.serve_forever, args=(0.03,))
        thread.start()
        try:
            yield server
        finally:
            server.shutdown()
            thread.join(3)
            assert not thread.is_alive()


def idle(server):
    # A client can finish reading just before the handler releases its slot.
    deadline = time.monotonic() + 3
    while time.monotonic() < deadline:
        with server.gate:
            try:
                with server.exclusive(in_request=False):
                    return
            except Problem as exc:
                assert exc.code == "WORKBENCH_BUSY"
        time.sleep(0.01)
    pytest.fail("request did not finish")


def active(server):
    deadline = time.monotonic() + 3
    while time.monotonic() < deadline:
        with server.gate:
            try:
                with server.exclusive(in_request=False):
                    pass
            except Problem as exc:
                assert exc.code == "WORKBENCH_BUSY"
                return
        time.sleep(0.01)
    pytest.fail("request did not enter")


def rpc(server, packet, *, extra=(), path=channel.PATH):
    conn = http.client.HTTPConnection("127.0.0.1", server.server_port, timeout=4)
    raw = packet if isinstance(packet, bytes) else encode(packet)
    try:
        conn.putrequest("POST", path)
        conn.putheader("X-LabMoor", "desktop")
        conn.putheader("Content-Type", "application/json")
        conn.putheader("Content-Length", str(len(raw)))
        for name, value in extra:
            conn.putheader(name, value)
        conn.endheaders(raw)
        response = conn.getresponse()
        result = response.read()
        assert response.getheader("Cache-Control") == "no-store"
        assert not response.getheader("Set-Cookie")
        assert not response.getheader("Access-Control-Allow-Origin")
        return response.status, decode(result)
    finally:
        conn.close()


def signed(address, **updates):
    packet = channel.request(address, "status")
    packet["body"].update(updates)
    packet["proof"] = client.sign(address.key, channel.REQUEST, packet["body"])
    return packet


def test_browser_and_desktop_do_not_share_authority(root, capsys):
    path = root / "execution" / "ledger.sqlite3"
    original = path.read_bytes()
    with desktop(root) as app:
        addr = app.address
        private = root / "research" / "sessions" / channel.FILE
        assert channel.endpoint(channel.scope(root)) == addr
        assert addr.key.hex() not in repr(addr)
        if sys.platform != "win32":
            assert not private.stat().st_mode & 0o077
        with pytest.raises(Problem, match="CONTROLLER_BUSY"), web.serving(root):
            pass
        with access.local_lock(root, "writer"):
            assert channel.exchange(addr, "status") == addr.state(False)
        state = channel.exchange(addr, "initial")
        assert state == dict(
            addr.state(False), launcher=app.session.launcher.relative_to(root).as_posix()
        )
        assert str(root) not in str(state) and code(app) not in str(state)
        with pytest.raises(Problem, match="BROWSER_NOT_REMEMBERED"):
            channel.exchange(addr, "revisit")
        bearer = auth(app)
        assert call(app, channel.PATH, channel.request(addr, "stop"), bearer)[0] == 403
        assert call(app, channel.PATH, method="GET")[0] == 404
        assert not app.stopping.is_set()
        with pytest.raises(Problem, match="PAIRING_EXPIRED"):
            channel.exchange(addr, "initial")
        saved, service = app.session, app.app
        assert call(app, "/v1/session", dict(op="remember"), bearer)[0] == 200
        assert channel.exchange(addr, "revisit") == addr.state(True)
        assert saved is app.session and service is app.app
        saved.verify("Bearer " + bearer)
        idle(app)
        new = channel.exchange(addr, "pair")
        assert app.app is not service and app.session is not saved and not saved.remembered()
        assert new["launcher"] != state["launcher"] and new["remembered"] is False
        assert call(app, "/v1/session", dict(op="info"), bearer)[0] == 401
        with pytest.raises(Problem, match="PAIRING_EXPIRED"):
            channel.exchange(addr, "initial")
        idle(app)
        assert channel.exchange(addr, "stop") == addr.state(False, stopping=True)
        assert app.stopping.is_set()
        with pytest.raises((ConnectionError, http.client.RemoteDisconnected)):
            call(app, "/v1/pair", dict(code=code(app)))
    assert path.read_bytes() == original
    assert not private.exists() and not list(private.parent.glob("open-*.html"))
    assert capsys.readouterr() == ("", "")


def test_partial_browser_request_holds_replacement_and_stop(root):
    with desktop(root) as app:
        bearer = auth(app)
        old = app.session
        old.browser({"op": "remember"}, "Bearer " + bearer)
        idle(app)
        with socket.create_connection(app.server_address, timeout=3) as stream:
            stream.sendall(b"POST /v1/session HTTP/1.1\r\n")
            active(app)
            for action in ("stop", "pair"):
                with pytest.raises(Problem, match="WORKBENCH_BUSY"):
                    channel.exchange(app.address, action)
                old.verify("Bearer " + bearer)
                assert not app.stopping.is_set() and app.session is old
                assert channel.exchange(app.address, "revisit")["remembered"]
        idle(app)
        assert not channel.exchange(app.address, "pair")["remembered"]
        assert app.session is not old


@pytest.mark.parametrize(
    "header",
    [
        ("Origin", "null"),
        ("Referer", ""),
        ("Sec-Fetch-Mode", "cors"),
        ("SEC-FETCH-site", "same-origin"),
        ("Authorization", "Bearer example"),
        ("Proxy-Authorization", ""),
        ("Cookie", ""),
        ("Host", "localhost"),
        ("Content-Length", "2"),
        ("X-LabMoor", "desktop"),
        ("Content-Type", "application/json"),
        ("Content-Encoding", "identity"),
        ("Transfer-Encoding", "chunked"),
        ("Expect", "100-continue"),
    ],
)
def test_desktop_refuses_browser_and_ambiguous_headers(root, header):
    with desktop(root) as app:
        packet = channel.request(app.address, "stop")
        assert rpc(app, packet, extra=[header]) == (403, {"error": "REQUEST_DENIED"})
        assert not app.stopping.is_set() and not app.nonces


def test_only_current_instance_one_nonce_and_exact_fields(root, monkeypatch):
    with desktop(root) as app:
        addr = app.address
        now = time.monotonic_ns()
        good = channel.request(addr, "status")
        cases = [
            b"{}",
            b'{"body":{},"body":{}}',
            b"[" * 1100 + b"]" * 1100,
            b"x" * (channel.LIMIT + 1),
            signed(addr, issued=True),
            signed(addr, issued=now + channel.WINDOW_NS * 2),
            signed(addr, issued=now - channel.WINDOW_NS),
            signed(addr, nonce="123"),
            signed(addr, instance=identity.new_id()),
            signed(addr, scope="f" * 64),
            signed(addr, action="unexpected"),
            signed(addr, action=["status"]),
            signed(addr, extra="unknown"),
            dict(good, proof="0" * 64),
            dict(good, proof=client.sign(addr.key, channel.REPLY, good["body"])),
        ]
        for packet in cases:
            assert rpc(app, packet) == (403, {"error": "REQUEST_DENIED"})
        assert rpc(app, good, path=channel.PATH + "?status")[0] == 403
        assert not app.nonces
        monkeypatch.setattr(background, "CAPACITY", 2)
        assert rpc(app, good)[0] == 200
        assert rpc(app, good)[0] == 403
        assert rpc(app, signed(addr))[0] == 200
        assert rpc(app, good)[0] == 403
        assert rpc(app, signed(addr))[0] == 403
        assert len(app.nonces) == 2
        assert not app.stopping.is_set()
    with desktop(root) as new:
        assert new.address.instance != addr.instance and new.address.key != addr.key
        assert rpc(new, good)[0] == 403
        with pytest.raises(Problem, match="MANAGEMENT_CHANGED"):
            channel.exchange(addr, "status")
    with live(root) as foreground:
        assert call(foreground, channel.PATH, good)[0] == 403


def test_reply_is_for_one_request_and_cannot_choose_location(root):
    with desktop(root) as app:
        addr = app.address
        packet = channel.request(addr, "initial")
        status, reply = rpc(app, packet)
        assert status == 200
        assert "page" not in channel._reply(addr, packet, encode(reply))
        with pytest.raises(Problem, match="INVALID_RESPONSE"):
            channel._reply(addr, channel.request(addr, "initial"), encode(reply))
        for data in (
            dict(reply, proof="0" * 64),
            dict(reply, body=1),
            dict(reply, path="/"),
            {},
        ):
            with pytest.raises(Problem, match="INVALID_RESPONSE"):
                channel._reply(addr, packet, encode(data))
        for values in (
            dict(launcher="../other.html"),
            dict(launcher="http://invalid"),
            dict(remembered=0),
            dict(instance=identity.new_id()),
            dict(page="a" * 64),
            dict(service="STOPPED"),
            dict(extra=1234),
        ):
            body = dict(reply["body"], result=dict(reply["body"]["result"], **values))
            data = dict(body=body, proof=client.sign(addr.key, channel.REPLY, body))
            with pytest.raises(Problem, match="INVALID_RESPONSE"):
                channel._reply(addr, packet, encode(data))
        page = app.session.launcher
        page.write_bytes(b"unrecognised")
        with pytest.raises(Problem, match="MANAGEMENT_CHANGED"):
            channel.exchange(addr, "initial")
        with pytest.raises(Problem, match="INVALID_RESPONSE"):
            channel._reply(addr, packet, encode(reply))
    assert page.read_bytes() == b"unrecognised"


def test_missing_root_is_never_created(tmp_path):
    home = tmp_path.resolve() / "missing"
    with pytest.raises(Problem, match="CONTROLLER_MISSING") as refused:
        channel.scope(home)
    assert refused.value.status == 3 and not home.exists()
    home.mkdir()
    with pytest.raises(Problem, match="CONTROLLER_MISSING"):
        channel.scope(home)
    assert not list(home.iterdir())


def test_incompatible_or_incomplete_root_never_binds(root):
    owner = channel.scope(root)
    with pytest.raises(Problem, match="CONTROLLER_CHANGED"):
        channel.scope(root, "0" * 64)
    with pytest.raises(Problem, match="MANAGEMENT_CHANGED"):
        background.serve(root, owner.controller, "0" * 64, identity.new_id())
    with patch.object(background, "_bind") as bind:
        with access.local_lock(root, "writer"), pytest.raises(Problem, match="CONTROLLER_BUSY"):
            with background.listening(owner, identity.new_id()):
                pytest.fail()
        (root / "execution" / "ledger.sqlite3-wal").write_bytes(b"test")
        with pytest.raises(Problem, match="LEDGER_SIDECAR"):
            with background.listening(owner, identity.new_id()):
                pytest.fail()
        bind.assert_not_called()
    assert not channel.present(root)


@pytest.mark.parametrize(
    "invalid",
    [
        "unknown",
        "large",
        "scope",
        "started",
        "port",
        "blocked_port",
        "instance",
        "launch",
        "key",
        "link",
        "duplicate",
        "api",
        "extra",
    ],
)
def test_unrecognised_marker_not_reclaimed_or_contacted(root, invalid):
    owner = channel.scope(root)
    folder = policy.folder(root, "research", "sessions")
    path = folder / channel.FILE
    address = channel.publish(owner, identity.new_id(), 4567)
    data = decode(path.read_bytes())
    if invalid == "unknown":
        path.write_bytes(b"application")
    elif invalid == "large":
        path.write_bytes(b" " * 2049)
    elif invalid == "link":
        os.link(path, folder / "second")
    elif invalid == "duplicate":
        path.write_bytes(b'{"api":"other",' + encode(data)[1:])
    elif invalid == "blocked_port":
        data["port"] = min(web.BLOCKED_PORTS)
        path.write_bytes(encode(data))
    else:
        data[invalid] = True if invalid == "port" else "other"
        path.write_bytes(encode(data))
    check = path.read_bytes()
    with patch.object(http.client, "HTTPConnection") as conn:
        with pytest.raises(Problem):
            channel.exchange(address, "status")
        conn.assert_not_called()
    with pytest.raises(Problem), background.listening(owner, identity.new_id()):
        pytest.fail()
    assert path.read_bytes() == check


def test_stale_marker_reclaimed_only_by_matching_locked_root(root):
    owner = channel.scope(root)
    policy.folder(root, "research", "sessions")
    with access.local_lock(root, "workbench"):
        stale = channel.publish(owner, identity.new_id(), 4567)
    with patch.object(identity, "build", return_value="a" * 64):
        with pytest.raises(Problem, match="MANAGEMENT_CHANGED"):
            channel.endpoint(channel.scope(root))
    with access.local_lock(root, "workbench"), pytest.raises(Problem, match="CONTROLLER_BUSY"):
        with background.listening(owner, identity.new_id()):
            pytest.fail()
    assert channel.endpoint(owner) == stale
    with desktop(root) as app:
        assert app.address.instance != stale.instance
        with pytest.raises(Problem):
            channel.retire(stale)
        assert channel.endpoint(owner) == app.address
    assert not channel.present(root)


def test_runtime_replacement_stops_own_listener_and_does_not_remove_other_files(root):
    with background.listening(channel.scope(root), identity.new_id()) as app:
        path = root / "research" / "sessions" / channel.FILE
        old = path.with_suffix(".old")
        path.rename(old)
        policy.publish(path, old.read_bytes())
        with pytest.raises(Problem, match="MANAGEMENT_CHANGED"):
            app.action("index", {}, "")
        for n in range(3):
            assert not app.stopping.is_set()
            app.next_check = 0
            app.service_actions()
            assert app.misses == n + 1
        assert app.stopping.is_set()
    assert path.read_bytes() == old.read_bytes()
    assert not list(path.parent.glob("open-*.html"))


def test_ownership_recheck_on_active_service_replacement(root):
    with desktop(root) as app:
        address = app.address
        request = channel.request(address, "stop")
        with patch.object(compatibility, "identity", return_value="9" * 64):
            status, result = rpc(app, request)
            assert status == 200 and result["body"]["error"] == "MANAGEMENT_CHANGED"
            assert not app.stopping.is_set()
        assert rpc(app, request)[0] == 403
        with pytest.raises(Problem, match="MANAGEMENT_CHANGED"):
            channel.exchange(replace(address, port=address.port - 1), "status")
        assert channel.exchange(address, "status") == address.state(False)
