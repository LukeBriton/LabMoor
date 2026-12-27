"""Exercise a withdrawn maintenance window and the real local CPU controller.

Run python -I -B tools/check-controller-desktop.py --source or --require-wheel.
Add --expect-unavailable on a host without Tk or a display to require explicit refusal
and a working isolated CLI. No application installation, production path or network is
selected. The script supplies a synthetic binding report, not installation evidence.
"""

from __future__ import annotations

import argparse
import hashlib
import importlib.metadata
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import traceback
from pathlib import Path
from unittest.mock import patch

SOURCE = Path(__file__).resolve().parents[1] / "src"
ENTRY = "import sys;sys.path.insert(0,sys.argv.pop(1));from labmoor.cli import main;exit(main())"


def application(wheel):
    if not wheel:
        sys.path.insert(0, str(SOURCE))
    import labmoor
    from labmoor import capabilities

    path = Path(labmoor.__file__).resolve()
    if wheel:
        dist = importlib.metadata.distribution("labmoor")
        assert dist.read_text("WHEEL") and dist.version == labmoor.__version__
        assert path == Path(dist.locate_file("labmoor/__init__.py")).resolve()
        assert path.is_relative_to(Path(sys.prefix).resolve()) and SOURCE not in path.parents
        assert capabilities.edition() == "candidate"
        return ["-m", "labmoor"]
    assert path == SOURCE / "labmoor" / "__init__.py"
    assert capabilities.edition() == "development"
    return ["-c", ENTRY, str(SOURCE)]


class Check:
    def __init__(self, base, entry):
        self.base = base
        self.entry = entry
        self.home = base / "本机 & 桌面"
        self.package = base / "已有 & 记录.lmb"
        self.stage = "setup"
        self.window = None

    def cli(self, action):
        env = {
            k: os.environ[k]
            for k in ("SYSTEMROOT", "WINDIR", "COMSPEC", "PATHEXT")
            if k in os.environ
        }
        env.update(
            HOME=str(self.base),
            USERPROFILE=str(self.base),
            LOCALAPPDATA=str(self.base),
            APPDATA=str(self.base),
            TEMP=str(self.base),
            TMP=str(self.base),
            TMPDIR=str(self.base),
        )
        reply = subprocess.run(
            [
                sys.executable,
                "-I",
                "-B",
                "-X",
                "utf8",
                *self.entry,
                "controller",
                "--home",
                str(self.home),
                action,
                "--json",
            ],
            env=env,
            cwd=self.base,
            capture_output=True,
            stdin=subprocess.DEVNULL,
            timeout=90,
        )
        assert not reply.stderr and reply.returncode == 0 and 0 < len(reply.stdout) < 131072
        data = json.loads(reply.stdout)
        assert data["ok"]
        return data

    def wait(self, code=""):
        window = self.window
        limit = time.monotonic() + 90
        while window.busy:
            assert time.monotonic() < limit
            window.root.update()
            time.sleep(0.01)
        assert window.root.state() == "withdrawn" and not window.root.winfo_ismapped()
        assert window.error == code
        visible = "\n".join(var.get() for var in window.text.values())
        assert all(t not in visible for t in window._tickets.values())
        assert "private-project" not in visible and "#pair=" not in visible
        assert self.root.id not in visible
        if code:
            assert code in window.text["feedback"].get()

    def click(self, action, code=""):
        self.stage = action
        button = self.window.buttons[action]
        assert button.instate(["!disabled"])
        button.invoke()
        self.wait(code)

    def active(self, name):
        return self.window.buttons[name].instate(["!disabled"])

    def launch(self):
        from labmoor import __version__
        from labmoor.controller import API, SCHEMA, TARGET, identity, maintenance, store

        self.root = store.initialize(self.home, capacity=2)
        report = dict(
            ok=True,
            target=TARGET,
            controller_tag=self.root.id[:16],
            schema=SCHEMA,
            api=API,
            version=__version__,
            build=identity.build(),
            wheel_sha256="0" * 64,
        )
        self.center = maintenance.Center(self.home, self.root.id, report)
        print("LabMoor", __version__, "schema", SCHEMA, "build", report["build"])

    def service(self):
        from tkinter import messagebox

        from labmoor.controller import lifecycle

        window = self.window
        self.stage = "first read"
        self.wait()
        assert self.active("start") and not self.active("stop")
        assert self.cli("status")["service"] == "STOPPED"
        with patch.object(messagebox, "askyesno", return_value=False):
            self.click("start")
        assert self.cli("status")["service"] == "STOPPED"
        self.stage = "start and reject duplicate or close"
        window.buttons["start"].invoke()
        assert window.busy and not self.active("start")
        window.buttons["start"].invoke()
        window.close()
        assert window.root.winfo_exists()
        self.wait()
        assert self.active("pause") and self.active("open") and self.active("stop")
        with patch.object(lifecycle.webbrowser, "open", return_value=False) as opening:
            self.click("open")
            opening.assert_called_once()
        hint = window.text["launcher"].get()
        assert "3 分钟" in hint
        name = re.search(r"research/sessions/open-[a-f0-9]{16}\.html$", hint)
        assert name and (self.home / name[0]).is_file()
        assert self.active("pair")
        with patch.object(lifecycle.webbrowser, "open", return_value=False) as opening:
            self.click("pair")
            opening.assert_called_once()
        assert not (self.home / name[0]).exists()
        assert "3 分钟" in window.text["launcher"].get()
        self.click("pause")
        assert self.active("resume") and not self.active("pause")
        self.click("resume")
        self.click("drain")
        limit = time.monotonic() + 15
        while self.cli("status")["mode"] != "PAUSED":
            assert time.monotonic() < limit
            time.sleep(0.05)
        self.click("overview")
        self.click("resume")

        def competing(**dialog):
            assert self.root.id[:16] in dialog["detail"]
            assert self.cli("pause")["mode"] == "PAUSED"
            return True

        with patch.object(messagebox, "askyesno", side_effect=competing):
            self.click("drain", "REVIEW_REQUIRED")
        assert not self.active("pause") and self.active("resume")
        assert self.cli("status")["mode"] == "PAUSED"
        self.stage = "replacement instance"
        old = self.cli("status")
        self.cli("stop")
        new = self.cli("start")
        assert new["instance"] != old["instance"] and new["mode"] == "PAUSED"
        self.click("stop", "REVIEW_REQUIRED")
        assert self.cli("status")["instance"] == new["instance"]
        self.click("overview")

    def seed(self):
        from labmoor.controller import client, identity

        self.stage = "reviewed pending work"

        def write(action, **args):
            return client.call(self.home, action, dict(request=identity.new_id(), **args))

        project = write("register", name="private-project")["project"]["id"]
        for seed in (4, 9):
            plan = write("draft", project=project, seeds=[seed], rates=[80], epochs=3)["plan"]
            decision = dict(plan=plan["id"], digest=plan["digest"])
            write("approve", **decision)
            if seed == 4:
                write("enqueue", **decision)
        write("grant", project=project, role="read", seconds=600)
        self.click("overview")
        assert "排队 1" in self.window.text["counts"].get()

    def export(self):
        from tkinter import filedialog, messagebox

        window = self.window
        window.tabs.select(1)
        with patch.object(filedialog, "askdirectory", return_value=str(self.home)):
            self.click("choose_source")
        with patch.object(filedialog, "asksaveasfilename", return_value=str(self.package)):
            self.click("choose_output")
        self.click("inspect", "CONTROLLER_BUSY")
        assert not self.package.exists() and not self.active("export")
        window.tabs.select(0)
        self.click("stop")
        window.tabs.select(1)
        self.click("inspect")
        assert "排队 1" in window.text["inventory"].get() and self.active("export")
        self.cli("start")
        self.cli("stop")
        self.click("export", "REVIEW_REQUIRED")
        assert not self.package.exists() and not self.active("export")
        self.click("inspect")
        with patch.object(messagebox, "askyesno", return_value=False):
            self.click("export")
        assert not self.package.exists()
        self.click("export")
        pin = window.text["checksum"].get()
        assert pin == hashlib.sha256(self.package.read_bytes()).hexdigest()
        assert not window.fields["sha256"].get()
        return pin

    def restore(self, pin):
        from tkinter import filedialog, messagebox

        from labmoor.controller import identity, store

        window = self.window
        window.tabs.select(2)
        with patch.object(filedialog, "askopenfilename", return_value=str(self.package)):
            self.click("choose_file")
        assert not window.fields["sha256"].get()
        with patch.object(filedialog, "askdirectory", return_value=str(self.base)):
            self.click("choose_target")
        target = Path(window.fields["target"].get())
        assert target.parent == self.base and not target.exists()
        window.entries["sha256"].insert(0, "0" * 64)
        self.click("verify", "BACKUP_DIGEST")
        window.entries["sha256"].delete(0, "end")
        window.entries["sha256"].insert(0, pin)
        self.click("verify")
        assert self.active("rehearse") and not self.active("restore")
        self.click("rehearse")
        assert not target.exists() and self.active("restore")
        assert window.text["effects"].get().count("1 项") == 3
        target.mkdir(mode=0o700)
        marker = target / "preserve"
        marker.write_bytes(b"occupied")
        self.click("restore", "ROOT_EXISTS")
        assert marker.read_bytes() == b"occupied" and list(target.iterdir()) == [marker]
        assert not self.active("restore")
        second = self.base / "异地恢复 & 新控制根"
        window.fields["target"].set(str(second))
        self.click("rehearse")
        previous = window.fields["file"].get()
        window.fields["file"].set("")
        window.fields["file"].set(previous)
        assert not self.active("restore")
        self.click("rehearse")
        with patch.object(messagebox, "askyesno", return_value=False):
            self.click("restore")
        assert not second.exists()

        def confirm(**dialog):
            assert str(second) in dialog["detail"] and pin in dialog["detail"]
            assert dialog["detail"].count("1 项") == 3
            return True

        with patch.object(messagebox, "askyesno", side_effect=confirm):
            self.click("restore")
        assert not self.active("restore")
        actual = identity.load(second)
        assert self.root.id != actual.id and actual.id[:16] in window.text["result"].get()
        assert self.center.home == self.home and identity.load(self.home) == self.root
        status = store.offline(actual)
        assert status["mode"] == "PAUSED" and status["service"] == "STOPPED"
        assert status["counts"]["BLOCKED"] == 1 and not status["counts"].get("QUEUED")
        assert window.text["effects"].get().count("1 项") == 3
        assert "绑定" in window.text["next"].get()

    def exercise(self, unavailable):
        from labmoor.controller import desktop
        from labmoor.private import Problem

        assert "tkinter" not in sys.modules
        self.stage = "withdrawn Tk initialization"
        try:
            self.window = desktop.create(self.center)
        except Problem as exc:
            assert unavailable and exc.code == "MAINTENANCE_UI_UNAVAILABLE" and exc.status == 3
            assert self.cli("status")["service"] == "STOPPED"
            print("UI unavailable as required. Isolated CLI read succeeded.")
            return
        try:
            assert not unavailable
            from tkinter import messagebox

            print("Withdrawn Tk", self.window.root.tk.call("info", "patchlevel"))
            with patch.object(messagebox, "askyesno", return_value=True):
                self.service()
                self.seed()
                self.restore(self.export())
                self.window.tabs.select(0)
                self.click("overview")
                self.click("start")
                self.window.close()
                self.window = None
                self.stage = "window close leaves service online"
                current = self.cli("status")
                assert current["service"] == "ONLINE" and current["mode"] == "PAUSED"
                assert current["counts"]["QUEUED"] == 1
        finally:
            stage = self.stage
            if self.window is not None:
                deadline = time.monotonic() + 90
                while self.window.busy and time.monotonic() < deadline:
                    self.window.root.update()
                    time.sleep(0.02)
                self.window.close()
            if (self.home / "runtime.json").exists():
                assert self.cli("stop")["service"] == "STOPPED"
            self.stage = stage
        print(
            "Real controls, mode conflict, replacement, stale backup, dry run and restore passed."
        )


def main():
    if not __debug__ or not sys.flags.isolated or not sys.dont_write_bytecode:
        raise SystemExit("Run with python -I -B without optimization.")
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    selection = parser.add_mutually_exclusive_group(required=True)
    selection.add_argument("--source", action="store_true")
    selection.add_argument("--require-wheel", action="store_true")
    parser.add_argument("--expect-unavailable", action="store_true")
    args = parser.parse_args()
    case = None
    try:
        entry = application(args.require_wheel)
        with tempfile.TemporaryDirectory(prefix="lm-desktop-") as folder:
            case = Check(Path(folder).resolve(), entry)
            case.launch()
            case.exercise(args.expect_unavailable)
    except Exception as exc:
        stage = case.stage if case else "package identity"
        frames = [
            f.lineno for f in traceback.extract_tb(exc.__traceback__) if f.filename == __file__
        ]
        raise SystemExit(
            f"Maintenance check failed during {stage} (driver lines {frames})"
        ) from None


if __name__ == "__main__":
    main()
