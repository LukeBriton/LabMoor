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
ENTRY = '''"""Local-only workbench entry. No shell interpolation of controller paths."""

import json
import sys
from pathlib import Path

from labmoor.cli import main
from labmoor.private import Problem, local_file
from labmoor.snapshot import policy

if __name__ == "__main__":
    if sys.argv[1:] not in ([], ["--no-open"]):
        raise SystemExit("Only --no-open is supported here.")
    try:
        path = Path(__file__).with_name("controller.local.json")
        home = json.loads(policy.stable(path, 65536))["home"]
        if type(home) is not str or not Path(home).is_absolute() or ".." in Path(home).parts:
            raise ValueError
        root = local_file(Path(home))
        policy.tree(root / "execution")
        policy.plain(root / "execution" / "ledger.sqlite3")
    except (OSError, TypeError, KeyError, ValueError, Problem):
        raise SystemExit("Invalid private controller reference.") from None
    raise SystemExit(main(["--home", home, "workbench", *sys.argv[1:]]))
'''

# Run this comparison with the newly installed interpreter, with no development source on sys.path.
VERIFY = """
from hashlib import sha256
from importlib import metadata
from pathlib import Path
import sys, zipfile
import labmoor
from labmoor.execution import bundle
from labmoor.research import deployment,onboarding
def check(condition):
    if not condition:
        raise SystemExit(1)
root=Path(sys.prefix).resolve()
base=Path(labmoor.__file__).resolve().parent.parent
check(sys.flags.isolated and base.is_relative_to(root))
check(metadata.version("labmoor")==labmoor.__version__)
check({d.metadata["Name"].lower() for d in metadata.distributions()}=={"labmoor"})
check(sha256(Path(sys.argv[1]).read_bytes()).hexdigest()==sys.argv[2])
with zipfile.ZipFile(sys.argv[1]) as wheel:
    for name in wheel.namelist():
        if name.startswith("labmoor/") and not name.endswith("/"):
            file=(base/name).resolve()
            check(file.is_relative_to(base) and file.read_bytes()==wheel.read(name))
check((base/"labmoor"/"workbench"/"static"/"index.html").is_file())
check(len(onboarding.read())==6)
for raw,size,digest in [
    (bundle.archive(),34612,"8380607b71680ca31bb9e78b7923054c2336dfec85f1ec49ad789fc0e7103bad"),
    (bundle.archive(snapshot=True),57461,
        "aa97ea674d6d898e044fb789c057af5ea2e72a1e680a3b431fdf416abfc82604"),
    (deployment.archive(),122037,
        "98aa2571ad5a9acc7db073c0e70048e92b193968f031f05d5cedbd4d8f346547"),
]:
    check(len(raw)==size and sha256(raw).hexdigest()==digest)
print(labmoor.__version__)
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


def install(wheel: Path, sha256: str, app: Path, home: Path, initialize: bool) -> str:
    check(sys.version_info >= (3, 11) and sys.flags.isolated, "USE_PYTHON_311_WITH_ISOLATION")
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
    if initialize:
        command(
            python,
            ["-m", "labmoor", "--home", str(home), "research", "init", "--json"],
            "INITIALIZATION_FAILED",
        )
    link = dict(home=str(home), version=version, wheel=wheel.name, sha256=sha256.lower())
    create(app / "controller.local.json", json.dumps(link, sort_keys=True).encode("ascii"))
    create(app / "workbench.py", ENTRY.encode("ascii"))
    if os.name == "nt":
        create(app / "Open-LabMoor.cmd", WINDOWS.replace("\n", "\r\n").encode("ascii"))
    else:
        launcher = app / "Open-LabMoor"
        create(launcher, POSIX.encode("ascii"))
        launcher.chmod(0o700)
    return version


def main() -> int:
    parser = Parser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--wheel", type=Path, required=True)
    parser.add_argument("--sha256", required=True, help="independently reviewed wheel digest")
    parser.add_argument("--app", type=Path, required=True, help="new local application directory")
    parser.add_argument("--home", type=Path, required=True, help="private controller root")
    parser.add_argument("--initialize", action="store_true", help="create a new controller only")
    args = parser.parse_args()
    try:
        version = install(args.wheel, args.sha256, args.app, args.home, args.initialize)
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
