"""Recheck the exact research installation, offline marker and consent before acting."""

from __future__ import annotations

import hashlib
import os
import threading
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch

import pytest
from test_workbench_background_cli import CHECKSUM, INSTALLER
from test_workbench_desktop import desktop, idle
from test_workbench_http import auth
from test_workbench_managed import _marked

from labmoor import __version__, installation
from labmoor.controller import identity
from labmoor.private import Problem
from labmoor.research import compatibility, onboarding
from labmoor.workbench import background, channel, maintenance, managed


@pytest.fixture
def bound(tmp_path):
    home, app = tmp_path.resolve() / "研究根", tmp_path.resolve() / "本机 App"
    onboarding.create(home)
    app.mkdir()
    INSTALLER["bind"](
        app,
        home,
        compatibility.identity(home),
        __version__,
        "fixture.whl",
        CHECKSUM,
        research_manager=True,
    )
    pin = hashlib.sha256((app / "controller.local.json").read_bytes()).hexdigest()
    with patch.object(installation, "package") as package:
        center = maintenance.Center(app, pin)
        yield center, home, package


def test_overview_never_starts_or_supplies_operators_with_paths(bound):
    center, home, package = bound
    with patch.object(managed, "_spawn") as spawn:
        first = center.overview()
        assert first["actions"] == ["start"]
        assert first["service"] == "STOPPED"
        assert str(home) not in str(first) and str(center.app) not in str(first)
        second = center.overview()
        assert first["ticket"] != second["ticket"]
        for ticket in (first["ticket"], second["ticket"]):
            with pytest.raises(Problem, match="REVIEW_REQUIRED"):
                center.control("start", ticket)
        for name in ("address", "stop", "pair", "revisit", "restart", "other"):
            ticket = center.overview()["ticket"]
            with pytest.raises(Problem, match="REVIEW_REQUIRED"):
                center.control(name, ticket)
            with pytest.raises(Problem, match="REVIEW_REQUIRED"):
                center.control("start", ticket)
        ticket = center.overview()["ticket"]
        package.side_effect = Problem("WHEEL_CHANGED", 3)
        with pytest.raises(Problem, match="WHEEL_CHANGED"):
            center.overview()
        package.side_effect = None
        with pytest.raises(Problem, match="REVIEW_REQUIRED"):
            center.control("start", ticket)
        assert not (home / "research" / "workbench.lock").exists()
        assert not channel.present(home)
        spawn.assert_not_called()


def test_modified_manager_refuses_even_after_open(bound):
    center, _, _ = bound
    ticket = center.overview()["ticket"]
    path = center.app / ("Manage-LabMoor.cmd" if os.name == "nt" else "Manage-LabMoor")
    original = path.read_bytes()
    path.write_bytes(original + b"\n")
    with pytest.raises(Problem, match="LAUNCHER_CHANGED"):
        center.control("start", ticket)
    path.write_bytes(original)
    with pytest.raises(Problem, match="REVIEW_REQUIRED"):
        center.control("start", ticket)


def test_stale_marker_replacement_before_start_and_after_spawn_is_rejected(bound):
    center, home, _ = bound
    with _marked(home) as previous:
        pass
    review = center.overview()
    assert review["service"] == "STALE"
    prior = channel.fingerprint(previous)
    with _marked(home) as new:
        pass
    with patch.object(managed, "_spawn") as launch:
        with pytest.raises(Problem, match="REVIEW_REQUIRED"):
            center.control("start", review["ticket"])
        with pytest.raises(Problem, match="REVIEW_REQUIRED"):
            managed.reviewed(new.owner, "start", {}, prior)
        launch.assert_not_called()
    with (
        patch.object(background, "_bind") as bind,
        pytest.raises(Problem, match="REVIEW_REQUIRED"),
        background.listening(new.owner, identity.new_id(), previous=prior),
    ):
        pytest.fail()
    bind.assert_not_called()
    with pytest.raises(Problem, match="REVIEW_REQUIRED"):
        channel.publish(new.owner, identity.new_id(), new.port, previous=prior)
    assert channel.endpoint(new.owner) == new


@pytest.mark.parametrize("name", ["pair", "stop"])
def test_consent_changes_after_review_refuse_replacement_and_stop(bound, name):
    center, home, _ = bound
    with desktop(home) as server:
        before = center.overview()
        assert before["actions"] == ["pair", "stop"]
        bearer = "Bearer " + auth(server)
        server.session.browser(dict(op="remember"), bearer)
        with pytest.raises(Problem, match="REVIEW_REQUIRED"):
            center.control(name, before["ticket"])
        idle(server)
        # Even a change after a successful local readback is caught by the original process.
        with pytest.raises(Problem, match="REVIEW_REQUIRED"):
            channel.exchange(server.address, name, remembered=False)
        assert not server.stopping.is_set()
        server.session.verify(bearer)
        assert server.session.remembered()
        fresh = center.overview()
        assert fresh["actions"] == ["revisit", "address", "pair", "stop"]
        with patch.object(managed.webbrowser, "open") as web:
            reply = center.control("address", fresh["ticket"])
            assert reply["return_url"] == server.origin + "/" and not reply["opened"]
            web.assert_not_called()
        with pytest.raises(Problem, match="REVIEW_REQUIRED"):
            center.control("stop", fresh["ticket"])


def test_refresh_cannot_adopt_a_different_instance(bound):
    center, home, _ = bound
    with desktop(home) as first:
        old = center.overview()
        assert first.address.instance == old["instance"]
    with desktop(home) as second:
        with pytest.raises(Problem, match="REVIEW_REQUIRED"):
            center.control("stop", old["ticket"])
        assert not second.stopping.is_set()
        assert channel.exchange(second.address, "status")["instance"] != old["instance"]


def test_one_control_despite_two_callers_and_lost_ack(bound):
    center, home, _ = bound
    ticket = center.overview()["ticket"]
    ready = threading.Barrier(2)

    def submit():
        ready.wait(timeout=5)
        try:
            center.control("start", ticket)
        except Problem as exc:
            return exc.code
        return "unexpected"

    with (
        patch.object(managed, "reviewed", side_effect=Problem("START_UNCONFIRMED", 4)) as begin,
        ThreadPoolExecutor(2) as pool,
    ):
        results = [pool.submit(submit) for _ in range(2)]
        assert sorted(task.result(timeout=10) for task in results) == [
            "REVIEW_REQUIRED",
            "START_UNCONFIRMED",
        ]
        assert begin.call_count == 1 and center.overview()["service"] == "STOPPED"
    assert not channel.present(home)
