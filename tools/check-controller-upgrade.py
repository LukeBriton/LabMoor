"""Exercise installed dev7 and/or dev8 history against a checkout or wheel, entirely offline.

Run with an isolated Python containing pip. Each invocation creates its own temporary
applications and controllers. Wheel digests must have been reviewed independently.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import traceback
from contextlib import contextmanager
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OLD_PIN = "f5d839dac04642d8e3d8eedc145e8ba685d51ec59c277578327b683ae4851d9c"
DEV8_PIN = "b4d57648ed6f7cb33a7e55cfa1c3bb66d86a9b9969018d2f37415345d993bddd"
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
    assert hashlib.sha256(wheel.read_bytes()).hexdigest() == pin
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
    result = run(
        root.parent,
        [*program, "controller", "--home", root, *args],
        timeout=150 if args[0] == "stop" else 45,
    )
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
    return approve(program, root, result)


def approve(program, root, result):
    assert result["state"] == "DRAFT"
    args = ["--plan", result["id"], "--digest", result["digest"]]
    assert cli(program, root, "approve", *args)["plan"]["state"] == "APPROVED"
    return args


def task(program, home, key, epochs=3):
    deadline = time.monotonic() + 25
    while time.monotonic() < deadline:
        detail = cli(program, home, "task", "--task", key)
        if detail["task"]["state"] == "SUCCEEDED":
            assert len(detail["points"]) == epochs and detail["checkpoint"]
            assert detail["task"]["epoch"] == detail["task"]["epochs"] == epochs
            assert [point["epoch"] for point in detail["points"]] == list(range(1, epochs + 1))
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


def continuation(program, home, parent, epochs):
    old = parent["task"]
    draft = cli(
        program,
        home,
        "continuation",
        "--task",
        old["id"],
        "--epochs",
        epochs,
    )["plan"]
    assert draft["continuation"]["checkpoint"] == parent["checkpoint"]
    assert draft["continuation"]["task"] == old["id"]
    args = approve(program, home, draft)
    child = cli(program, home, "enqueue", *args)["tasks"][0]
    assert all(old[k] != child[k] for k in ("id", "run", "attempt", "plan"))
    assert child["continuation"] == draft["continuation"]
    result = task(program, home, child["id"], epochs)
    assert result["points"][: old["epoch"]] == parent["points"]
    assert result["checkpoint"] != parent["checkpoint"]
    return result


def report(program, home, detail, original=None):
    """Export only from verified history, including the original writer identity."""
    key = detail["task"]["id"]
    summary = (
        cli(program, home, "report-save", "--tasks", key)["report"]
        if original is None
        else original["summary"]
    )
    flag = ["--report", summary["id"]]
    saved = cli(program, home, "report", *flag)
    assert saved["report"] == summary and summary["rows"] == len(detail["points"])
    assert len(saved["tasks"]) == 1 and saved["tasks"][0]["id"] == key
    assert saved["tasks"][0]["checkpoint"] == detail["checkpoint"]
    assert saved["tasks"][0]["continuation"] == detail["task"].get("continuation")
    series = cli(program, home, "report-series", *flag, "--task", key)
    assert series["points"] == detail["points"] and series["next"] is None
    directory = home / "reports" / summary["sha256"]
    assert not directory.exists()
    exported = cli(program, home, "report-export", *flag)
    assert exported["report"] == summary and exported["directory"] == "reports/" + directory.name
    payload = {"summary": summary, "saved": saved, "exported": exported}
    for name, filename in (("json", "report.json"), ("csv", "measurements.csv")):
        metadata = exported[name]
        assert metadata["file"] == filename
        data = (directory / filename).read_bytes()
        assert (
            len(data) == metadata["bytes"]
            and hashlib.sha256(data).hexdigest() == metadata["sha256"]
        )
        assert metadata["sha256"] == summary["sha256" if name == "json" else "csv_sha256"]
        payload[name] = data
    if original is not None:
        assert payload == original
    return payload


def migrate(current, previous, old, target, archive, versions, decisions):
    """Check independent verification and both refusal directions without editing either root."""
    before, after = versions
    original = fingerprints(old)
    changing = before != after
    if changing:
        cli(current, old, "start", refused={"INCOMPATIBLE"})
        if after == 8003:
            status = cli(current, old, "doctor")
            assert status["status"]["service"] == "OFFLINE_ONLY"
            assert status["ledger"]["schema"] == before
    summary = cli(current, old, "backup", "--output", archive)
    assert summary["schema"] == before and summary["counts"]["queued"] == 1
    assert summary["counts"]["consumed"] == decisions
    assert summary["counts"]["reports"] == int(before >= 8002)
    with archive.open("rb") as stream:
        pin = hashlib.file_digest(stream, "sha256").hexdigest()
    assert pin == summary["sha256"]
    source = ["--file", archive, "--sha256", pin]
    cli(current, target, "verify-backup", *source[:-1], "0" * 64, refused={"BACKUP_DIGEST"})
    assert cli(current, target, "verify-backup", *source) == summary
    siblings = set(target.parent.iterdir())
    rehearsal = cli(current, target, "restore", *source, "--dry-run")
    assert not target.exists() and rehearsal["dry_run"] and not rehearsal["restored"]
    assert rehearsal["controller"] is None and set(target.parent.iterdir()) == siblings
    cli(current, old, "restore", *source, refused={"ROOT_EXISTS"})
    restored = cli(current, target, "restore", *source)
    assert restored["counts"] == rehearsal["counts"] and restored["restored"]
    assert restored["source_schema"] == before and restored["schema"] == after
    assert restored["source_controller_tag"] == summary["controller_tag"]
    assert restored["controller_tag"] != summary["controller_tag"]
    assert restored["blocked"] == 1
    assert restored["reset_approvals"] == restored["revoked"] == int(changing)
    assert all(restored["counts"][k] == 0 for k in ("queued", "approved", "shared"))
    for key in ("points", "tasks", "projects", "plans", "reports", "consumed", "grants"):
        assert restored["counts"][key] == summary["counts"][key]
    assert not (target / "runtime.json").exists() and not (target / "reports").exists()
    assert [p.name for p in (target / "credentials").iterdir()] == ["operator.key"]
    assert cli(current, target, "status")["mode"] == "PAUSED"
    pristine = fingerprints(target)
    cli(previous, target, "start", refused={"INCOMPATIBLE"})
    for extra in ([], ["--dry-run"]):
        cli(current, target, "restore", *source, *extra, refused={"ROOT_EXISTS"})
    assert fingerprints(target) == pristine and fingerprints(old) == original
    return restored


def unchanged(program, home, history, version):
    for record in history:
        item = record["task"]
        actual = task(program, home, item["id"], item["epochs"])
        expected = dict(item)
        if version >= 8003 and "dispatch" not in expected:
            expected["dispatch"] = dict(
                priority=item["priority"], held=False, revision=0, changed=None, status="TERMINAL"
            )
        assert actual["task"] == expected
        for field in ("points", "checkpoint"):
            assert record[field] == actual[field]


def blocked(program, home, prior):
    item = cli(program, home, "task", "--task", prior["id"])["task"]
    assert item["state"] == "BLOCKED" and item["reason"] == "RESTORED_REVIEW_REQUIRED"
    for key in ("id", "run", "attempt", "plan", "priority", "after"):
        assert item[key] == prior[key]
    return item


def schedule(program, home, key, revision, priority, *, hold):
    args = [
        "schedule",
        "--task",
        key,
        "--revision",
        revision,
        "--priority",
        priority,
        "--hold" if hold else "--release",
    ]
    result = cli(program, home, *args)
    choice = result["task"]["dispatch"]
    assert choice["status"] == ("HELD" if hold else "PAUSED")
    assert choice["held"] == hold and choice["priority"] == priority
    assert choice["changed"] and choice["revision"] == revision + 1
    replay = [*args, "--request", result["request"]]
    assert cli(program, home, *replay) == result
    return result["task"], replay


def schedule_events(program, home):
    items = []
    after = 0
    for _ in range(8):
        page = cli(program, home, "events", "--after", after, "--limit", 50)
        items.extend(row for row in page["items"] if row["kind"] == "SCHEDULE")
        if not page["more"]:
            return items
        assert page["next"] > after
        after = page["next"]
    raise AssertionError("Unexpected fixture event volume")


def source_snapshot(base):
    """Keep running services on the same implementation even during parallel development."""
    checkout = base / "source"
    source = ROOT / "src"
    for path in (source / "labmoor").rglob("*"):
        if path.suffix in {".py", ".js", ".css", ".svg", ".html", ".txt"} and path.is_file():
            target = checkout / path.relative_to(source)
            target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            shutil.copyfile(path, target)
    return [*PYTHON, "-c", SOURCE, checkout]


def check(base, args, old_version):
    old, target = base / "原控制器", base / "恢复 & 数据"
    archive = base / "离线归档.lmb"
    dev8 = old_version == 8002
    pin = DEV8_PIN if dev8 else OLD_PIN
    wheel = args.dev8_wheel if dev8 else args.dev7_wheel
    print("Preparing isolated applications for source schema", old_version, flush=True)
    previous = install(base, wheel, pin, base / "原 app", old)
    if args.candidate_wheel:
        current = install(
            base,
            args.candidate_wheel,
            args.candidate_sha256,
            base / "新 app",
            base / "fresh",
        )
    else:
        current = source_snapshot(base)
    before = cli(previous, old, "capabilities")["capabilities"]
    after = cli(current, target, "capabilities")["capabilities"]
    assert before["schema"] == old_version
    assert before["version"] == ("0.1.0.dev8" if dev8 else "0.1.0.dev7")
    # Retain the original dev7 -> pinned dev8 check when the old successor is requested.
    legacy_pair = not dev8 and args.candidate_sha256 == DEV8_PIN
    version = 8002 if legacy_pair else 8003
    assert after["schema"] == version and not after["automatic_migration"]
    assert before["build"] != after["build"] and not target.exists()
    if version == 8003:
        assert after["offline_backup_schemas"] == [8001, 8002, 8003]
    if dev8:
        assert before["source"] == after["source"]
    print("Recording decisions on installed", before["version"], flush=True)
    evidence = None
    with online(previous, old):
        key = cli(previous, old, "register", "--name", "历史实验")["project"]["id"]
        first = plan(previous, old, key, 1)
        done = cli(previous, old, "enqueue", *first)["tasks"][0]
        saved = task(previous, old, done["id"])
        history = [saved]
        if dev8:
            child = continuation(previous, old, saved, 5)
            history.append(child)
            evidence = report(previous, old, child)
            assert "LEGACY_EVIDENCE" not in evidence["summary"]["warnings"]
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
    print("Checking offline migration and reviewed new run on", after["version"], flush=True)
    restored = migrate(
        current, previous, old, target, archive, (old_version, version), len(history) + 1
    )
    if args.candidate_wheel:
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
        unchanged(current, target, history, version)
        blocked(current, target, pending)
        grants = cli(current, target, "grants")["grants"]
        assert len(grants) == 1 and grants[0]["id"] == grant["id"] and grants[0]["revoked"]
        plans = {p["id"]: p for p in cli(current, target, "plans")["items"]}
        assert plans[held[1]]["state"] == "DRAFT" and plans[held[1]]["expires"] is None
        cli(current, target, "enqueue", *consumed, refused={"ALREADY_CONSUMED"})
        if dev8:
            report(current, target, child, evidence)
            cli(current, target, "enqueue", *held, refused={"APPROVAL_REQUIRED"})
        else:
            rechecked = task(current, target, done["id"])
            assert not rechecked["can_continue"]
            assert rechecked["continuation_reason"] == "RUNTIME_UNVERIFIED"
            cli(current, target, "approve", *held, refused={"RUNTIME_UNVERIFIED"})
            cli(
                current,
                target,
                "continuation",
                "--task",
                done["id"],
                "--epochs",
                5,
                refused={"RUNTIME_UNVERIFIED"},
            )
            evidence = report(current, target, saved)
            assert "LEGACY_EVIDENCE" in evidence["summary"]["warnings"]
        fresh = cli(current, target, "register", "--name", "新实验")["project"]["id"]
        review = plan(current, target, fresh, 4)
        new = cli(current, target, "enqueue", *review)["tasks"][0]
        if version == 8003:
            schedule(current, target, new["id"], 0, 8, hold=True)
            released, _ = schedule(current, target, new["id"], 1, 7, hold=False)
        assert cli(current, target, "resume")["mode"] == "RUNNING"
        complete = task(current, target, new["id"])
        if version == 8003:
            assert complete["task"]["dispatch"] == dict(released["dispatch"], status="TERMINAL")
        history.append(complete)
        if dev8:
            history.append(continuation(current, target, child, 7))
        counts = cli(current, target, "health")["counts"]
        assert counts["BLOCKED"] == 1 and counts["SUCCEEDED"] == len(history)
        assert counts["QUEUED"] == 0
        if version == 8003:
            assert cli(current, target, "pause")["mode"] == "PAUSED"
            review = plan(current, target, fresh, 5)
            waiting = cli(current, target, "enqueue", *review)["tasks"][0]
            waiting, replay = schedule(current, target, waiting["id"], 0, 9, hold=True)
            choices = schedule_events(current, target)
            assert [c["state"] for c in choices] == ["HELD", "RELEASED", "HELD"]
            assert cli(current, target, "health")["queue"]["held"] == 1
    if version == 8003:
        print("Checking second recovery, schedule history and exact report files", flush=True)
        copy = base / "再次恢复"
        published = fingerprints(target)
        second = migrate(
            current, previous, target, copy, base / "第二份.lmb", (8003, 8003), len(history) + 2
        )
        assert second["source_controller_tag"] == restored["controller_tag"]
        with online(current, copy):
            status = cli(current, copy, "health")
            assert status["mode"] == "PAUSED" and status["queue"]["pending"] == 0
            assert status["counts"]["BLOCKED"] == 2
            assert not cli(current, copy, "tasks", "--held")["items"]
            unchanged(current, copy, history, version)
            blocked(current, copy, pending)
            stopped = blocked(current, copy, waiting)
            assert stopped["dispatch"] == dict(waiting["dispatch"], held=False, status="TERMINAL")
            assert schedule_events(current, copy) == choices
            cli(current, copy, *replay, refused={"SCHEDULE_CONFLICT"})
            report(current, copy, child if dev8 else saved, evidence)
            assert cli(current, copy, "resume")["mode"] == "RUNNING"
            assert cli(current, copy, "health")["queue"]["pending"] == 0
        assert fingerprints(target) == published
    assert fingerprints(old) == original and cli(previous, old, "status")["service"] == "STOPPED"
    assert fingerprints(old) == original
    print(
        "Installed",
        before["version"],
        old_version,
        "to",
        "installed" if args.candidate_wheel else "checkout",
        after["version"],
        version,
    )
    print("Direct starts refused both ways, source unchanged, clean rehearsal and paused restore")
    print("Consumed plans preserved, one blocked, one approval reset, one grant revoked")
    print("All original points and checkpoints matched, one independently approved fresh run")
    if version == 8003:
        print("Restored twice, matched report JSON/CSV, preserved 3 scheduling decisions")
    if dev8:
        print("Continuation 3 -> 5 -> 7 preserved the original prefixes and distinct attempts")


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--dev7-wheel", type=Path)
    parser.add_argument("--dev8-wheel", type=Path)
    parser.add_argument("--candidate-wheel", type=Path)
    parser.add_argument("--candidate-sha256")
    args = parser.parse_args()
    if not (args.dev7_wheel or args.dev8_wheel):
        parser.error("select --dev7-wheel, --dev8-wheel or both")
    if bool(args.candidate_wheel) != bool(args.candidate_sha256):
        parser.error("use --candidate-wheel with --candidate-sha256")
    if args.dev8_wheel and args.candidate_sha256 == DEV8_PIN:
        parser.error("the pinned dev8 successor is only supported with --dev7-wheel")
    assert sys.flags.isolated
    for version, wheel in [(8001, args.dev7_wheel), (8002, args.dev8_wheel)]:
        if wheel:
            with tempfile.TemporaryDirectory(prefix="lm-update-") as directory:
                check(Path(directory).resolve(), args, version)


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
