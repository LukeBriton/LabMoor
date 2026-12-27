"""Research maintenance UI with synthetic receipts. Tk windows stay withdrawn throughout."""

from __future__ import annotations

import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import pytest

from labmoor.private import Problem
from labmoor.workbench import desktop

_URL = "http://127.0.0.1:48723/"
_PAGE = "research/sessions/open-abcdef1234567890.html"
_ID = "f" * 32
_SCOPE = {"controller_tag": "a" * 16, "build": "b" * 64}
_ONLINE = dict(_SCOPE, service="ONLINE", instance=_ID, started="2026-12-27T08:01:30+00:00")


class Center:
    """Record calls and simulate changes made between an action and its readback."""

    def __init__(self):
        self.status = dict(_SCOPE, service="STOPPED")
        self.calls = []
        self.threads = set()
        self.serial = 0
        self.read_error = self.action_error = None
        self.opened = False
        self.alter = {}
        self.ready = threading.Event()
        self.release = threading.Event()
        self.release.set()

    def overview(self):
        self.threads.add(threading.get_ident())
        self.serial += 1
        self.ticket = f"{self.serial:064x}"
        if self.read_error:
            raise self.read_error
        actions = ["start"]
        if self.status["service"] == "ONLINE":
            actions = ["pair", "stop"]
            if self.status["remembered"]:
                actions.extend(("revisit", "address"))
        return dict(self.status, actions=actions, ticket=self.ticket, version="0.1.0.dev32")

    def control(self, name, ticket):
        self.threads.add(threading.get_ident())
        self.calls.append((name, ticket))
        self.ready.set()
        assert self.release.wait(5)
        if self.action_error:
            raise self.action_error
        if name == "stop":
            self.status = dict(_SCOPE, service="STOPPED")
            result = dict(self.status, instance=_ID)
        elif name in ("start", "pair"):
            self.status = dict(_ONLINE, remembered=False)
            result = dict(self.status, launcher=_PAGE, opened=self.opened)
            if name == "start":
                result["already"] = False
        else:
            assert name in ("address", "revisit")
            result = dict(self.status, return_url=_URL, opened=self.opened)
        result.update(self.alter)
        return result


def test_optional_tk_and_non_main_thread_are_explicit_refusals(monkeypatch):
    center = Center()
    with ThreadPoolExecutor(max_workers=1) as pool:
        with pytest.raises(Problem, match="MAINTENANCE_UI_UNAVAILABLE"):
            pool.submit(desktop.create, center).result(timeout=4)
    monkeypatch.setitem(sys.modules, "tkinter", None)
    with pytest.raises(Problem, match="MAINTENANCE_UI_UNAVAILABLE") as refusal:
        desktop.run(center)
    assert refusal.value.status == 3
    assert not center.calls and not center.serial


@pytest.mark.parametrize(
    "change",
    [
        {"controller_tag": "/private-untrusted"},
        {"started": "not UTC"},
        {"actions": ["start", "revisit"]},
        {"actions": ["stop", "stop"]},
        {"actions": ["other"]},
        {"remembered": 1},
        {"version": "0.1.0.dev32\n/private-untrusted"},
        {"ticket": "invalid"},
        {"private": "secret"},
    ],
)
def test_malformed_overview_never_enables_an_action(change):
    center = Center()
    center.status = dict(_ONLINE, remembered=False)
    data = center.overview()
    data.update(change)
    center.overview = lambda: data
    reply = desktop._execute(center, "refresh", {}, False)
    assert reply.error and not reply.review and not reply.location and not center.calls
    assert "private" not in reply.message


@pytest.mark.parametrize(
    "change",
    [
        {"return_url": "http://localhost:12345/"},
        {"return_url": "http://127.0.0.1:65536/"},
        {"return_url": _URL + "?private"},
        {"return_url": _URL + "#pair=private"},
        {"return_url": _URL + "other"},
        {"return_url": "http://127.0.0.1:12345\n/private"},
        {"opened": True},
        {"opened": 0},
        {"instance": "c" * 32},
        {"build": "c" * 64},
        {"service": "STOPPED"},
        {"launcher": _PAGE},
    ],
)
def test_address_requires_matching_clean_receipt(change):
    center = Center()
    center.status = dict(_ONLINE, remembered=True)
    center.alter = change
    reply = desktop._execute(center, "address", center.overview(), False)
    assert reply.error == "INVALID_RESPONSE" and not reply.location
    assert "private" not in reply.message and center.serial == 2 and len(center.calls) == 1


def test_other_instance_and_bad_launcher_cannot_supply_a_page():
    center = Center()
    old = center.overview()
    center.alter = {"launcher": "../private"}
    result = desktop._execute(center, "start", old, False)
    assert result.error == "INVALID_RESPONSE" and not result.location
    center.alter.clear()
    control = center.control

    def replaced(name, ticket):
        reply = control(name, ticket)
        center.status["instance"] = "e" * 32
        return reply

    center.control = replaced
    current = desktop._execute(center, "pair", result.review, False)
    assert current.error == "INVALID_RESPONSE" and not current.location
    assert current.review["instance"] == "e" * 32 and center.serial == 3


def wait(window):
    until = time.monotonic() + 6
    while window.busy:
        assert time.monotonic() < until
        window.root.update()
        time.sleep(0.01)
    if not window._closed:
        assert window.root.state() == "withdrawn" and not window.root.winfo_ismapped()


def click(window, name, error=""):
    assert window.buttons[name].instate(["!disabled"])
    window.buttons[name].invoke()
    wait(window)
    assert window.error == error


def enabled(window):
    return {name for name, button in window.buttons.items() if button.instate(["!disabled"])}


@pytest.fixture
def ui(monkeypatch):
    tk = pytest.importorskip("tkinter")
    from tkinter import messagebox

    def forbidden(*args, **kwargs):
        pytest.fail("no profile or visible UI")

    monkeypatch.setattr(tk.Tk, "readprofile", forbidden)
    monkeypatch.setattr(tk.Tk, "deiconify", forbidden)
    monkeypatch.setattr(messagebox, "askokcancel", lambda **kwargs: True)
    center = Center()
    try:
        window = desktop.create(center)
    except Problem as exc:
        if exc.code == "MAINTENANCE_UI_UNAVAILABLE" and sys.platform != "win32":
            pytest.skip("Tk display unavailable")
        raise
    try:
        assert window.busy and not enabled(window)
        wait(window)
        assert not window.error
        yield window, center
    finally:
        center.release.set()
        wait(window)
        window.close()


def test_withdrawn_review_and_declined_confirmations(ui, monkeypatch):
    from tkinter import messagebox

    window, center = ui
    assert center.serial == 1 and not center.calls
    assert window.state == "STOPPED" and enabled(window) == {"refresh", "start"}
    assert all(window.root.bind(k) for k in ("<F5>", "<Control-l>", "<Control-w>"))
    assert all(button.bind("<Return>") for button in window.buttons.values())
    assert center.ticket not in "\n".join(v.get() for v in window.text.values())
    assert _SCOPE["controller_tag"] in window.text["identity"].get()
    assert window.text["build"].get() == _SCOPE["build"]
    prompts = []

    def decline(**values):
        assert values["parent"] is window.root and values["default"] == messagebox.CANCEL
        assert not enabled(window) and window.busy
        assert _SCOPE["controller_tag"] in values["detail"]
        prompts.append(values)
        return False

    monkeypatch.setattr(messagebox, "askokcancel", decline)
    center.status["service"] = "STALE"
    click(window, "refresh")
    click(window, "start")
    assert window.state == "STALE" and "上次记录" in prompts[0]["detail"]
    center.status = dict(_ONLINE, remembered=False)
    click(window, "refresh")
    click(window, "pair")
    click(window, "stop")
    assert all(_ID in p["detail"] and "失效" in p["detail"] for p in prompts[1:])
    assert len(prompts) == 3 and not center.calls and center.serial == 6


def test_browser_handoff_fallback_and_fresh_tickets(ui):
    window, center = ui
    click(window, "start")
    assert enabled(window) == {"refresh", "pair", "stop"}
    assert window.location == _PAGE and "3 分钟" in window.text["feedback"].get()
    assert window._destination.instate(["readonly"])
    assert _ID == window.text["instance"].get() and "UTC" in window.text["time"].get()
    center.status["remembered"] = True
    click(window, "refresh")
    assert not window.location
    assert enabled(window) == {"refresh", "pair", "stop", "address", "revisit"}
    click(window, "address")
    assert window.location == _URL
    assert window._destination.selection_present()
    center.opened = True
    click(window, "revisit")
    assert window.location == _URL
    center.opened = False
    click(window, "pair")
    assert window.location == _PAGE and "address" not in enabled(window)
    click(window, "stop")
    assert window.state == "STOPPED" and not window.location
    assert center.calls == [
        (action, f"{number:064x}")
        for action, number in zip(
            ("start", "address", "revisit", "pair", "stop"), (1, 3, 4, 5, 6), strict=True
        )
    ]


def test_failed_control_rereads_once_and_failed_refresh_revokes_actions(ui):
    window, center = ui
    click(window, "start")
    center.action_error = Problem("REVIEW_REQUIRED")
    click(window, "pair", "REVIEW_REQUIRED")
    assert len(center.calls) == 2 and center.serial == 3 and not window.location
    assert window.state == "ONLINE"
    center.action_error = Problem("STOP_UNCONFIRMED")
    click(window, "stop", "STOP_UNCONFIRMED")
    assert len(center.calls) == 3 and center.serial == 4
    center.read_error = OSError("private customer data")
    click(window, "refresh", "LOCAL_IO")
    assert window.state == "UNKNOWN" and enabled(window) == {"refresh"}
    assert not window.text["build"].get() and not window.text["instance"].get()
    assert "private" not in "\n".join(v.get() for v in window.text.values())
    center.read_error = None
    click(window, "refresh")
    assert enabled(window) == {"refresh", "pair", "stop"} and len(center.calls) == 3


def test_successful_handoff_or_failed_readback_never_exposes_a_stale_page(ui):
    window, center = ui
    center.opened = True
    click(window, "start")
    assert not window.location and "已请求打开配对页" in window.text["feedback"].get()
    center.opened = False
    center.read_error = Problem("MANAGEMENT_CHANGED")
    click(window, "pair", "MANAGEMENT_CHANGED")
    assert window.state == "UNKNOWN" and not window.location
    assert enabled(window) == {"refresh"} and len(center.calls) == 2


def test_close_waits_for_the_only_worker_and_never_stops_the_service(ui):
    window, center = ui
    center.release.clear()
    window.buttons["start"].invoke()
    assert center.ready.wait(2)
    assert window.busy and not enabled(window)
    window.buttons["start"].invoke()
    window.buttons["refresh"].invoke()
    window.close()
    window.root.update()
    assert window.busy and window.root.winfo_exists() and not window.root.winfo_ismapped()
    center.release.set()
    wait(window)
    assert window._closed and len(center.calls) == 1 and center.serial == 2
    assert len(center.threads) == 1 and threading.get_ident() not in center.threads
    assert center.status["service"] == "ONLINE"
