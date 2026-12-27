"""Local lifecycle client for the optional research workbench background process."""

from __future__ import annotations

import os
import re
import subprocess
import sys
import threading
import time
import webbrowser
from contextlib import nullcontext
from pathlib import Path
from secrets import token_hex

from ..controller import identity
from ..private import Problem, Record, require
from ..research import access, compatibility
from ..snapshot import policy
from . import channel, revisit

START_TIMEOUT = 20
STOP_TIMEOUT = 15
_ENV = (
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
)
_ENTRY = """
import sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
from labmoor.private import Problem
from labmoor.workbench.background import serve
try:
    previous = sys.argv[6] if len(sys.argv) == 7 else None
    serve(Path(sys.argv[2]), sys.argv[3], sys.argv[4], sys.argv[5], previous=previous)
except Problem as exc:
    raise SystemExit(exc.status) from None
"""


def _spawn(
    scope: channel.Scope, launch: str, previous: str | None = None
) -> subprocess.Popen[bytes]:
    child = subprocess.Popen(
        [
            sys.executable,
            "-I",
            "-B",
            "-X",
            "utf8",
            "-c",
            _ENTRY,
            str(Path(__file__).absolute().parents[2]),
            str(scope.home),
            scope.controller,
            scope.build,
            launch,
            *([previous] if previous is not None else []),
        ],
        # A Windows process retains its cwd briefly after the workbench lock is released.
        cwd=Path(sys.executable).absolute().parent,
        env={name: os.environ[name] for name in _ENV if name in os.environ},
        close_fds=True,
        start_new_session=os.name != "nt",
        creationflags=subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    # A long-lived Python caller still reaps its own child. CLI exit never waits for it.
    threading.Thread(target=child.wait, daemon=True).start()
    return child


def _idle(scope: channel.Scope, marker: channel.Endpoint | None) -> bool:
    """Confirm no active owner without creating a workbench lock on a new research root."""
    path = scope.home / "research" / "workbench.lock"
    exists = os.path.lexists(path)
    guard = access.local_lock(scope.home, "workbench") if exists else nullcontext()
    try:
        with guard:
            require(channel.scope(scope.home, scope.controller) == scope, "MANAGEMENT_CHANGED", 3)
            require(channel.endpoint(scope) == marker, "MANAGEMENT_CHANGED", 3)
            require(exists or not os.path.lexists(path), "CONTROLLER_BUSY", 3)
            return True
    except Problem as exc:
        if exc.code != "CONTROLLER_BUSY":
            raise
        return False


def _offline(scope: channel.Scope, stale: bool = False) -> Record:
    return dict(
        service="STALE" if stale else "STOPPED",
        controller_tag=scope.controller[:16],
        build=scope.build,
    )


def _open(url: str) -> bool:
    try:
        return webbrowser.open(url, new=2, autoraise=True)
    except (OSError, webbrowser.Error, subprocess.SubprocessError):
        return False


def _page(scope: channel.Scope, reply: Record, browser: bool) -> Record:
    name = reply.get("launcher")
    if type(name) is not str or not re.fullmatch(
        r"research/sessions/open-[0-9a-f]{16}\.html", name
    ):
        raise Problem("INVALID_RESPONSE", 4)
    path = scope.home / name
    policy.tree(path.parent)
    identity.private(path.parent, directory=True)
    identity.private(path)
    return dict(reply, opened=browser and _open(path.as_uri()))


def _start(
    scope: channel.Scope,
    stale: channel.Endpoint | None,
    browser: bool,
    *,
    previous: str | None = None,
) -> Record:
    # The child repeats the compatibility and identity checks under the actual authority lock.
    report = compatibility.review(scope.home)
    require(report["controller"] == scope.controller, "CONTROLLER_CHANGED", 3)
    require(channel.endpoint(scope) == stale, "MANAGEMENT_CHANGED", 3)
    launch = token_hex(16)
    try:
        child = _spawn(scope, launch) if previous is None else _spawn(scope, launch, previous)
    except OSError:
        raise Problem("START_FAILED", 4) from None
    deadline = time.monotonic() + START_TIMEOUT
    while time.monotonic() < deadline:
        status = child.poll()
        if status is not None:
            if status == 3:
                raise Problem("CONTROLLER_BUSY", 3)
            raise Problem("START_FAILED", 4)
        marker = channel.endpoint(scope)
        if marker is not None and marker.launch == launch:
            try:
                reply = channel.exchange(marker, "initial")
            except Problem as exc:
                if exc.code != "SERVICE_UNAVAILABLE":
                    raise
            else:
                return dict(_page(scope, reply, browser), already=False)
        else:
            require(marker is None or marker == stale, "CONTROLLER_BUSY", 3)
        time.sleep(0.08)
    raise Problem("START_UNCONFIRMED", 4)


def _stop(
    scope: channel.Scope, marker: channel.Endpoint, *, remembered: bool | None = None
) -> Record:
    if remembered is None:
        channel.exchange(marker, "stop")
    else:
        channel.exchange(marker, "stop", remembered=remembered)
    deadline = time.monotonic() + STOP_TIMEOUT
    while time.monotonic() < deadline:
        try:
            if _idle(scope, None):
                return dict(_offline(scope), instance=marker.instance)
        except Problem as exc:
            if exc.code != "MANAGEMENT_CHANGED":
                raise
            break
        time.sleep(0.08)
    raise Problem("STOP_UNCONFIRMED", 4)


def run(
    home: Path,
    action: str,
    *,
    browser: bool = True,
    instance: str | None = None,
    expected: str | None = None,
) -> Record:
    """Dispatch one explicit local action. Never restart, pair or stop as a fallback."""
    require(
        type(action) is str
        and action in ("start", "status", "pair", "revisit", "stop")
        and type(browser) is bool
        and (browser or action in ("start", "pair", "revisit"))
        and (instance is None or action in ("pair", "revisit", "stop")),
        "INVALID_REQUEST",
    )
    if instance is not None:
        identity.identifier(instance)
    scope = channel.scope(home, expected)
    marker = channel.endpoint(scope)
    if _idle(scope, marker):
        if action == "status":
            return _offline(scope, stale=marker is not None)
        if action == "start":
            return _start(scope, marker, browser)
        raise Problem("SERVICE_UNAVAILABLE", 4)
    if marker is None:
        raise Problem("CONTROLLER_BUSY", 3)
    require(instance is None or marker.instance == instance, "REVIEW_REQUIRED", 3)
    if action == "stop":
        return _stop(scope, marker)
    if action == "revisit":
        return _return(marker, browser=browser)
    reply = channel.exchange(marker, "status" if action == "start" else action)
    if action == "start":
        return dict(reply, already=True)
    if action == "pair":
        return _page(scope, reply, browser)
    return reply


def reviewed(owner: channel.Scope, action: str, state: Record, marker: str) -> Record:
    """Apply a desktop review to exactly the observed service or offline marker."""
    require(channel.scope(owner.home) == owner, "CONTROLLER_CHANGED", 3)
    endpoint = channel.endpoint(owner)
    require(channel.fingerprint(endpoint) == marker, "REVIEW_REQUIRED", 3)
    if action == "start":
        require(
            _idle(owner, endpoint) and state == _offline(owner, endpoint is not None),
            "REVIEW_REQUIRED",
            3,
        )
        return _start(owner, endpoint, True, previous=marker)
    if endpoint is None or _idle(owner, endpoint):
        raise Problem("REVIEW_REQUIRED", 3)
    remembered = state.get("remembered")
    require(type(remembered) is bool and state == endpoint.state(remembered), "REVIEW_REQUIRED", 3)
    if action == "stop":
        return _stop(owner, endpoint, remembered=remembered)
    if action == "pair":
        reply = channel.exchange(endpoint, "pair", remembered=remembered)
        return _page(owner, reply, True)
    require(action in ("address", "revisit") and remembered, "REVIEW_REQUIRED", 3)
    return _return(endpoint, browser=action == "revisit")


def _return(marker: channel.Endpoint, *, browser: bool) -> Record:
    reply = channel.exchange(marker, "revisit")
    require(reply.get("remembered") is True, "INVALID_RESPONSE", 4)
    url = f"http://127.0.0.1:{marker.port}/"
    return dict(reply, return_url=url, opened=browser and _open(url))


def return_to_running(home: Path, *, expected: str | None = None) -> None:
    """Route a busy default launcher exactly once, retaining foreground return semantics."""
    if not channel.present(home):
        revisit.revisit(home, expected=expected)
        return
    result = run(home, "revisit", expected=expected)
    if not result["opened"]:
        print("Open in the remembered browser:", result["return_url"], file=sys.stderr, flush=True)
        raise Problem("BROWSER_OPEN_FAILED", 3)
