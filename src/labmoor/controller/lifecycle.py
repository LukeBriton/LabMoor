"""Manual service lifecycle. Stop always goes through the authenticated original instance."""

from __future__ import annotations

import os
import re
import subprocess
import sys
import time
import webbrowser
from contextlib import closing
from pathlib import Path

from ..execution import codec
from ..private import Problem, Record, require, write
from ..research import access
from ..snapshot import policy
from . import API, client, identity, server, store, worker
from .identity import OPERATOR

START_TIMEOUT = 20
STOP_TIMEOUT = worker.TIME_LIMIT + 15


def serve(home: Path) -> None:
    root = identity.load(home)
    path = home / "runtime.json"
    build = identity.build()
    with store.authority(root) as service, server.listening(service) as listener:
        data = dict(
            api=API,
            controller=root.id,
            instance=service.instance,
            pid=os.getpid(),
            port=listener.server_port,
            started=codec.now(),
            build=build,
            launch=os.environ.get("LABMOOR_START_ID") or identity.new_id(),
        )
        if os.path.lexists(path):
            identity.private(path)
        write(path, data)
        try:
            with worker.running(service):
                try:
                    while not service.stopping.is_set():
                        listener.handle_request()
                        listener.service_actions()
                except KeyboardInterrupt:
                    service.shutdown()
        finally:
            # On Windows, concurrent short-lived readers may temporarily deny deletion.
            for attempt in range(12):
                try:
                    if os.path.lexists(path) and client.endpoint(root) == data:
                        path.unlink()
                    break
                except PermissionError:
                    if attempt == 11:
                        raise
                    time.sleep(0.025)
        require(not service.failed.is_set(), "WORKER_UNAVAILABLE", 5)


def status(home: Path) -> Record:
    root = identity.load(home)
    try:
        return dict(service="ONLINE", **client.call(home, "health", {}))
    except Problem as exc:
        if exc.status != 4:
            raise
        return store.offline(root)


def start(home: Path) -> Record:
    root = identity.load(home)
    if os.path.lexists(root.home / "runtime.json"):
        current = status(home)
        if current["service"] == "ONLINE":
            return dict(already=True, **current)
    # Start the exact same checkout or installed distribution, even with other versions on PATH.
    entry = (
        "import sys;sys.path.insert(0,sys.argv.pop(1));"
        "from labmoor.cli import main;sys.exit(main())"
    )
    argv = [
        sys.executable,
        "-I",
        "-B",
        "-c",
        entry,
        str(Path(__file__).absolute().parents[2]),
        "controller",
        "--home",
        str(root.home),
        "serve",
    ]
    env = {
        name: os.environ[name]
        for name in (
            "SYSTEMROOT",
            "WINDIR",
            "TEMP",
            "TMP",
            "TMPDIR",
            "LANG",
            "LC_ALL",
        )
        if name in os.environ
    }
    launch = identity.new_id()
    env.update(USERPROFILE=str(root.home), HOME=str(root.home), LABMOOR_START_ID=launch)
    child = subprocess.Popen(
        argv,
        cwd=root.home,
        env=env,
        close_fds=True,
        start_new_session=os.name != "nt",
        creationflags=subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    deadline = time.monotonic() + START_TIMEOUT
    while time.monotonic() < deadline:
        if child.poll() is not None:
            raise Problem("CONTROLLER_BUSY" if child.returncode == 3 else "START_FAILED", 4)
        try:
            address = client.endpoint(root)
            if address["launch"] == launch:
                health = client.exchange(root, address, OPERATOR, "health", {})
                require(
                    health["instance"] == address["instance"]
                    and health["build"] == address["build"],
                    "INCOMPATIBLE",
                    3,
                )
                return dict(service="ONLINE", already=False, **health)
        except (OSError, Problem):
            pass
        time.sleep(0.08)
    raise Problem("START_UNCONFIRMED", 4)


def stop(home: Path) -> Record:
    root = identity.load(home)
    address = client.endpoint(root)
    client.exchange(root, address, OPERATOR, "stop", dict(request=identity.new_id()))
    deadline = time.monotonic() + STOP_TIMEOUT
    while time.monotonic() < deadline:
        with closing(store.connect(root.db, readonly=True)) as db:
            active = db.execute("SELECT instance FROM controller").fetchone()[0]
        if active is None:
            try:
                with access.local_lock(root.home, "writer"):
                    info = store.offline(root)
                    if info["service"] == "STOPPED":
                        return dict(instance=address["instance"], **info)
            except Problem as exc:
                if exc.code != "CONTROLLER_BUSY":
                    raise
        elif active != address["instance"]:
            break
        time.sleep(0.1)
    raise Problem("STOP_UNCONFIRMED", 4)


def open_page(home: Path, *, browser: bool) -> Record:
    result = client.call(home, "open", {})
    name = result["launcher"]
    require(re.fullmatch(r"research/sessions/open-[a-f0-9]{16}\.html", name), "INVALID_RESPONSE", 3)
    path = home.absolute() / name
    policy.tree(path.parent)
    identity.private(path)
    opened = browser and webbrowser.open(path.as_uri(), new=2, autoraise=True)
    return dict(launcher=name, opened=opened)


def restart(home: Path) -> Record:
    if status(home)["service"] == "ONLINE":
        stop(home)
    return start(home)
