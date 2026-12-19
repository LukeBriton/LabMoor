"""Wire compatibility and data minimization on disposable local briefs."""

import io
import json
import subprocess
import sys
from datetime import timedelta
from pathlib import Path
from unittest.mock import patch

import pytest
from test_agent_briefs import issue, sample
from test_research_control import peer as peer

import labmoor
from labmoor import state, transport
from labmoor.agent import briefs, sharing, stdio, tools
from labmoor.private import encode
from labmoor.research import offline, records


def message(method, ident=1, **params):
    data = dict(jsonrpc="2.0", method=method, params=params)
    if ident is not None:
        data["id"] = ident
    return encode(data) + b"\n"


def greeting(version=stdio.LEGACY[0]):
    return message(
        "initialize",
        0,
        protocolVersion=version,
        capabilities={},
        clientInfo=dict(name="isolated", version="0"),
    )


def initialized():
    return message("notifications/initialized", None)


def call(index=1, modern=False):
    info = {"_meta": {stdio.VERSION: stdio.MODERN, stdio.CAPS: {}}} if modern else {}
    return message("tools/call", 2, name=tools.RESULT, arguments=dict(index=index), **info)


@pytest.fixture
def live_brief(peer):
    key = issue(peer.home, sample(peer), True)
    with (
        patch.object(offline, "view", side_effect=AssertionError),
        patch.object(records, "transaction", side_effect=AssertionError),
        patch.object(transport, "_run", side_effect=AssertionError),
    ):
        yield peer.home, key


@pytest.mark.parametrize("version", [*stdio.LEGACY, "2099-01-01"])
def test_legacy_negotiation_and_result(live_brief, version):
    home, key = live_brief
    session = stdio.Session(home, key)
    negotiated = version if version in stdio.LEGACY else stdio.LEGACY[0]
    assert session.receive(call())["error"]["code"] == -32602
    assert session.receive(message("ping"))["result"] == {}
    init = session.receive(greeting(version))["result"]
    assert init["protocolVersion"] == negotiated and init["capabilities"] == {"tools": {}}
    assert session.receive(call())["error"]["code"] == -32602
    assert session.receive(initialized()) is None
    listing = session.receive(message("tools/list", "abc"))["result"]["tools"]
    assert [item["name"] for item in listing] == [tools.STATUS, tools.RESULT]
    assert all(
        t["annotations"]["readOnlyHint"] and not t["inputSchema"]["additionalProperties"]
        for t in listing
    )
    response = session.receive(call())["result"]
    result = json.loads(response["content"][0]["text"])
    assert result["item"]["scores"] == {"accuracy": 0.75, "loss": 0.33}
    if negotiated in stdio.LEGACY[:2]:
        assert response["structuredContent"] == result
        assert set(result["item"]) == set(
            listing[1]["outputSchema"]["properties"]["item"]["required"]
        )
    else:
        assert "structuredContent" not in response and "outputSchema" not in listing[0]
    assert "error" in session.receive(greeting(version))


def test_modern_per_request_discovery_and_denials(live_brief):
    home, key = live_brief
    session = stdio.Session(home, key)
    meta = {stdio.VERSION: stdio.MODERN, stdio.CAPS: {}}
    bad = dict(meta)
    bad[stdio.VERSION] = "2099-12-01"
    denied = session.receive(message("server/discover", _meta=bad))["error"]
    assert denied["code"] == stdio.UNSUPPORTED and stdio.MODERN in denied["data"]["supported"]
    hello = session.receive(message("server/discover", _meta=meta))["result"]
    assert hello["resultType"] == "complete" and hello["_meta"][stdio.SERVER] == stdio.INFO
    assert hello["capabilities"] == {"tools": {}}
    status = session.receive(message("tools/call", _meta=meta, name=tools.STATUS))["result"]
    assert set(status["structuredContent"]["items"][0]) == {
        "index",
        "execution",
        "phase",
        "observed_at",
        "reconcile",
    }
    assert "scores" not in str(status)
    result = session.receive(call(modern=True))["result"]
    assert result["resultType"] == "complete" and result["structuredContent"]["item"]["index"] == 1
    for req in (
        message("tools/list"),
        message("server/discover"),
        message("tools/call", name=tools.STATUS),
        message("server/discover", _meta={stdio.VERSION: stdio.MODERN}),
        message("tools/list", _meta=meta, cursor="hidden"),
        message("resources/read", _meta=meta, uri="file:///secret"),
        message("tools/call", _meta=meta, name="shell", arguments={"cmd": "do not run"}),
        message("tools/call", _meta=meta, name=tools.STATUS, path="private"),
    ):
        reply = session.receive(req)
        assert "error" in reply and "secret" not in str(reply) and "private" not in str(reply)


def test_every_request_rechecks_expiry_and_revocation(live_brief):
    home, key = live_brief
    session = stdio.Session(home, key)
    assert session.receive(call(modern=True))["result"]["isError"] is False
    with patch.object(state, "now", return_value=state.now() + timedelta(hours=1)):
        expired = session.receive(call(modern=True))["result"]
        assert expired["isError"] and "BRIEF_EXPIRED" in str(expired)
    sharing.revoke(home, key)
    closed = session.receive(call(modern=True))["result"]
    assert closed["isError"] and "BRIEF_CLOSED" in str(closed)
    assert not any(k in str(closed) for k in ("accuracy", "structuredContent", key))
    output = io.BytesIO()
    assert stdio.run(home, key, io.BytesIO(call()), output) == 3 and not output.getvalue()


def test_no_path_selection_role_change_or_improper_index(live_brief):
    home, key = live_brief
    session = stdio.Session(home, key)
    session.receive(greeting())
    session.receive(initialized())
    for arg in [None, True, 1.0, {}, [], 2, 0, -1, "private", "../../other", 9]:
        result = session.receive(call(arg))["result"]
        assert result["isError"] and "private" not in str(result)
    for name in (tools.STATUS, tools.RESULT):
        for field in (
            "command",
            "shell",
            "agent",
            "grant",
            "path",
            "run",
            "log",
            "start",
            "cancel",
        ):
            req = message("tools/call", name=name, arguments={"index": 1, field: "do not echo"})
            result = session.receive(req)["result"]
            assert result["isError"] and "do not echo" not in str(result)
    value = briefs.folder(home) / (key + ".json")
    value.write_bytes(b'{"text":"leak"}')
    assert "BRIEF_UNAVAILABLE" in str(session.receive(call()))
    assert "leak" not in str(session.receive(call()))


def test_bad_frames_are_bounded_and_never_logged(live_brief):
    home, key = live_brief
    data = (
        b"\xff\n[]\n" + b'{"id":1,"id":1}\n' + message("ping", True) + message("ping", "../unknown")
    )
    output = io.BytesIO()
    assert stdio.run(home, key, io.BytesIO(data), output) == 0
    lines = output.getvalue().splitlines()
    assert len(lines) == 5 and all("error" in json.loads(s) for s in lines)
    assert b"unknown" not in output.getvalue()
    for bad in (b"x" * stdio.MAX_LINE + b"\n", b"partial"):
        output = io.BytesIO()
        assert stdio.run(home, key, io.BytesIO(bad), output) == 2
        assert len(output.getvalue()) < 256


def test_real_process_framing_and_no_ledger_access(live_brief, tmp_path):
    home, key = live_brief
    (home / "execution" / "ledger.sqlite3").rename(home / "sealed-fixture.sqlite3")
    location = Path(labmoor.__file__).resolve().parent.parent
    code = (
        "import sys,runpy;sys.path.insert(0,sys.argv.pop(1));"
        "runpy.run_module('labmoor',run_name='__main__')"
    )
    args = [
        sys.executable,
        "-I",
        "-B",
        "-c",
        code,
        str(location),
        "--home",
        str(home),
        "agent",
        "--brief",
        key,
    ]
    feed = greeting() + initialized() + message("tools/list", "tools") + call() + call(99)
    result = subprocess.run(args, input=feed, cwd=tmp_path, capture_output=True, timeout=20)
    assert result.returncode == 0 and result.stderr == b""
    output = [json.loads(x) for x in result.stdout.splitlines()]
    assert len(output) == 4 and output[1]["id"] == "tools"
    assert output[2]["result"]["structuredContent"]["item"]["scores"]["accuracy"] == 0.75
    assert output[3]["result"]["isError"]
    assert not (home / "execution" / "ledger.sqlite3").exists()
    assert key.encode() not in result.stdout and b"private-user" not in result.stdout
