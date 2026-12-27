"""Install one independently trusted LabMoor wheel. This tool never updates an existing app."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import stat
import subprocess
import sys
from pathlib import Path
from typing import NoReturn

WINDOWS = """@echo off
setlocal DisableDelayedExpansion
"%~dp0Scripts\\python.exe" -I -B -X utf8 "%~dp0workbench.py"
if errorlevel 1 (
  echo LabMoor could not start. Check the message above.
  pause
  exit /b 1
)
"""
POSIX = """#!/bin/sh
set -eu
test "$#" = 0 || exit 2
here=$(CDPATH= cd -P -- "$(dirname -- "$0")" && pwd -P)
exec "$here/bin/python" -I -B -X utf8 "$here/workbench.py"
"""
BACKGROUND = {
    "--background": "start",
    "--status": "status",
    "--revisit": "revisit",
    "--pair": "pair",
    "--stop": "stop",
}
_ENTRY_HEAD = '''"""Local-only workbench entry. No shell interpolation of controller paths."""

import json
import sys
from pathlib import Path

if __name__ == "__main__":
    args = sys.argv[1:]
    actions = BACKGROUND_ACTIONS
    action = actions.get(args[0]) if args else None
    if action:
        if args[1:] and not (action in ("start", "revisit", "pair") and args[1:] == ["--no-open"]):
            raise SystemExit("Only --background, --revisit and --pair accept one --no-open.")
    elif args not in ([], ["--no-open"], ["--check"], ["--status"], ["--stop"]):
        options = list(actions) or ["--status", "--stop"]
        raise SystemExit("Only --check, --no-open, " + ", ".join(options) + " are supported.")
    try:
        from labmoor import installation
        from labmoor.private import Problem
        pin = "PIN_SHA"
        try:
'''
_RESEARCH_MANAGE = """            if action == "manage":
                try:
                    installation.manage(Path(__file__).parent, pin)
                except Problem as exc:
                    if exc.code != "MAINTENANCE_UI_UNAVAILABLE":
                        raise
                    raise SystemExit(
                        "MAINTENANCE_UI_UNAVAILABLE. Use this app's Python with "
                        "-I -B workbench.py --status. See chapter 51 for background controls."
                    ) from None
                raise SystemExit(0)
"""
_ENTRY_BODY = """            if action:
                if not hasattr(installation, "background"):
                    raise SystemExit("This installation has no background workbench.")
                result = installation.background(
                    Path(__file__).parent, pin, action, browser="--no-open" not in args
                )
                print(json.dumps(result, sort_keys=True))
                raise SystemExit(0)
            root, report = installation.check(Path(__file__).parent, pin)
        except Problem as exc:
            if exc.code == "CONTROLLER_BUSY" and not sys.argv[1:]:
                try:
                    installation.revisit(Path(__file__).parent, pin)
                except Problem as refused:
                    print("Cannot return to workbench.", refused.code, file=sys.stderr)
                    raise SystemExit(refused.status) from None
                print("revisited true")
                raise SystemExit(0)
            raise SystemExit("Invalid installation or controller. " + exc.code) from None
        if sys.argv[1:] == ["--check"]:
            print(json.dumps(report, sort_keys=True))
            raise SystemExit(0)
        from labmoor.cli import main
        if report.get("target") == "local-cpu":
            if sys.argv[1:] in (["--status"], ["--stop"]):
                raise SystemExit(main(["controller", "--home", str(root), sys.argv[1][2:]]))
            from labmoor.controller import lifecycle
            try:
                status = lifecycle.start(root)
                if status["build"] != report["build"]:
                    raise SystemExit("Different service build. Check the original installation.")
                opened = lifecycle.open_page(root, browser=not sys.argv[1:])
            except Problem as exc:
                raise SystemExit("Local controller unavailable. " + exc.code) from None
            if not opened["opened"]:
                print("Open within 3 min under the controller root:", opened["launcher"])
            raise SystemExit(0)
        if sys.argv[1:] in (["--status"], ["--stop"]):
            raise SystemExit("This installation has no background controller.")
    except Exception:
        raise SystemExit("Invalid installation or private controller.") from None
    raise SystemExit(main(["--home", str(root), "workbench", *sys.argv[1:]]))
"""

ENTRY = _ENTRY_HEAD + _ENTRY_BODY
RESEARCH_ENTRY = _ENTRY_HEAD + _RESEARCH_MANAGE + _ENTRY_BODY
MANAGED_ENTRY = '''"""Local CPU application, including the optional maintenance center."""

import sys
from pathlib import Path

if __name__ == "__main__":
    try:
        from labmoor.controller import launcher
    except Exception:
        raise SystemExit("Invalid installation.") from None
    raise SystemExit(launcher.run(Path(__file__).parent, "PIN_SHA", sys.argv[1:]))
'''

# Run these with the newly installed interpreter, with no development tree on sys.path.
VERIFY = """
from pathlib import Path
import sys
from labmoor import __version__, installation
installation.package(Path(sys.prefix).absolute(), Path(sys.argv[1]).name, sys.argv[2])
print(__version__)
"""

RESEARCH_CAPABILITY = """
from labmoor import installation
print(getattr(installation, "RESEARCH_MANAGER", "legacy"))
"""

CONTROLLER = """
from pathlib import Path
import sys
from labmoor.research import compatibility
print(compatibility.review(Path(sys.argv[1]))["controller"])
"""

CPU_CONTROLLER = """
from pathlib import Path
import sys
from labmoor.controller import identity, store
root = identity.load(Path(sys.argv[1]))
store.offline(root)
print(root.id)
"""


class Refused(Exception):
    """Only fixed diagnostics can reach the terminal."""


class Parser(argparse.ArgumentParser):
    def error(self, message: str) -> NoReturn:
        self.exit(2, "Invalid installer arguments. Use --help.\n")


def check(test: object, code: str) -> None:
    if not test:
        raise Refused(code)


def location(path: Path) -> Path:
    # Reject network and device paths before even a stat or changing drives.
    check(
        not path.as_posix().startswith(("//", "\\\\"))
        and ".." not in path.parts
        and str(path).isprintable()
        and (not path.drive or path.is_absolute()),
        "INVALID_LOCATION",
    )
    path = path.absolute()
    check(not path.as_posix().startswith(("//", "\\\\")), "INVALID_LOCATION")
    if os.name == "nt":
        for part in path.parts[1:]:
            check(not re.search(r'[:*?"<>|]|[. ]$', part), "INVALID_LOCATION")
    return path


def directory(path: Path, *, new: bool) -> Path:
    path = location(path)
    check(path.parent != path, "INVALID_LOCATION")
    for part in reversed((path if not new else path.parent).parents):
        plain_dir(part)
    plain_dir(path.parent if new else path)
    if new:
        check(not os.path.lexists(path), "DESTINATION_EXISTS")
    return path


def plain_dir(path: Path) -> None:
    try:
        info = path.lstat()
    except FileNotFoundError as exc:
        raise Refused("DIRECTORY_MISSING") from exc
    check(
        stat.S_ISDIR(info.st_mode)
        and not getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT,
        "UNSAFE_DIRECTORY",
    )


def regular(path: Path, code: str) -> os.stat_result:
    for parent in reversed(path.parents):
        plain_dir(parent)
    try:
        info = path.lstat()
    except FileNotFoundError as exc:
        raise Refused(code) from exc
    check(
        stat.S_ISREG(info.st_mode)
        and info.st_nlink == 1
        and not getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT,
        code,
    )
    return info


def package(path: Path, checksum: str) -> bytes:
    check(re.fullmatch(r"[0-9a-fA-F]{64}", checksum), "INVALID_DIGEST")
    check(re.fullmatch(r"labmoor-[a-zA-Z0-9.]+-py3-none-any\.whl", path.name), "INVALID_WHEEL")
    path = location(path)
    info = regular(path, "UNSAFE_WHEEL")
    check(0 < info.st_size <= 16 * 1024**2, "UNSAFE_WHEEL")
    with path.open("rb") as stream:
        check(os.path.samestat(info, os.fstat(stream.fileno())), "WHEEL_CHANGED")
        data = stream.read(info.st_size + 1)
    check(
        len(data) == info.st_size and hashlib.sha256(data).hexdigest() == checksum.lower(),
        "DIGEST_MISMATCH",
    )
    return data


def command(executable: Path, args: list[str], step: str) -> str:
    allowed = {
        "PATH",
        "WINDIR",
        "SYSTEMROOT",
        "SYSTEMDRIVE",
        "COMSPEC",
        "TEMP",
        "TMP",
        "TMPDIR",
        "LANG",
        "LC_ALL",
        "USERPROFILE",
        "HOME",
        "LOCALAPPDATA",
        "APPDATA",
        "PROGRAMFILES",
    }
    env = {k: v for k, v in os.environ.items() if k.upper() in allowed}
    env["PIP_CONFIG_FILE"] = os.devnull
    try:
        result = subprocess.run(
            [str(executable), "-I", "-B", "-X", "utf8", *args],
            env=env,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            timeout=120,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise Refused(step) from exc
    check(result.returncode == 0, step)
    return result.stdout.decode("utf-8").strip()


def create(path: Path, data: bytes) -> None:
    with path.open("xb") as stream:
        stream.write(data)
        stream.flush()
        os.fsync(stream.fileno())


def bind(
    app: Path,
    home: Path,
    controller: str,
    version: str,
    wheel: str,
    sha256: str,
    *,
    local_cpu: bool = False,
    managed: bool = False,
    research_manager: bool = False,
) -> None:
    check(not managed or local_cpu, "CPU_ROOT_REQUIRED")
    check(not research_manager or not local_cpu, "RESEARCH_ROOT_REQUIRED")
    length = 32 if local_cpu else 64
    check(
        len(controller) == length and re.fullmatch(r"[0-9a-f]+", controller), "INVALID_CONTROLLER"
    )
    windows = os.name == "nt"
    launcher = app / ("Open-LabMoor.cmd" if windows else "Open-LabMoor")
    body = (WINDOWS.replace("\n", "\r\n") if windows else POSIX).encode("ascii")
    if local_cpu:
        kind = "local-cpu-2" if managed else "local-cpu-1"
        template = MANAGED_ENTRY if managed else ENTRY.replace("BACKGROUND_ACTIONS", "{}")
    elif research_manager:
        kind = "local-3"
        actions = BACKGROUND | {"--manage": "manage"}
        template = RESEARCH_ENTRY.replace("BACKGROUND_ACTIONS", repr(actions))
    else:
        kind = "local-2"
        template = ENTRY.replace("BACKGROUND_ACTIONS", repr(BACKGROUND))
    link = dict(
        format=kind,
        home=str(home),
        controller=controller,
        version=version,
        wheel=wheel,
        sha256=sha256.lower(),
        launcher=hashlib.sha256(body).hexdigest(),
        entry=hashlib.sha256(template.encode("ascii")).hexdigest(),
    )
    if managed or research_manager:
        manager = app / ("Manage-LabMoor.cmd" if windows else "Manage-LabMoor")
        script = body.replace(b'workbench.py"', b'workbench.py" --manage')
        check(script.count(b" --manage") == 1, "INVALID_LAUNCHER")
        link["manager"] = hashlib.sha256(script).hexdigest()
        create(manager, script)
        if not windows:
            manager.chmod(0o700)
    raw = json.dumps(link, sort_keys=True).encode("ascii")
    entry = template.replace("PIN_SHA", hashlib.sha256(raw).hexdigest())
    create(app / "controller.local.json", raw)
    create(app / "workbench.py", entry.encode("ascii"))
    create(launcher, body)
    if not windows:
        launcher.chmod(0o700)


def install(
    wheel: Path,
    sha256: str,
    app: Path,
    home: Path,
    initialize: bool,
    expect_controller: str | None = None,
    *,
    local_cpu: bool = False,
) -> str:
    check(sys.version_info >= (3, 11) and sys.flags.isolated, "USE_PYTHON_311_WITH_ISOLATION")
    check(not local_cpu or initialize or expect_controller is not None, "CPU_ROOT_REQUIRED")
    if expect_controller is not None:
        check(
            not initialize and re.fullmatch("[a-f0-9]{16}", expect_controller),
            "INVALID_CONTROLLER_TAG",
        )
    app = directory(app, new=True)
    home = directory(home, new=initialize)
    check(
        not app.resolve().is_relative_to(home.resolve())
        and not home.resolve().is_relative_to(app.resolve()),
        "OVERLAPPING_ROOTS",
    )
    if not initialize:
        regular(home / "execution" / "ledger.sqlite3", "CONTROLLER_LEDGER_REQUIRED")
    data = package(wheel, sha256)
    dev = Path(sys.executable)
    pip = ["-m", "pip", "--isolated", "--disable-pip-version-check", "--no-cache-dir"]
    command(dev, [*pip, "--version"], "PIP_REQUIRED")
    app.mkdir(mode=0o700)
    command(dev, ["-m", "venv", "--without-pip", str(app)], "VENV_FAILED")
    folder = app / "wheels"
    folder.mkdir(mode=0o700)
    saved = folder / wheel.name
    create(saved, data)
    python = app / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    target = [*pip, "--python", str(python)]
    source = saved.as_uri() + "#sha256=" + sha256.lower()
    command(
        dev,
        [*target, "install", "--no-index", "--no-deps", "--no-compile", "--require-hashes", source],
        "OFFLINE_INSTALL_FAILED",
    )
    command(dev, [*target, "check"], "PACKAGE_CONFLICT")
    version = command(python, ["-c", VERIFY, str(saved), sha256.lower()], "INSTALLED_FILES_INVALID")
    check(re.fullmatch(r"[a-zA-Z0-9.]+", version), "INVALID_VERSION")
    research_manager = False
    if not local_cpu:
        feature = command(python, ["-c", RESEARCH_CAPABILITY], "CAPABILITIES_UNAVAILABLE")
        check(feature in ("legacy", "research-maintenance-1"), "CAPABILITIES_UNAVAILABLE")
        research_manager = feature == "research-maintenance-1"
    if initialize:
        init = (
            ["controller", "--home", str(home), "init", "--json"]
            if local_cpu
            else ["--home", str(home), "research", "init", "--json"]
        )
        command(python, ["-m", "labmoor", *init], "INITIALIZATION_FAILED")
    review = CPU_CONTROLLER if local_cpu else CONTROLLER
    controller = command(python, ["-c", review, str(home)], "CONTROLLER_UNAVAILABLE")
    if expect_controller is not None:
        check(controller[:16] == expect_controller, "CONTROLLER_CHANGED")
    managed = False
    if local_cpu:
        info = command(
            python, ["-m", "labmoor", "controller", "capabilities"], "CAPABILITIES_UNAVAILABLE"
        )
        features = json.loads(info)["capabilities"].get("operator_features", [])
        managed = "local-maintenance-1" in features
    bind(
        app,
        home,
        controller,
        version,
        wheel.name,
        sha256,
        local_cpu=local_cpu,
        managed=managed,
        research_manager=research_manager,
    )
    raw = command(python, [str(app / "workbench.py"), "--check"], "APP_CHECK_FAILED")
    report = json.loads(raw)
    check(
        report.get("ok") is True
        and report.get("version") == version
        and report.get("controller_tag") == controller[:16],
        "APP_CHECK_FAILED",
    )
    print("Controller", controller[:16], "verified. Runs:", report["runs"])
    return version


def main() -> int:
    parser = Parser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--wheel", type=Path, required=True)
    parser.add_argument("--sha256", required=True, help="independently reviewed wheel digest")
    parser.add_argument("--app", type=Path, required=True, help="new local application directory")
    parser.add_argument("--home", type=Path, required=True, help="private controller root")
    parser.add_argument(
        "--local-cpu",
        action="store_true",
        help="isolated local CPU service (requires --initialize or --expect-controller)",
    )
    binding = parser.add_mutually_exclusive_group()
    binding.add_argument("--initialize", action="store_true", help="create a new controller only")
    binding.add_argument(
        "--expect-controller",
        help="require the 16-character tag of a previously checked existing controller",
    )
    args = parser.parse_args()
    try:
        version = install(
            args.wheel,
            args.sha256,
            args.app,
            args.home,
            args.initialize,
            args.expect_controller,
            local_cpu=args.local_cpu,
        )
    except Refused as exc:
        print("Installation stopped.", str(exc), file=sys.stderr)
        return 3
    except (OSError, ValueError, RuntimeError):
        print("Installation stopped. Check local paths and permissions.", file=sys.stderr)
        return 5
    print("Installed LabMoor", version, "in a new venv. Verified wheel and Runner archives.")
    print(
        "Open Open-LabMoor.cmd in that directory."
        if os.name == "nt"
        else "Run Open-LabMoor in that directory."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
