"""Actual loopback service, private test inventories and a synthetic transport peer."""

import json
import re
import socket
import threading
from contextlib import contextmanager
from http.client import HTTPConnection
from unittest.mock import patch

import pytest
from test_research_control import peer as peer

from labmoor.private import Problem, digest, encode
from labmoor.research import actions, records
from labmoor.workbench import pairing, server


@contextmanager
def live(home, authorize=None):
    with server.serving(home, authorize=authorize) as app:
        thread = threading.Thread(target=app.serve_forever, kwargs={"poll_interval": 0.04})
        thread.start()
        try:
            yield app
        finally:
            app.shutdown()
            thread.join(timeout=3)
            assert not thread.is_alive()


def code(app):
    content = app.session.launcher.read_text(encoding="utf-8")
    return re.search("#pair=([0-9a-f]{64})", content)[1]


def call(app, path="/v1/action", body=None, bearer=None, *, method="POST", headers=None):
    conn = HTTPConnection("127.0.0.1", app.server_port, timeout=6)
    auth = {
        "Content-Type": "application/json",
        "Origin": app.origin,
        "X-LabMoor": "workbench",
        "Sec-Fetch-Site": "same-origin",
    }
    if bearer:
        auth["Authorization"] = "Bearer " + bearer
    if headers:
        auth.update(headers)
    try:
        data = encode(body) if isinstance(body, dict) else body
        conn.request(method, path, body=data, headers=auth)
        response = conn.getresponse()
        raw = response.read()
        assert "no-store" in response.getheader("Cache-Control")
        assert "default-src 'none'" in response.getheader("Content-Security-Policy")
        assert response.getheader("Access-Control-Allow-Origin") is None
        assert response.getheader("Set-Cookie") is None
        return (
            response.status,
            json.loads(raw)
            if response.getheader("Content-Type").startswith("application/json")
            else raw,
        )
    finally:
        conn.close()


def auth(app):
    value = code(app)
    status, result = call(app, "/v1/pair", dict(code=value))
    assert status == 200 and not app.session.launcher.exists()
    assert call(app, "/v1/pair", dict(code=value))[0] == 401
    return result["result"]["bearer"]


def action(app, bearer, kind, **args):
    status, body = call(app, body=dict(action=kind, args=args), bearer=bearer)
    assert status == 200, body.get("error")
    return body["result"]


def test_loopback_session_strict_headers_and_no_logging(peer, capsys):
    with live(peer.home) as app:
        assert app.server_address[0] == "127.0.0.1"
        with pytest.raises(Problem, match="CONTROLLER_BUSY"), server.serving(peer.home):
            pass
        status, page = call(app, "/", method="GET")
        original = code(app)
        assert status == 200 and b"LabMoor" in page and original.encode() not in page
        assert call(app, "/../inventory.json", method="GET")[0] == 404
        assert call(app, "//", method="GET")[0] == 403
        assert call(app, "/index.html?query=1", method="GET")[0] == 404
        assert call(app, "/v1/action", method="OPTIONS")[0] == 501
        assert call(app, "/v1/pair", dict(code="wrong"))[0] == 401
        payload = dict(action="index", args={})
        assert call(app, body=payload)[0] == 401
        bearer = auth(app)
        for custom in [
            {"Origin": "https://untrusted.invalid"},
            {"Host": "localhost"},
            {"Origin": ""},
            {"Sec-Fetch-Site": "cross-site"},
            {"X-LabMoor": ""},
            {"Content-Type": "text/plain"},
            {"Content-Encoding": "gzip"},
            {"Transfer-Encoding": "chunked"},
        ]:
            assert call(app, body=payload, bearer=bearer, headers=custom)[0] == 403
        assert call(app, body=b'{"foo":1,"foo":2}', bearer=bearer)[0] == 400
        assert call(app, body=b"{}", bearer=bearer, headers={"Content-Length": "150000"})[0] == 413
        assert call(app, body=payload, bearer="x")[0] == 401
        assert call(app, body=dict(action="shell", args={"command": "not allowed"}), bearer=bearer)[
            1
        ] == dict(error="UNSUPPORTED_OPERATION")
        assert (
            call(app, body=dict(action="index", args={"source": "/etc"}), bearer=bearer)[0] == 400
        )
        assert call(app, body=payload, bearer=bearer)[0] == 200
        app.session.deadline = 0
        assert call(app, body=payload, bearer=bearer)[0] == 401
        # Rejected authorization must not parse even a large invalid body.
        assert call(app, body=b"x" * 120000, bearer=bearer)[0] == 401
    assert capsys.readouterr() == ("", "")


def test_malformed_duplicate_length_and_host(peer):
    with live(peer.home) as app:
        for duplicate, expected in [
            ("Content-Length: 2", b"413"),
            ("Host: example.invalid", b"403"),
            ("Origin: http://example.invalid", b"403"),
        ]:
            with socket.create_connection(app.server_address, timeout=3) as sock:
                data = (
                    "POST /v1/pair HTTP/1.1\r\nHost: "
                    + app.host
                    + "\r\nOrigin: "
                    + app.origin
                    + "\r\nContent-Length: 2\r\nX-LabMoor: workbench"
                    "\r\nContent-Type: application/json"
                    "\r\n" + duplicate + "\r\n\r\n{}"
                )
                sock.sendall(data.encode())
                assert expected in sock.recv(256).split(b"\r\n", 1)[0]
        assert app.session.launcher.exists()
    assert not app.session.launcher.exists()


def test_expiry_replaced_launcher_and_restart(tmp_path):
    home = tmp_path.resolve()
    item = pairing.Session(home, "http://127.0.0.1:56001")
    item.launcher.write_bytes(b"unrelated")
    item.deadline = 0
    item.expire()
    assert item.launcher.read_bytes() == b"unrelated"
    with pytest.raises(Problem, match="PAIRING_EXPIRED"):
        item.pair("0" * 64)
    with live(home) as app:
        first = auth(app)
    with live(home) as app:
        assert call(app, body=dict(action="index", args={}), bearer=first)[0] == 401
        assert not action(app, auth(app), "index")["runs"]
    with pytest.raises(Problem, match="INVALID_PORT"), server.serving(home, 80):
        pass


def test_http_plan_launch_restart_read_cancel(peer):
    with live(peer.home) as app:
        bearer = auth(app)
        index = action(app, bearer, "index")
        settings = dict(peer.input, hosts=[index["nodes"][0]["key"]])
        plan = action(app, bearer, "plan", settings=settings)
        assert plan["ready"]
        params = dict(plan=plan["id"], confirm=plan["confirm"])
        proposal = action(app, bearer, "review", operation="launch", params=params)
        assert proposal["plan"]["settings"] == settings and "submit" not in peer.commands
        command = dict(id=proposal["id"], digest=proposal["digest"])
        row = action(app, bearer, "approve", **command)
        assert row["run"] == plan["run"]
        assert call(app, body=dict(action="approve", args=command), bearer=bearer)[1] == dict(
            error="APPROVAL_CLOSED"
        )
        assert peer.commands.count("submit") == 1
    with live(peer.home) as app:
        bearer = auth(app)
        for op in ("status", "sync", "cancel"):
            params = dict(run=row["run"])
            if op == "sync":
                params["names"] = ["stdout", "stderr"]
            proposal = action(app, bearer, "review", operation=op, params=params)
            assert proposal["attempt"] == row["attempt"]
            result = action(app, bearer, "approve", id=proposal["id"], digest=proposal["digest"])
            assert result["run"] == row["run"]
        view = action(app, bearer, "detail", run=row["run"])
        assert view["logs"]["stdout"]["text"] == "hello"
        assert not view["can_cancel"] and view["control"] == "CANCEL_REQUESTED"
        assert view["needs_check"] and action(app, bearer, "index")["counts"]["uncertain"] == 1
        assert view["held"] and view["execution"] == "RUNNING"
        assert peer.commands.count("submit") == 1 and peer.commands.count("cancel") == 1


def test_failed_policy_cannot_downgrade(peer):
    seen = []

    def restricted(item):
        seen.append(item["request"]["operation"])
        return actions.approved(item, "terminal")

    with live(peer.home, restricted) as app:
        bearer = auth(app)
        host = action(app, bearer, "index")["nodes"][0]["key"]
        for bad in (True, False):
            row = action(app, bearer, "review", operation="refresh", params=dict(host=host))
            with patch("labmoor.research.access.observe") as observe:
                payload = dict(
                    action="approve",
                    args=dict(id=row["id"], digest=digest("x") if bad else row["digest"]),
                )
                status, resp = call(app, body=payload, bearer=bearer)
                assert status == 400 and resp["error"] == (
                    "APPROVAL_CLOSED" if bad else "OPERATOR_REQUIRED"
                )
                observe.assert_not_called()
        assert seen == ["refresh"]
    with records.transaction(peer.home) as db:
        assert not records.keys(db)


def test_assets_and_cli_have_no_implicit_launch(tmp_path):
    from labmoor.cli import main

    expected = {v[0] for v in server.FILES.values()}
    assert expected == {p.name for p in server.STATIC.iterdir() if p.is_file()}
    with live(tmp_path.resolve()) as app:
        for url, (filename, _) in server.FILES.items():
            status, content = call(app, url, method="GET")
            assert status == 200 and content == (server.STATIC / filename).read_bytes()
        assert call(app, "/v1/action?path=read", body={}, bearer="invalid")[0] == 403
    with patch.object(server, "run") as run:
        assert main(["--home", str(tmp_path), "workbench", "--port", "5555", "--no-open"]) == 0
        run.assert_called_once_with(tmp_path, 5555, False)
