"""Verify the installed research maintenance entry with real, withdrawn Tk windows.

Use python -I -B tools/check-research-desktop.py --wheel FILE --sha256 SHA on
Windows with Tk and an independently trusted local wheel. The installer creates
a disposable application and a new research root. No existing service is chosen.
Only native prompts and browser opening are simulated. No interactive UI is shown.
"""

from __future__ import annotations

import argparse
import gc
import hashlib
import io
import json
import os
import re
import runpy
import shutil
import stat
import subprocess
import sys
import tempfile
import time
import traceback
import webbrowser
from contextlib import redirect_stderr, redirect_stdout
from http.client import HTTPConnection
from pathlib import Path
from typing import Any, NoReturn
from unittest.mock import patch

APP = "应用 & App"
ROOT = "研究 & 桌面"
PREFIX = "lm-research-desktop-"
BUTTONS = {"refresh", "start", "revisit", "address", "pair", "stop"}
WORKER = "import runpy,sys;runpy.run_path(sys.argv[1])['exercise'](sys.argv[2])"
Record = dict[str, Any]


def sha(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def process(base: Path, python: Path, *args: str) -> bytes:
    names = ("SYSTEMROOT", "WINDIR", "COMSPEC", "PATHEXT", "PROGRAMFILES", "SYSTEMDRIVE")
    env = {k: os.environ[k] for k in names if k in os.environ}
    for key in ("HOME", "USERPROFILE", "LOCALAPPDATA", "APPDATA", "TEMP", "TMP", "TMPDIR"):
        env[key] = str(base)
    env["PIP_NO_INDEX"] = "1"
    result = subprocess.run(
        [str(python), "-I", "-B", "-X", "utf8", *args],
        cwd=base,
        env=env,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        creationflags=subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0,
    )
    assert result.returncode == 0 and not result.stderr and len(result.stdout) < 131072
    return result.stdout


def pending(home: Path) -> Path:
    (page,) = (home / "research" / "sessions").glob("open-*.html")
    assert re.fullmatch(r"open-[0-9a-f]{16}\.html", page.name)
    return page


def remember(page: Path, port: int) -> None:
    """Opt in on the private fixture. Never forward browser session data to the driver."""
    from labmoor.private import decode, encode
    from labmoor.snapshot import policy

    def post(path: str, data: Record, bearer: str = "") -> Record:
        headers = {
            "Content-Type": "application/json",
            "Origin": f"http://127.0.0.1:{port}",
            "X-LabMoor": "workbench",
        }
        if bearer:
            headers["Authorization"] = "Bearer " + bearer
        conn = HTTPConnection("127.0.0.1", port, timeout=6)
        try:
            conn.request("POST", path, encode(data), headers)
            reply = conn.getresponse()
            assert reply.status == 200
            result: Record = decode(reply.read(8192))["result"]
            return result
        finally:
            conn.close()

    code = re.search(rb"#pair=([0-9a-f]{64})", policy.stable(page, 4096))
    assert code is not None
    session = post("/v1/pair", dict(code=code[1].decode("ascii")))
    assert not page.exists()
    post("/v1/session", dict(op="remember"), session["bearer"])


class Check:
    def __init__(self, checksum: str):
        import labmoor
        from labmoor import installation
        from labmoor.workbench import channel

        self.base = Path.cwd().resolve()
        self.app = self.base / APP
        self.home = self.base / ROOT
        self.entry = self.app / "workbench.py"
        assert self.base.name.startswith(PREFIX) and self.app == Path(sys.prefix).absolute()
        assert sys.prefix != sys.base_prefix and Path(labmoor.__file__).resolve().is_relative_to(
            self.app
        )
        self.python = Path(sys.executable)
        binding = self.app / "controller.local.json"
        link = installation.binding(self.app, sha(binding.read_bytes()))
        assert link["format"] == "local-3" and link["sha256"] == checksum
        assert link["home"] == str(self.home) and "manager" in link
        manager = self.app / ("Manage-LabMoor.cmd" if os.name == "nt" else "Manage-LabMoor")
        script = manager.read_bytes()
        assert script.count(b" --manage") == 1 and sha(script) == link["manager"]
        self.owner = channel.scope(self.home, link["controller"])
        self.initial = self.bound("--check")
        assert self.initial["ok"] and not self.initial.get("target")
        assert (
            self.initial["version"] == labmoor.__version__
            and self.initial["wheel_sha256"] == checksum
        )
        assert self.initial["controller_tag"] == self.owner.controller[:16]
        assert not self.initial["runs"] and not self.initial["deployments"]
        assert not self.initial["network"] and not self.initial["migration"]
        self.ledger = self.home / "execution" / "ledger.sqlite3"
        self.before = sha(self.ledger.read_bytes())
        self.instances: list[str] = []
        self.stop_sent: set[str] = set()
        self.window: Any = None
        self.current = ""
        self.line = 0
        self.tk_version = ""
        self.action = ""
        self.opens: list[str] = []
        self.clicks = 0
        self.cancelled = 0

    def bound(self, *args: str) -> Record:
        result: Record = json.loads(process(self.base, self.python, str(self.entry), *args))
        return result

    def status(self) -> Record:
        from labmoor.workbench import managed

        return managed.run(self.home, "status", expected=self.owner.controller)

    def online(self, remembered: bool) -> None:
        info = self.status()
        assert info["service"] == "ONLINE" and info["instance"] == self.current
        assert info["remembered"] is remembered

    def adopt(self, instance: str) -> None:
        assert not self.current and re.fullmatch("[0-9a-f]{32}", instance)
        assert instance not in self.instances
        self.instances.append(instance)
        self.current = instance

    def handoff(self, url: str, new: int, autoraise: bool) -> bool:
        from labmoor.workbench import channel

        endpoint = channel.endpoint(self.owner)
        assert endpoint and new == 2 and autoraise
        if self.action == "start":
            self.adopt(endpoint.instance)
        assert endpoint.instance == self.current
        self.opens.append(self.action)
        if self.action == "revisit":
            assert url == f"http://127.0.0.1:{endpoint.port}/"
            return True
        assert self.action in ("start", "pair") and url == pending(self.home).as_uri()
        return False  # Exercise the visible relative-page fallback, without opening a browser.

    def wait(self, error: str = "") -> None:
        window = self.window
        deadline = time.monotonic() + 90
        while window.busy:
            assert time.monotonic() < deadline
            window.root.update()
            time.sleep(0.01)
        assert window.root.state() == "withdrawn" and not window.root.winfo_ismapped()
        assert window.error == error
        text = [window.root.title(), window.location]
        pending_widgets = list(window.root.winfo_children())
        while pending_widgets:
            widget = pending_widgets.pop()
            pending_widgets.extend(widget.winfo_children())
            if "text" in widget.keys():
                text.append(str(widget.cget("text")))
        visible = "\n".join(text)
        assert self.owner.controller not in visible and str(self.base) not in visible
        assert "#pair=" not in visible and "Bearer " not in visible
        assert set(re.findall(r"\b[0-9a-f]{64}\b", visible)) <= {self.owner.build}

    def actions(self, state: str, *enabled: str) -> None:
        assert self.window.state == state
        active = {k for k, b in self.window.buttons.items() if b.instate(["!disabled"])}
        assert active == {"refresh", *enabled}

    def click(self, key: str, *, confirm: bool | None = None, error: str = "") -> None:
        from tkinter import messagebox

        self.action = key
        button = self.window.buttons[key]
        assert button.instate(["!disabled"])
        with patch.object(messagebox, "askokcancel", return_value=confirm) as dialog:
            button.invoke()
            if key == "start" and confirm:
                assert self.window.busy and button.instate(["disabled"])
                button.invoke()
            self.wait(error)
            assert dialog.call_count == int(confirm is not None)
        self.cancelled += int(confirm is False)
        self.clicks += 1
        self.action = ""

    def first(self) -> None:
        from labmoor.workbench import channel

        self.actions("STOPPED", "start")
        self.click("start", confirm=False)
        assert not self.opens and self.status()["service"] == "STOPPED"
        self.click("start", confirm=True)
        self.online(False)
        self.actions("ONLINE", "pair", "stop")
        page = pending(self.home)
        assert (
            self.opens == ["start"]
            and self.window.location == page.relative_to(self.home).as_posix()
        )
        marker = channel.endpoint(self.owner)
        assert marker and marker.instance == self.current
        remember(page, marker.port)
        self.online(True)
        self.click("refresh")
        self.actions("ONLINE", "pair", "stop", "revisit", "address")
        self.click("address")
        url = f"http://127.0.0.1:{marker.port}/"
        assert self.window.location == url and self.opens == ["start"]
        self.click("revisit")
        assert self.window.location == url and self.opens == ["start", "revisit"]
        for key in ("pair", "stop"):
            self.click(key, confirm=False)
            self.online(True)
            assert not list(page.parent.glob("open-*"))
        assert self.opens == ["start", "revisit"]

    def external_stop(self) -> None:
        """Only address the instance created by this test, without retry or process signals."""
        target = self.current
        assert target and target in self.instances and target not in self.stop_sent
        assert self.status()["instance"] == target
        self.stop_sent.add(target)
        data = process(
            self.base,
            self.python,
            "-m",
            "labmoor",
            "--home",
            str(self.home),
            "workbench",
            "stop",
            "--instance",
            target,
            "--json",
        )
        result = json.loads(data)
        assert result["ok"] and result["service"] == "STOPPED" and result["instance"] == target
        self.current = ""

    def second(self) -> None:
        self.actions("ONLINE", "pair", "stop", "revisit", "address")
        self.click("pair", confirm=True)
        self.online(False)
        self.actions("ONLINE", "pair", "stop")
        page = pending(self.home)
        assert self.window.location == page.relative_to(self.home).as_posix()
        assert self.opens == ["start", "revisit", "pair"]

        # Keep the displayed decision while a separate operator command replaces the service.
        self.external_stop()
        assert not page.exists()
        replacement = self.bound("--background", "--no-open")
        assert not replacement["already"] and not replacement["opened"]
        self.adopt(replacement["instance"])
        fresh = pending(self.home)
        assert fresh != page and replacement["launcher"] == fresh.relative_to(self.home).as_posix()
        self.click("stop", confirm=True, error="REVIEW_REQUIRED")
        self.online(False)
        assert not self.window.location and pending(self.home) == fresh

        self.click("refresh")
        self.actions("ONLINE", "pair", "stop")
        self.stop_sent.add(self.current)
        self.click("stop", confirm=True)
        assert self.status()["service"] == "STOPPED" and not list(fresh.parent.iterdir())
        self.current = ""
        self.actions("STOPPED", "start")

    def drive(self, center: Any) -> None:
        from labmoor.workbench import desktop

        self.window = desktop.create(center)
        try:
            assert set(self.window.buttons) == BUTTONS
            version = self.window.root.tk.call("info", "patchlevel")
            assert re.fullmatch(r"\d+\.\d+\.\d+", version)
            self.tk_version = version
            self.wait()
            if not self.instances:
                self.first()
            else:
                self.second()
        except Exception as exc:
            # The launcher deliberately sanitizes exceptions crossing its boundary.
            self.line = driver_line(exc)
            raise
        finally:
            self.window.close()
            self.window = None

    def launch(self) -> None:
        from labmoor.workbench import desktop

        with (
            patch.object(sys, "argv", [str(self.entry), "--manage"]),
            patch.object(desktop, "run", side_effect=self.drive) as run,
        ):
            try:
                runpy.run_path(str(self.entry), run_name="__main__")
            except SystemExit as exc:
                assert exc.code in (0, None)
            run.assert_called_once()
        # Dispose of any cyclic Tk references on the original GUI thread.
        gc.collect()

    def run(self) -> Record:
        from tkinter import Misc, Wm, messagebox

        assert self.status()["service"] == "STOPPED"
        with (
            patch.object(webbrowser, "open", side_effect=self.handoff),
            patch.object(messagebox, "_show", side_effect=AssertionError),
            patch.object(Misc, "bell", side_effect=AssertionError),
            patch.object(Wm, "deiconify", side_effect=AssertionError),
            patch.object(Wm, "wm_deiconify", side_effect=AssertionError),
        ):
            self.launch()
            after_close = self.bound("--status")
            assert after_close == self.status()
            self.online(True)
            self.launch()
        assert not self.current and len(self.instances) == 2 and self.cancelled == 3
        assert (
            self.bound("--check") == self.initial and sha(self.ledger.read_bytes()) == self.before
        )
        return dict(
            version=self.initial["version"],
            tk=self.tk_version,
            instances=len(self.instances),
            clicks=self.clicks,
            cancelled=self.cancelled,
            handoffs=len(self.opens),
            online_after_close=True,
            replacement_refused=True,
            stopped=True,
        )


def driver_line(exc: BaseException) -> int:
    matches = [f.lineno for f in traceback.extract_tb(exc.__traceback__) if f.filename == __file__]
    return (matches[-1] or 0) if matches else 0


def exercise(checksum: str) -> None:
    """Run solely inside the freshly installed interpreter. Send no child diagnostics."""
    case = None
    result: Record = {}
    try:
        with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()) as errors:
            case = Check(checksum)
            result = case.run()
            assert not errors.tell()
    except (Exception, SystemExit) as exc:
        result = dict(line=(case.line if case else 0) or driver_line(exc))
    # Setup only reads deployment evidence and never requests service startup.
    stopped = case is None
    if case is not None:
        try:
            if case.current and case.current not in case.stop_sent:
                case.external_stop()
            stopped = (
                case.status()["service"] == "STOPPED"
                and not case.current
                and (case.action != "start" or bool(case.instances))
            )
        except Exception:
            pass
    print(json.dumps(dict(result=result, cleanup=stopped)))


def cleanup(base: Path, original: os.stat_result) -> None:
    for attempt in range(8):
        info = base.lstat()
        assert base.name.startswith(PREFIX) and base.resolve(strict=True) == base
        assert stat.S_ISDIR(info.st_mode) and os.path.samestat(original, info)
        assert not getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
        try:
            shutil.rmtree(base)
            return
        except PermissionError as exc:
            if getattr(exc, "winerror", None) not in (5, 32) or attempt == 7:
                raise
            time.sleep(0.03 * 2**attempt)


class Parser(argparse.ArgumentParser):
    def error(self, message: str) -> NoReturn:
        self.exit(2, "Use --wheel FILE --sha256 SHA with a trusted local wheel.\n")


def main() -> None:
    if not __debug__ or not sys.flags.isolated or not sys.dont_write_bytecode:
        raise SystemExit("Run with python -I -B without optimization.")
    parser = Parser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--wheel", type=Path, required=True)
    parser.add_argument("--sha256", required=True)
    args = parser.parse_args()
    pin = args.sha256.lower()
    wheel = args.wheel.absolute()
    if (
        wheel.as_posix().startswith(("//", "\\\\"))
        or not re.fullmatch(r"labmoor-[0-9a-z.]+-py3-none-any\.whl", wheel.name)
        or not re.fullmatch("[0-9a-f]{64}", pin)
    ):
        parser.error("args")
    stage = "private temporary directory"
    cleaned = False
    try:
        base = Path(tempfile.mkdtemp(prefix=PREFIX)).resolve(strict=True)
        original = base.lstat()
        app, home = base / APP, base / ROOT
        installer = Path(__file__).resolve().with_name("install-local.py")
        safe = True
        try:
            stage = "offline installation"
            process(
                base,
                Path(sys.executable),
                str(installer),
                "--wheel",
                str(wheel),
                "--sha256",
                pin,
                "--initialize",
                "--app",
                str(app),
                "--home",
                str(home),
            )
            python = app / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
            stage = "installed entry"
            safe = False
            packet = json.loads(
                process(base, python, "-c", WORKER, str(Path(__file__).resolve()), pin)
            )
            safe = packet["cleanup"] is True
            result = packet["result"]
            if type(result.get("line")) is int:
                stage = f"withdrawn Tk check (driver line {result['line']})"
                raise AssertionError
            stage = "final checks"
            assert set(result) == {
                "version",
                "tk",
                "instances",
                "clicks",
                "cancelled",
                "handoffs",
                "online_after_close",
                "replacement_refused",
                "stopped",
            }
            assert (
                safe
                and result["stopped"]
                and result["online_after_close"]
                and result["replacement_refused"]
            )
            assert result["instances"] == 2 and result["cancelled"] == result["handoffs"] == 3
            assert result["clicks"] == 11 and re.fullmatch(r"[0-9.]+", result["tk"])
            assert wheel.name == "labmoor-" + result["version"] + "-py3-none-any.whl"
        finally:
            if safe:
                cleanup(base, original)
                cleaned = True
    except Exception:
        detail = "Temporary files removed." if cleaned else "Cleanup unconfirmed."
        raise SystemExit(f"Research desktop check failed during {stage}. {detail}") from None
    print(json.dumps(dict(installed=True, withdrawn=True, cleaned=cleaned, **result)))


if __name__ == "__main__":
    main()
