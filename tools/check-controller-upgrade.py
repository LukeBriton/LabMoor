"""Exercise an installed dev7 and a checkout or installed successor, entirely offline.

Run with an isolated Python containing pip. Each invocation creates its own temporary
applications and controllers. Wheel digests must have been reviewed independently.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import traceback
from contextlib import contextmanager
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OLD_PIN = "f5d839dac04642d8e3d8eedc145e8ba685d51ec59c277578327b683ae4851d9c"
SOURCE = (
    "import sys;sys.path.insert(0,sys.argv.pop(1));from labmoor.cli import main;sys.exit(main())"
)
PYTHON = [sys.executable, "-I", "-B", "-X", "utf8"]


def run(base, args, timeout=45):
    env = {
        k: os.environ[k]
        for k in ("SystemRoot", "WINDIR", "SYSTEMDRIVE", "COMSPEC", "PATHEXT", "PROGRAMFILES")
        if k in os.environ
    }
    env.update(
        HOME=str(base),
        USERPROFILE=str(base),
        APPDATA=str(base),
        LOCALAPPDATA=str(base),
        TMP=str(base),
        TEMP=str(base),
        TMPDIR=str(base),
        LC_ALL="C.UTF-8",
        PATH=os.pathsep.join([str(Path(sys.executable).parent), os.defpath]),
        PIP_NO_INDEX="1",
        PIP_CONFIG_FILE=os.devnull,
    )
    return subprocess.run(
        list(map(str, args)),
        capture_output=True,
        cwd=base,
        env=env,
        timeout=timeout,
        stdin=subprocess.DEVNULL,
    )


def install(base, wheel, pin, app, home, *, tag=None):
    assert wheel and re.fullmatch("[0-9a-f]{64}", pin)
    bind = ["--initialize"] if tag is None else ["--expect-controller", tag]
    result = run(
        base,
        [
            *PYTHON,
            ROOT / "tools" / "install-local.py",
            "--wheel",
            wheel.absolute(),
            "--sha256",
            pin,
            "--app",
            app,
            "--home",
            home,
            "--local-cpu",
            *bind,
        ],
        timeout=200,
    )
    assert not result.returncode
    exe = app / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    return [exe, "-I", "-B", "-X", "utf8", "-m", "labmoor"]


def cli(program, root, *args, refused=None):
    result = run(root.parent, [*program, "controller", "--home", root, *args])
    reply = json.loads(result.stdout)
    if refused is None:
        assert not result.returncode and reply["ok"]
    else:
        assert result.returncode and not reply["ok"] and reply["error"]["code"] in refused
    return reply


@contextmanager
def online(program, home):
    assert cli(program, home, "start")["service"] == "ONLINE"
    try:
        yield
    finally:
        assert cli(program, home, "stop")["service"] == "STOPPED"


def plan(program, root, project, seed):
    result = cli(
        program,
        root,
        "draft",
        "--project",
        project,
        "--seeds",
        seed,
        "--rates",
        60,
        "--epochs",
        3,
    )["plan"]
    args = ["--plan", result["id"], "--digest", result["digest"]]
    assert cli(program, root, "approve", *args)["plan"]["state"] == "APPROVED"
    return args


def task(program, home, key):
    deadline = time.monotonic() + 25
    while time.monotonic() < deadline:
        detail = cli(program, home, "task", "--task", key)
        if detail["task"]["state"] == "SUCCEEDED":
            assert len(detail["points"]) == 3 and detail["checkpoint"]
            return detail
        assert detail["task"]["state"] in ("RUNNING", "QUEUED")
        time.sleep(0.1)
    raise TimeoutError


def fingerprints(home):
    return {
        f.relative_to(home): hashlib.sha256(f.read_bytes()).digest()
        for f in home.rglob("*")
        if f.is_file()
    }


def check(base, args):
    old, target = base / "原控制器", base / "恢复 & 数据"
    archive = base / "离线归档.lmb"
    old_app = base / "dev7 app"
    previous = install(base, args.dev7_wheel, OLD_PIN, old_app, old)
    if args.candidate_wheel:
        current = install(
            base,
            args.candidate_wheel,
            args.candidate_sha256,
            base / "新 app",
            base / "fresh",
        )
    else:
        current = [*PYTHON, "-c", SOURCE, ROOT / "src"]
    before = cli(previous, old, "capabilities")["capabilities"]
    after = cli(current, target, "capabilities")["capabilities"]
    assert before["schema"] == 8001 and before["version"] == "0.1.0.dev7"
    assert after["schema"] == 8002 and not after["automatic_migration"]
    assert before["build"] != after["build"] and not target.exists()
    with online(previous, old):
        key = cli(previous, old, "register", "--name", "历史实验")["project"]["id"]
        first = plan(previous, old, key, 1)
        done = cli(previous, old, "enqueue", *first)["tasks"][0]
        saved = task(previous, old, done["id"])
        assert cli(previous, old, "pause")["mode"] == "PAUSED"
        consumed = plan(previous, old, key, 2)
        pending = cli(previous, old, "enqueue", *consumed)["tasks"][0]
        held = plan(previous, old, key, 3)
        grant = cli(
            previous, old, "grant", "--project", key, "--role", "execute", "--seconds", 600
        )["grant"]
        cli(current, old, "backup", "--output", archive, refused={"CONTROLLER_BUSY"})
        assert not archive.exists()
    original = fingerprints(old)
    cli(current, old, "start", refused={"INCOMPATIBLE"})
    summary = cli(current, old, "backup", "--output", archive)
    assert summary["schema"] == 8001 and summary["counts"]["queued"] == 1
    assert summary["counts"]["consumed"] == 2
    with archive.open("rb") as stream:
        pin = hashlib.file_digest(stream, "sha256").hexdigest()
    assert pin == summary["sha256"]
    source = ["--file", archive, "--sha256", pin]
    cli(current, target, "verify-backup", *source[:-1], "0" * 64, refused={"BACKUP_DIGEST"})
    assert cli(current, target, "verify-backup", *source) == summary
    rehearsal = cli(current, target, "restore", *source, "--dry-run")
    assert not target.exists() and rehearsal["dry_run"] and not rehearsal["restored"]
    cli(current, old, "restore", *source, refused={"ROOT_EXISTS"})
    restored = cli(current, target, "restore", *source)
    assert restored["counts"] == rehearsal["counts"] and restored["restored"]
    assert restored["source_schema"] == 8001 and restored["schema"] == 8002
    assert restored["source_controller_tag"] == summary["controller_tag"]
    assert restored["controller_tag"] != summary["controller_tag"]
    assert restored["blocked"] == restored["reset_approvals"] == restored["revoked"] == 1
    assert not (target / "runtime.json").exists()
    assert [p.name for p in (target / "credentials").iterdir()] == ["operator.key"]
    assert cli(current, target, "status")["mode"] == "PAUSED"
    cli(previous, target, "start", refused={"INCOMPATIBLE"})
    cli(current, target, "restore", *source, refused={"ROOT_EXISTS"})
    if args.candidate_wheel:
        # Verify the actual launcher binding against the restored identity.
        current = install(
            base,
            args.candidate_wheel,
            args.candidate_sha256,
            base / "恢复 app",
            target,
            tag=restored["controller_tag"],
        )
    with online(current, target):
        assert cli(current, target, "health")["mode"] == "PAUSED"
        rechecked = task(current, target, done["id"])
        for field in ("task", "points", "checkpoint"):
            assert saved[field] == rechecked[field]
        assert not rechecked["can_continue"]
        assert rechecked["continuation_reason"] == "RUNTIME_UNVERIFIED"
        waiting = cli(current, target, "task", "--task", pending["id"])["task"]
        assert waiting["state"] == "BLOCKED" and waiting["reason"] == "RESTORED_REVIEW_REQUIRED"
        for field in ("run", "attempt", "plan"):
            assert waiting[field] == pending[field]
        grants = cli(current, target, "grants")["grants"]
        assert len(grants) == 1 and grants[0]["id"] == grant["id"] and grants[0]["revoked"]
        plans = {p["id"]: p for p in cli(current, target, "plans")["items"]}
        assert plans[held[1]]["state"] == "DRAFT" and plans[held[1]]["expires"] is None
        cli(current, target, "enqueue", *consumed, refused={"ALREADY_CONSUMED"})
        cli(current, target, "approve", *held, refused={"RUNTIME_UNVERIFIED"})
        assert cli(current, target, "resume")["mode"] == "RUNNING"
        fresh = cli(current, target, "register", "--name", "新实验")["project"]["id"]
        review = plan(current, target, fresh, 4)
        new = cli(current, target, "enqueue", *review)["tasks"][0]
        task(current, target, new["id"])
        counts = cli(current, target, "health")["counts"]
        assert counts["BLOCKED"] == 1 and counts["SUCCEEDED"] == 2 and counts["QUEUED"] == 0
    assert fingerprints(old) == original and cli(previous, old, "status")["service"] == "STOPPED"
    assert fingerprints(old) == original
    print(
        "Installed dev7 (8001) to",
        "installed" if args.candidate_wheel else "checkout",
        after["version"],
        "(8002)",
    )
    print("Both direct starts refused, source unchanged, rehearsal clean, paused restore")
    print("Two decisions preserved, one blocked, one reset, one revoked")
    print("Three original points and checkpoint matched, one separately reviewed fresh run")


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--dev7-wheel", type=Path, required=True)
    parser.add_argument("--candidate-wheel", type=Path)
    parser.add_argument("--candidate-sha256")
    args = parser.parse_args()
    assert sys.flags.isolated and bool(args.candidate_wheel) == bool(args.candidate_sha256)
    with tempfile.TemporaryDirectory(prefix="lm-update-") as directory:
        check(Path(directory).resolve(), args)


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Run without optimization")
    try:
        main()
    except Exception as error:
        lines = [
            frame.lineno
            for frame in traceback.extract_tb(error.__traceback__)
            if Path(frame.filename).name == Path(__file__).name
        ]
        print("Controller upgrade check failed", type(error).__name__, lines)
        raise SystemExit(1) from None
