"""Authenticated clean-URL return on disposable local controller instances."""

from unittest.mock import patch

import pytest
from test_controller_lifecycle import command, post, write
from test_controller_lifecycle import online as online

from labmoor.controller import client, commands, lifecycle, store
from labmoor.private import Problem
from labmoor.snapshot import policy


def test_revisit_is_read_only_before_pair_after_remember_and_after_reset(online):
    home = online.home
    address = client.endpoint(online)
    origin = f"http://127.0.0.1:{address['port']}"
    headers = {"Origin": origin, "X-LabMoor": "workbench"}
    assert "browser-revisit-1" in commands.capabilities()["operator_features"]
    assert "browser-revisit-1" in client.call(home, "health", {})["features"]
    page = home / lifecycle.open_page(home, browser=False)["launcher"]
    content = policy.stable(page, 4096)
    failure = dict(ok=False, error=dict(code="BROWSER_NOT_REMEMBERED"))
    assert command(home, "revisit", "--no-browser", status=3) == failure
    assert content == policy.stable(page, 4096)
    code = content.split(b"#pair=")[1].split(b'"')[0].decode()
    status, packet = post(online, "/v1/pair", dict(code=code), **headers)
    assert status == 200
    headers["Authorization"] = "Bearer " + packet["result"]["bearer"]
    with patch.object(lifecycle.webbrowser, "open", side_effect=AssertionError):
        with pytest.raises(Problem, match="BROWSER_NOT_REMEMBERED"):
            lifecycle.revisit(home, browser=True)
    assert post(online, "/v1/session", dict(op="remember"), **headers)[0] == 200
    assert command(home, "revisit", "--no-browser") == dict(
        ok=True, return_url=origin + "/", opened=False
    )
    with patch.object(lifecycle.webbrowser, "open", return_value=True) as opening:
        assert lifecycle.revisit(home, browser=True) == dict(return_url=origin + "/", opened=True)
        opening.assert_called_once_with(origin + "/", new=2, autoraise=True)
    assert not list(home.rglob("open-*.html"))
    assert post(online, "/v1/session", dict(op="info"), **headers)[1]["result"]["remembered"]
    assert client.endpoint(online)["instance"] == address["instance"]
    replacement = home / lifecycle.open_page(home, browser=False)["launcher"]
    assert command(home, "revisit", "--no-browser", status=3) == failure
    assert replacement.exists()
    assert post(online, "/v1/session", dict(op="info"), **headers)[0] == 401


def test_only_the_original_operator_and_instance_can_revisit(online):
    home = online.home
    project = write(home, "register", name="Example")["project"]["id"]
    grant = write(home, "grant", role="read", seconds=600, project=project)["grant"]["id"]
    before = lifecycle.status(home)
    args = dict(expected_mode=before["mode"])
    assert "features" not in client.call(home, "health", {}, grant=grant)
    with pytest.raises(Problem, match="PERMISSION_DENIED"):
        client.call(home, "revisit", args, grant=grant)
    with pytest.raises(Problem, match="INVALID_REQUEST"):
        client.call(home, "revisit", {})
    with pytest.raises(Problem, match="INVALID_REQUEST"):
        client.call(home, "revisit", dict(args, url="/"))
    with pytest.raises(Problem, match="REVIEW_REQUIRED"):
        lifecycle.reviewed(home, "revisit", dict(before, instance="e" * 32))
    lifecycle.reviewed(home, "pause", before)
    with pytest.raises(Problem, match="REVIEW_REQUIRED"):
        lifecycle.reviewed(home, "revisit", before)
    live = lifecycle.status(home)
    for invalid in (
        dict(remembered=1),
        dict(remembered=True, url="/"),
        dict(launcher="other"),
        dict(return_port=1234),
    ):
        with patch.object(client, "exchange", return_value=invalid):
            with pytest.raises(Problem, match="INVALID_RESPONSE"):
                lifecycle.reviewed(home, "revisit", live)
    assert not list(home.rglob("open-*.html"))


def test_revisit_does_not_start_a_stopped_controller(tmp_path):
    root = store.initialize(tmp_path / "合成")
    assert command(root.home, "revisit", "--no-browser", status=4) == dict(
        ok=False, error=dict(code="SERVICE_UNAVAILABLE")
    )
    assert not (root.home / "runtime.json").exists()
    assert not list(root.home.rglob("open-*.html"))
    assert store.offline(root)["service"] == "STOPPED"
