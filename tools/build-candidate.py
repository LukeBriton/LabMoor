"""Build offline from a named local Git commit. Never tag, upload or install a package."""

from __future__ import annotations

import argparse
import base64
import csv
import gzip
import hashlib
import io
import json
import os
import re
import runpy
import shutil
import subprocess
import sys
import tarfile
import tempfile
import tomllib
import zipfile
from datetime import UTC, datetime
from email.parser import BytesParser
from importlib import metadata
from pathlib import Path, PurePosixPath

ROOT = Path(__file__).resolve().parent.parent
MARKERS = (
    b"-----BEGIN " + b"OPENSSH PRIVATE KEY-----",
    b"-----BEGIN " + b"RSA PRIVATE KEY-----",
    b"-----BEGIN " + b"EC PRIVATE KEY-----",
)
OFFLINE_GUIDES = (
    "docs/27-local-controller.md",
    "docs/28-controller-mcp.md",
    "docs/29-local-experiment.md",
    "docs/30-controller-backup.md",
    "docs/31-controller-reports.md",
    "docs/32-local-measurements.md",
    "docs/33-measurement-comparison.md",
    "docs/34-plan-review.md",
    "docs/35-grid-templates.md",
    "docs/36-report-screening.md",
    "docs/37-trainer-history.md",
    "docs/38-plan-watch.md",
    "docs/39-research-recovery.md",
    "docs/40-measurement-cohorts.md",
    "docs/41-bounded-racing.md",
    "docs/42-transfer-review.md",
    "docs/43-race-observation.md",
    "docs/44-file-preview.md",
    "docs/45-research-matrix.md",
    "docs/46-tensorboard-scalars.md",
    "docs/47-validation-selection.md",
    "docs/48-research-report-library.md",
    "docs/49-workbench-return.md",
    "docs/50-report-series.md",
    "docs/51-workbench-service.md",
    "docs/52-research-manager.md",
    "docs/53-training-arguments.md",
    "docs/54-resource-directories.md",
)
OFFLINE_SAMPLES = (
    "examples/trainer.synthetic.json",
    "examples/metrics.synthetic.csv",
    "examples/metrics.candidate.synthetic.csv",
    "examples/lightning.synthetic.csv",
)
REQUIRED_SDIST = {
    "tools/install-local.py",
    "src/labmoor/controller/worker.py",
    "tools/check-controller-mcp.py",
    "tools/check-report-mcp.py",
    "tools/check-report-share.mjs",
    "src/labmoor/controller/shared_report.py",
    "src/labmoor/controller/grant_file.py",
    "tools/controller-browser.mjs",
    "tools/check-controller-upgrade.py",
    "tools/check-controller-mixed.mjs",
    "src/labmoor/controller/backup.py",
    "src/labmoor/controller/reports.py",
    "src/labmoor/controller/series_store.py",
    "src/labmoor/controller/maintenance.py",
    "src/labmoor/controller/desktop.py",
    "src/labmoor/controller/launcher.py",
    "tools/check-controller-desktop.py",
    "tools/check-stale-holds.mjs",
    "tools/check-controller-series.py",
    "tools/measurements-browser.mjs",
    "tools/check-plan-review.mjs",
    "tools/check-review-mcp.py",
    "tools/check-grid-templates.mjs",
    "tools/check-template-mcp.py",
    "src/labmoor/controller/grid_history.py",
    "src/labmoor/controller/grid_templates.py",
    "src/labmoor/workbench/static/grids.js",
    "src/labmoor/controller/review_history.py",
    "src/labmoor/controller/reviews.py",
    "tools/check-alignment.py",
    "tools/check-alignment.mjs",
    "src/labmoor/controller/alignment.py",
    "src/labmoor/controller/alignment_view.py",
    "src/labmoor/controller/alignment_export.py",
    "src/labmoor/workbench/static/alignment.js",
    *OFFLINE_GUIDES,
    *OFFLINE_SAMPLES,
    "src/labmoor/research/survey_frames.py",
    "tests/test_research_directory_capacity.py",
    "src/labmoor/research/argument_review.py",
    "src/labmoor/research/argument_tokens.py",
    "src/labmoor/workbench/static/arguments.js",
    "tests/test_research_argument_review.py",
    "src/labmoor/workbench/desktop.py",
    "src/labmoor/workbench/maintenance.py",
    "tests/test_research_desktop.py",
    "tests/test_research_maintenance.py",
    "tests/test_research_manager_binding.py",
    "tools/check-research-desktop.py",
    "src/labmoor/workbench/background.py",
    "src/labmoor/workbench/channel.py",
    "src/labmoor/workbench/managed.py",
    "tools/check-research-background.mjs",
    "tests/test_workbench_desktop.py",
    "tests/test_workbench_background_cli.py",
    "tests/test_workbench_managed.py",
    "tools/check-report-series.py",
    "tools/check-report-series.mjs",
    "tests/report_series_fixture.py",
    "src/labmoor/workbench/static/reportseries.js",
    "src/labmoor/research/report_series.py",
    "src/labmoor/research/report_export.py",
    "src/labmoor/controller/series_files.py",
    "tests/test_research_report_series.py",
    "tests/test_research_report_export.py",
    "tools/check-research-return.mjs",
    "src/labmoor/workbench/revisit.py",
    "tests/test_workbench_revisit.py",
    "tools/check-report-library.py",
    "tools/check-report-library.mjs",
    "tests/report_library_fixture.py",
    "src/labmoor/workbench/static/reportlibrary.js",
    "src/labmoor/research/report_library.py",
    "src/labmoor/research/report_projection.py",
    "tests/test_research_report_projection.py",
    "tests/test_research_report_library.py",
    "tools/check-selection.py",
    "tools/check-selection.mjs",
    "src/labmoor/workbench/static/selection.js",
    "src/labmoor/controller/selection.py",
    "tests/test_controller_selection.py",
    "tests/test_controller_selection_view.py",
    "tools/check-event-import.py",
    "tools/check-pytorch-events.py",
    "tools/check-tensorboard.mjs",
    "src/labmoor/workbench/static/eventpreview.js",
    "src/labmoor/controller/tensorboard_events.py",
    "src/labmoor/controller/tensorboard_wire.py",
    "src/labmoor/research/scalars.py",
    "tests/test_controller_tensorboard_events.py",
    "tests/test_controller_tensorboard_wire.py",
    "tests/test_controller_tensorboard_cli.py",
    "tests/test_controller_file_preview.py",
    "tests/test_controller_lifecycle.py",
    "tools/check-research-matrix.py",
    "tools/check-research-matrix.mjs",
    "tools/measure-research-matrix.py",
    "tools/check-installed-return.mjs",
    "tests/research_matrix_fixture.py",
    "tests/test_research_matrix.py",
    "tests/test_research_plan_stream.py",
    "src/labmoor/workbench/static/matrix.js",
    "src/labmoor/research/matrix.py",
    "src/labmoor/research/matrix_history.py",
    "src/labmoor/research/matrix_design.py",
    "tools/check-lightning.py",
    "tools/check-lightning-training.py",
    "tools/check-file-preview.mjs",
    "src/labmoor/workbench/static/filepreview.js",
    "src/labmoor/controller/lightning_csv.py",
    "src/labmoor/controller/file_preview.py",
    "tools/offline-manual.py",
    "tools/check-manual.mjs",
    "tools/controller-releases.mjs",
    "tools/check-race-mcp.py",
    "tools/check-race-observer.mjs",
    "tools/check-codex.py",
    "src/labmoor/agent/controller.py",
    "src/labmoor/agent/race_observer.py",
    "src/labmoor/controller/race_observer.py",
    "src/labmoor/controller/permits.py",
    "src/labmoor/workbench/static/planner.js",
    "tools/check-transfer-review.py",
    "tools/check-transfer-review.mjs",
    "tests/transfer_view_fixture.py",
    "src/labmoor/research/object_health.py",
    "src/labmoor/research/sync_batch.py",
    "src/labmoor/workbench/static/library.js",
    "tools/check-racing.py",
    "tools/check-race-switch.py",
    "tools/check-racing.mjs",
    "src/labmoor/controller/race_rules.py",
    "src/labmoor/controller/race_history.py",
    "src/labmoor/controller/racing.py",
    "src/labmoor/workbench/static/racing.js",
    "tools/check-cohort.py",
    "tools/check-cohort.mjs",
    "src/labmoor/controller/cohort.py",
    "src/labmoor/controller/cohort_view.py",
    "src/labmoor/workbench/static/cohort.js",
    "tools/check-browser-return.mjs",
    "tests/browser_return_fixture.py",
    "src/labmoor/workbench/static/browser.js",
    "src/labmoor/workbench/static/returnkey.js",
    "tools/check-recovery.mjs",
    "tools/check-recovery-scale.py",
    "src/labmoor/research/recovery.py",
    "src/labmoor/workbench/static/recovery.js",
    "tools/check-watch-mcp.py",
    "tools/check-plan-watch.mjs",
    "src/labmoor/agent/watch.py",
    "src/labmoor/controller/plan_watch.py",
    "src/labmoor/workbench/static/watch.js",
    "tools/check-screening.mjs",
    "tools/check-trainer-history.py",
    "src/labmoor/controller/screening.py",
    "src/labmoor/controller/trainer_cli.py",
    "src/labmoor/controller/trainer_history.py",
    "src/labmoor/workbench/static/screening.js",
}
WINDOWS = r"""@echo off
setlocal DisableDelayedExpansion
cd /d "%~dp0"
if errorlevel 1 goto failed
py -3 -I -B -X utf8 install-local.py --wheel "WHEEL" --sha256 SHA256 ^
  --app App --home Controller --local-cpu --initialize
if errorlevel 1 goto failed
echo Open App\Open-LabMoor.cmd to start LabMoor.
pause
exit /b 0
:failed
echo Installation stopped. Use a new private folder and Python 3.11 or newer.
pause
exit /b 1
"""


def verify(ok, label):
    if not ok:
        raise SystemExit("Candidate check failed: " + label)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def git(*argv):
    return subprocess.check_output(["git", "-C", str(ROOT), *argv], stderr=subprocess.DEVNULL)


def safe(name, data):
    path = PurePosixPath(name)
    verify(
        not path.is_absolute()
        and not {"..", ".", ".ssh", ".git", ".venv", "__pycache__"}.intersection(path.parts)
        and path.as_posix() == name
        and "\\" not in name
        and ":" not in name
        and not name.lower().endswith(
            (
                ".pem",
                ".key",
                ".sqlite",
                ".sqlite3",
                ".db",
                ".pyc",
                ".local.json",
                ".local.toml",
                ".env",
                ".log",
                ".pth",
                ".pt",
            )
        )
        and not re.search(r"/(?:id_rsa|id_ed25519|auth\.json|known_hosts)$", name.lower()),
        "member name",
    )
    private = str(Path.home())
    verify(
        not any(marker in data for marker in MARKERS)
        and not re.search(
            rb"(?:ghp_[a-zA-Z0-9]{36}|github_pat_[A-Za-z0-9_]{70,}|"
            rb"#pair=[0-9a-f]{64})",
            data,
        )
        and all(
            part.encode() not in data
            for part in (private, private.replace("\\", "/"))
            if len(part) > 5
        ),
        "private content",
    )


def inspect_wheel(source, wheel, version):
    prefix = f"labmoor-{version}.dist-info/"
    with zipfile.ZipFile(wheel) as archive:
        names = archive.namelist()
        verify(len(set(n.casefold() for n in names)) == len(names), "duplicate member")
        for info in archive.infolist():
            verify(not info.is_dir() and info.file_size <= 8 * 1024**2, "unexpected wheel member")
            verify(
                info.filename.startswith(
                    ("labmoor/", prefix, f"labmoor-{version}.data/data/share/labmoor/research/")
                ),
                "unknown wheel payload",
            )
            safe(info.filename, archive.read(info))
        record = prefix + "RECORD"
        rows = list(csv.reader(io.StringIO(archive.read(record).decode())))
        verify(len(rows) == len(names) and {r[0] for r in rows} == set(names), "wheel inventory")
        for name, check, size in rows:
            if name == record:
                verify(not check and not size, "RECORD self-reference")
                continue
            data = archive.read(name)
            expected = base64.urlsafe_b64encode(hashlib.sha256(data).digest()).rstrip(b"=").decode()
            verify(check == "sha256=" + expected and size == str(len(data)), "wheel integrity")
        meta = BytesParser().parsebytes(archive.read(prefix + "METADATA"))
        verify(
            meta["Name"] == "labmoor"
            and meta["Version"] == version
            and meta["Requires-Python"] == ">=3.11",
            "package metadata",
        )
        verify(
            all("extra ==" in req and "dev" in req for req in meta.get_all("Requires-Dist", [])),
            "unknown dependency",
        )
        installed = {}
        for file in (source / "src" / "labmoor").rglob("*"):
            if file.is_file() and file.suffix in (".py", ".js", ".css", ".html", ".svg", ".txt"):
                name = file.relative_to(source / "src").as_posix()
                verify(name in names and file.read_bytes() == archive.read(name), "source parity")
                installed[name.removeprefix("labmoor/")] = sha(file.read_bytes())
        verify(
            set("labmoor/" + name for name in installed)
            == {n for n in names if n.startswith("labmoor/")},
            "extra package file",
        )
        return dict(
            build=sha(json.dumps(installed, sort_keys=True, separators=(",", ":")).encode()),
            training=installed["controller/training.py"],
            wheel_files=len(names),
        )


def sdist_inventory(
    source: Path, archive: tarfile.TarFile, version: str
) -> dict[str, tuple[bytes, int, str]]:
    """Check payloads before rewriting, including the backend's generated files."""
    root = f"labmoor-{version}"
    seen = set()
    inventory = {}
    for member in archive:
        verify(
            member.type in (tarfile.REGTYPE, tarfile.AREGTYPE, tarfile.DIRTYPE)
            and member.sparse is None,
            "sdist special file",
        )
        verify(
            (member.isdir() and member.name == root) or member.name.startswith(root + "/"),
            "sdist root",
        )
        key = member.name.casefold()
        verify(
            key not in seen and 0 <= member.size <= (0 if member.isdir() else 8 * 1024**2),
            "sdist inventory",
        )
        seen.add(key)
        data = b"" if member.isdir() else archive.extractfile(member).read()
        safe(member.name, data)
        inventory[member.name] = (member.type, member.mode, sha(data))
        if member.isfile():
            name = member.name.split("/", 1)[1]
            path = source / name
            generated = name in {"PKG-INFO", "setup.cfg"} or name.startswith(
                "src/labmoor.egg-info/"
            )
            verify(generated or (path.is_file() and path.read_bytes() == data), "sdist parity")
    return inventory


def reproducible_sdist(
    source: Path, original: Path, package: Path, version: str, timestamp: int
) -> int:
    """Remove backend clock and owner data without extracting the archive to disk."""
    with tarfile.open(original, "r:gz") as archive:
        expected = sdist_inventory(source, archive, version)
        files = {
            name.split("/", 1)[1].casefold()
            for name, (kind, _, _) in expected.items()
            if kind != tarfile.DIRTYPE
        }
        verify(REQUIRED_SDIST <= files, "sdist incomplete")
        with (
            package.open("xb") as stream,
            gzip.GzipFile(
                filename="", mode="wb", fileobj=stream, mtime=timestamp, compresslevel=9
            ) as compressed,
            tarfile.open(fileobj=compressed, mode="w", format=tarfile.PAX_FORMAT) as target,
        ):
            for item in sorted(archive.getmembers(), key=lambda m: PurePosixPath(m.name).parts):
                # Rebuild headers so PAX overrides (including fractional mtime) cannot leak.
                info = tarfile.TarInfo(item.name)
                info.type, info.mode, info.size = item.type, item.mode, item.size
                info.mtime = timestamp
                target.addfile(info, archive.extractfile(item) if item.isfile() else None)
    with tarfile.open(package, "r:gz") as archive:
        verify(sdist_inventory(source, archive, version) == expected, "sdist rewrite")
    return len(files)


def export(commit, folder):
    with zipfile.ZipFile(io.BytesIO(git("archive", "--format=zip", commit))) as archive:
        for info in archive.infolist():
            if info.is_dir():
                continue
            path = PurePosixPath(info.filename)
            verify(
                not path.is_absolute()
                and ".." not in path.parts
                and "\\" not in info.filename
                and ":" not in info.filename
                and (info.external_attr >> 28) != 10,
                "source member",
            )
            dest = folder / path
            dest.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            with dest.open("xb") as stream:
                stream.write(archive.read(info))


def offline_links(data: bytes, paths: tuple[str, ...]) -> bytes:
    """Adapt this project's relative Markdown links to the flat offline kit."""

    def local(match: re.Match[str]) -> str:
        title, reference = match.groups()
        filename, fragment, anchor = reference.partition("#")
        origin = filename[3:] if filename.startswith("../") else "docs/" + filename
        if origin in paths:
            return f"[{title}]({PurePosixPath(origin).name}{fragment}{anchor})"
        # Preserve the source location without suggesting the file is installed.
        return f"{title}（源码仓库 `{origin}`）"

    result = []
    fenced = False
    for line in data.decode("utf-8").splitlines(keepends=True):
        if line.lstrip().startswith("```"):
            fenced = not fenced
        elif not fenced:
            line = re.sub(r"\[([^\[\]\n]+)\]\(([^()\s]+)\)", local, line)
        result.append(line)
    verify(not fenced, "unclosed guide example")
    return "".join(result).encode("utf-8")


def offline_kit(output, version, timestamp, items):
    """Package flat files with source-controlled times and independently check each byte."""
    kit = output / f"LabMoor-{version}-offline.zip"
    expected = {}
    for file in items:
        data = file.read_bytes()
        safe(file.name, data)
        verify(
            file.name.casefold() != "sha256sums"
            and file.name.casefold() not in {n.casefold() for n in expected},
            "kit collision",
        )
        expected[file.name] = data
    expected["SHA256SUMS"] = "".join(
        f"{sha(data)}  {name}\n" for name, data in expected.items()
    ).encode()
    stamp = datetime.fromtimestamp(int(timestamp), UTC).timetuple()[:6]
    with zipfile.ZipFile(kit, "x") as archive:
        for name, data in expected.items():
            info = zipfile.ZipInfo(name, date_time=stamp)
            info.create_system = 3
            info.external_attr = 0o100600 << 16
            archive.writestr(info, data, compress_type=zipfile.ZIP_DEFLATED)
    with zipfile.ZipFile(kit) as archive:
        verify(archive.namelist() == list(expected), "kit inventory")
        for name, data in expected.items():
            verify(archive.read(name) == data, "kit content")
    return kit


def build(commit, dest):
    verify(not dest.exists() and not os.path.lexists(dest), "destination exists")
    verify(re.fullmatch("[a-f0-9]{40}", commit), "expected full local commit")
    with tempfile.TemporaryDirectory(prefix="labmoor-build-") as temporary:
        src = Path(temporary) / "source"
        export(commit, src)
        project = tomllib.loads((src / "pyproject.toml").read_text(encoding="utf8"))["project"]
        version = project["version"]
        verify(re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+\.dev[0-9]+", version), "candidate version")
        timestamp = git("show", "-s", "--format=%ct", commit).decode().strip()
        output = Path(temporary) / "packages"
        env = {
            k: v
            for k, v in os.environ.items()
            if k.upper()
            in {
                "PATH",
                "SYSTEMROOT",
                "WINDIR",
                "SYSTEMDRIVE",
                "COMSPEC",
                "LANG",
                "LC_ALL",
                "TMP",
                "TEMP",
                "TMPDIR",
                "USERPROFILE",
                "HOME",
                "LOCALAPPDATA",
                "APPDATA",
            }
        }
        env.update(SOURCE_DATE_EPOCH=timestamp, PIP_NO_INDEX="1", PIP_CONFIG_FILE=os.devnull)
        result = subprocess.run(
            [sys.executable, "-I", "-B", "-m", "build", "--no-isolation", "--outdir", str(output)],
            cwd=src,
            env=env,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            timeout=180,
        )
        verify(result.returncode == 0, "offline build (requires build, setuptools and wheel)")
        wheel = output / f"labmoor-{version}-py3-none-any.whl"
        package = Path(temporary) / f"labmoor-{version}.tar.gz"
        files = [wheel, package]
        components = inspect_wheel(src, wheel, version)
        sdist_files = reproducible_sdist(
            src, output / package.name, package, version, int(timestamp)
        )
        report = dict(
            format="labmoor-build-1",
            commit=commit,
            version=version,
            python=sys.version.split()[0],
            tools={n: metadata.version(n) for n in ("build", "setuptools", "wheel")},
            components=components,
            sdist_files=sdist_files,
            wheel_sha256=sha(wheel.read_bytes()),
            sdist_sha256=sha(package.read_bytes()),
        )
        manifest = output / "build.json"
        manifest.write_bytes((json.dumps(report, indent=2, sort_keys=True) + "\n").encode())
        cmd = output / "Install-LabMoor.cmd"
        cmd.write_bytes(
            WINDOWS.replace("WHEEL", wheel.name)
            .replace("SHA256", report["wheel_sha256"])
            .replace("\n", "\r\n")
            .encode("ascii")
        )
        guide = output / "START-HERE.html"
        template = (src / "tools" / "candidate-start.html").read_text(encoding="utf-8")
        for key, value in (
            ("VERSION_TEXT", version),
            ("COMMIT_TEXT", commit),
            ("BUILD_TEXT", report["components"]["build"]),
            ("WHEEL_TEXT", report["wheel_sha256"]),
        ):
            verify(template.count(key) == 1, "guide placeholders")
            template = template.replace(key, value)
        guide.write_bytes(template.encode("utf-8"))
        support = [manifest, cmd, guide]
        paths = ("tools/install-local.py", *OFFLINE_GUIDES, *OFFLINE_SAMPLES)
        for path in paths:
            data = (src / path).read_bytes()
            safe(path, data)
            if path.endswith(".md"):
                data = offline_links(data, paths)
            target = output / Path(path).name
            target.write_bytes(data)
            support.append(target)
        guides = [src / path for path in paths if path.endswith(".md")]
        samples = [src / path for path in paths if path.startswith("examples/")]
        manual = output / "Manual.html"
        render = runpy.run_path(str(src / "tools" / "offline-manual.py"))["render"]
        manual.write_bytes(render(guides, samples))
        verify(
            all(
                template.count(f'href="Manual.html#chapter-{path.name.split("-")[0]}"') == 1
                for path in guides
            ),
            "manual navigation",
        )
        support.append(manual)
        kit = offline_kit(output, version, timestamp, [wheel, *support])
        files.extend([*support, kit])
        checks = output / "SHA256SUMS"
        checks.write_bytes("".join(f"{sha(p.read_bytes())}  {p.name}\n" for p in files).encode())
        dest.mkdir(mode=0o700, parents=True, exist_ok=False)
        for file in [*files, checks]:
            shutil.copyfile(file, dest / file.name)
            verify(
                sha((dest / file.name).read_bytes()) == sha(file.read_bytes()), "copy verification"
            )
        print(json.dumps(report, sort_keys=True))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--commit", required=True, help="full SHA of reviewed local commit")
    parser.add_argument("--dest", required=True, type=Path, help="new local output directory")
    args = parser.parse_args()
    verify(sys.flags.isolated and __debug__, "use python -I without optimization")
    build(args.commit, args.dest)
