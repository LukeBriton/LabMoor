"""Switch a populated dev21 race ledger to an offline candidate and test backup rollback.

Use python -I -B tools/check-race-switch.py --dev21-wheel WHEEL with either --source
or --candidate-wheel FILE --candidate-sha256 SHA. The local Python must have pip.
Only new temporary applications, synthetic CPU controllers and test archives are used.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import runpy
import sqlite3
import sys
import time
import traceback
from collections.abc import Iterator
from contextlib import closing, contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
UPGRADE = runpy.run_path(str(HERE / "check-controller-upgrade.py"))
RACING = runpy.run_path(str(HERE / "check-racing.py"))
INSTALL = runpy.run_path(str(HERE / "install-local.py"))
OLD_SCHEMA = 8010
Record = dict[str, Any]
Program = list[str | Path]


@dataclass
class Case:
    program: Program
    home: Path
    stage: str = "setup"

    def call(self, action: str, *args: object, error: str | None = None) -> Record:
        self.stage = action
        reply: Record = UPGRADE["cli"](
            self.program, self.home, action, *args, "--json", refused={error} if error else None
        )
        return reply


@dataclass
class History:
    completed: Record
    ready: Record
    start: Any
    held: Record
    grants: list[Record]
    traces: dict[tuple[int, int], list[Record]]


def copy_wheel(folder: Path, wheel: Path, pin: str) -> Path:
    # Apply the installer's local-file, identity, size and digest checks before the helper
    # opens the wheel. Never pass a caller-controlled application or controller path.
    data = INSTALL["package"](wheel, pin)
    target = folder / wheel.name
    with target.open("xb") as output:
        output.write(data)
    return target


def applications(folder: Path, args: argparse.Namespace) -> tuple[Case, Program, Record, Record]:
    pin = UPGRADE["DEV21_PIN"]
    old = copy_wheel(folder, args.dev21_wheel, pin)
    candidate = (
        copy_wheel(folder, args.candidate_wheel, args.candidate_sha256)
        if args.candidate_wheel
        else None
    )
    root = folder / "原根 & 分轮"
    previous = UPGRADE["install"](folder, old, pin, folder / "dev21", root)
    case = Case(previous, root)
    before = case.call("capabilities")["capabilities"]
    assert before["version"] == "0.1.0.dev21" and before["schema"] == OLD_SCHEMA
    if candidate:
        same = candidate.name == "labmoor-0.1.0.dev22-py3-none-any.whl"
        tag = case.call("status")["controller"][:16] if same else None
        current = UPGRADE["install"](
            folder,
            candidate,
            args.candidate_sha256,
            folder / "candidate",
            root if same else folder / "安装检查",
            tag=tag,
        )
    else:
        current = UPGRADE["source_snapshot"](folder)
    after = Case(current, root).call("capabilities")["capabilities"]
    version = re.fullmatch(r"0\.1\.0\.dev([0-9]+)", after["version"])
    assert version and int(version[1]) >= 22 and before["build"] != after["build"]
    assert after["schema"] >= OLD_SCHEMA and OLD_SCHEMA in after["offline_backup_schemas"]
    for caps in (before, after):
        assert caps["api"] == "controller/1" and caps["target"] == "local-cpu"
        assert "local-race-1" in caps["operator_features"]
        assert not caps["remote"] and not caps["automatic_migration"]
    return case, current, before, after


@contextmanager
def online(case: Case, caps: Record, *, initialize: bool = False) -> Iterator[Record]:
    assert case.call("status")["service"] == "STOPPED"
    try:
        info = case.call("start")
        assert info["service"] == "ONLINE" and not info["already"] and info["capacity"] == 1
        assert all(info[k] == caps[k] for k in ("version", "schema", "build", "target"))
        assert "local-race-1" in info["features"]
        if initialize:
            assert case.call("pause")["mode"] == "PAUSED"
        else:
            assert info["mode"] == "PAUSED"
        yield info
    finally:
        stage = case.stage
        if (case.home / "runtime.json").exists():
            assert case.call("stop")["service"] == "STOPPED"
        case.stage = stage
    status = case.call("status")
    assert status["service"] == "STOPPED" and status["mode"] == "PAUSED"


def populate(case: Case, controller: str) -> History:
    """Drain the second grid before any promotion. No guessing at a running process boundary."""
    project = case.call("register", "--name", "分轮切换核验")["project"]
    baseline = RACING["launch"](case, project, controller)
    assert case.call("resume")["mode"] == "RUNNING"
    RACING["wait"](case, 6)
    RACING["wait"](case, 6, draining=True)
    completed = RACING["detail"](case, baseline)
    assert completed["state"] == "COMPLETE" and len(completed["rounds"]) == 2
    traces: dict[tuple[int, int], list[Record]] = {}
    RACING["measurements"](case, completed, traces)

    pending = RACING["launch"](case, project, controller)
    RACING["wait"](case, 10, draining=True)
    ready = RACING["detail"](case, pending)
    assert completed["id"] != ready["id"] and completed["preview"] == ready["preview"]
    assert ready["state"] == "ACTIVE" and ready["remaining_trials"] == 2
    (stage,) = ready["rounds"]
    assert stage["decision"]["outcome"] == "PROMOTE" and stage["finished"] == 4
    RACING["measurements"](case, ready, traces)

    # An unrelated held queue item and single-plan authority must not be promoted either.
    program, home, project_id = case.program, case.home, project["id"]
    approval = UPGRADE["plan"](program, home, project_id, 9)
    (task,) = case.call("enqueue", *approval)["tasks"]
    held, _ = UPGRADE["schedule"](program, home, task["id"], 0, 7, hold=True)
    submit = UPGRADE["limited_grant"](program, home, project_id)
    watch = case.call(
        "grant",
        "--project",
        project_id,
        "--role",
        "watch",
        "--seconds",
        600,
        "--plan",
        stage["plan"],
        "--digest",
        stage["digest"],
        "--metric",
        "val_loss",
        "--threshold",
        0,
    )["grant"]
    assert case.call("health")["queue"]["held"] == 1
    assert case.call("grants")["grants"] == [watch, submit]
    return History(completed, ready, pending, held, [watch, submit], traces)


def archive(case: Case, path: Path, *, advanced: bool = False) -> Record:
    assert case.call("status")["service"] == "STOPPED"
    before = UPGRADE["fingerprints"](case.home)
    saved = case.call("backup", "--output", path)
    assert saved["verified"] and saved["sha256"] == hashlib.sha256(path.read_bytes()).hexdigest()
    assert UPGRADE["fingerprints"](case.home) == before
    expected = dict(
        races=2,
        active_races=0 if advanced else 1,
        race_rounds=4 if advanced else 3,
        projects=1,
        plans=6 if advanced else 5,
        consumed=5 if advanced else 4,
        tasks=13 if advanced else 11,
        points=20 if advanced else 14,
        approved=1,
        queued=1,
        grants=2,
        shared=2,
    )
    assert all(saved["counts"][k] == n for k, n in expected.items())
    return saved


def race_rows(home: Path) -> tuple[list[tuple[Any, ...]], ...]:
    assert not (home / "runtime.json").exists()
    uri = (home / "execution" / "ledger.sqlite3").as_uri() + "?mode=ro"
    with closing(sqlite3.connect(uri, uri=True)) as db:
        return tuple(
            db.execute(sql).fetchall()
            for sql in (
                "SELECT * FROM races ORDER BY seq",
                "SELECT * FROM race_rounds ORDER BY seq",
                "SELECT * FROM race_ends ORDER BY seq",
            )
        )


def restore(case: Case, old: Path, archive: Path, saved: Record, caps: Record) -> str:
    """Each application must verify and restore the same original, stopped archive."""
    assert not case.home.exists()
    params = ["--file", archive, "--sha256", saved["sha256"]]
    case.call("verify-backup", *params[:-1], "0" * 64, error="BACKUP_DIGEST")
    assert case.call("verify-backup", *params) == saved
    dry = case.call("restore", *params, "--dry-run")
    assert dry["dry_run"] and not dry["restored"] and not case.home.exists()
    result = case.call("restore", *params)
    assert result["counts"] == dry["counts"] and result["restored"] and not result["dry_run"]
    for row in (dry, result):
        assert row["source_schema"] == OLD_SCHEMA and row["schema"] == caps["schema"]
        assert row["source_controller_tag"] == saved["controller_tag"]
        assert row["service"] == "STOPPED" and row["mode"] == "PAUSED"
        assert row["blocked"] == row["reset_approvals"] == row["retired_races"] == 1
        assert row["revoked"] == 2
        assert all(not row["counts"][k] for k in ("queued", "approved", "active_races", "shared"))
    for key in ("tasks", "points", "plans", "consumed", "races", "race_rounds", "grants"):
        assert result["counts"][key] == saved["counts"][key]
    UPGRADE["verify_rows"](old, case.home, OLD_SCHEMA, caps["schema"], ())
    starts, rounds, ends = race_rows(old)
    copied, stages, reasons = race_rows(case.home)
    assert starts == copied and rounds == stages and len(ends) == 1 and len(reasons) == 2
    assert reasons[0] == ends[0] and reasons[1][0] == starts[1][0] and reasons[1][2] == "RETIRED"
    case.call("restore", *params, error="ROOT_EXISTS")
    assert hashlib.sha256(archive.read_bytes()).hexdigest() == saved["sha256"]
    return str(result["controller"])


def preserved(case: Case, history: History, second: Record, successes: int) -> None:
    assert case.call("race", "--race", history.completed["id"])["race"] == history.completed
    assert RACING["detail"](case, history.start) == second
    health = case.call("health")
    assert health["mode"] == "PAUSED" and health["counts"]["SUCCEEDED"] == successes
    assert sum(health["counts"].values()) == successes + 1
    assert case.call("grants")["grants"] == history.grants
    assert case.call("task", "--task", history.held["id"])["task"] == history.held
    assert health["queue"]["held"] == health["queue"]["pending"] == 1
    RACING["replay"](case, history.start)
    case.call(*history.start.command, "--target", 0, error="REQUEST_CONFLICT")


def direct(
    case: Case, before: Record, current: Program, after: Record, controller: str, history: History
) -> None:
    """A compatible writer may finish the original approval exactly once on its original root."""
    old = case.program
    case.program = current
    with online(case, after) as active:
        assert active["controller"] == controller
        preserved(case, history, history.ready, 10)
        assert case.call("resume")["mode"] == "RUNNING"
        deadline = time.monotonic() + 90
        while True:
            race = RACING["detail"](case, history.start)
            if race["state"] == "COMPLETE":
                break
            assert race["state"] == "ACTIVE" and time.monotonic() < deadline
            time.sleep(0.25)
        assert case.call("pause")["mode"] == "PAUSED"
        assert len(race["rounds"]) == 2 and race["rounds"][0] == history.ready["rounds"][0]
        assert race["rounds"][1]["rates"] == race["rounds"][0]["decision"]["selected"]
        assert race["remaining_trials"] == race["remaining_work"] == 0
        assert race["expires"] == history.ready["expires"] and race["used_work"] == 10
        RACING["measurements"](case, race, history.traces)
        preserved(case, history, race, 12)
    path = case.home.parent / "切换后.lmb"
    saved = archive(case, path, advanced=True)
    case.program = old
    assert case.call("verify-backup", "--file", path, "--sha256", saved["sha256"]) == saved
    with online(case, before) as rollback:
        assert rollback["controller"] == controller and rollback["instance"] != active["instance"]
        preserved(case, history, race, 12)


def recovered(case: Case, caps: Record, controller: str, history: History) -> None:
    with online(case, caps) as active:
        assert active["controller"] == controller and active["counts"]["BLOCKED"] == 1
        assert active["counts"]["SUCCEEDED"] == 10 and not active["queue"]["pending"]
        assert case.call("race", "--race", history.completed["id"])["race"] == history.completed
        retired = RACING["detail"](case, history.start)
        assert retired["revision"] > history.ready["revision"]
        assert retired == dict(history.ready, state="RETIRED", revision=retired["revision"])
        UPGRADE["blocked"](case.program, case.home, history.held)
        UPGRADE["retired_grants"](case.program, case.home, history.grants)
        # The restored controller has not inherited the approval or the source request cache.
        case.call(*history.start.command, error="RACE_REVIEW_REQUIRED")
        assert case.call("resume")["mode"] == "RUNNING"
        RACING["wait"](case, 10, blocked=1)
        RACING["wait"](case, 10, blocked=1, draining=True)
        assert RACING["detail"](case, history.start) == retired


def exercise(folder: Path, args: argparse.Namespace) -> Record:
    old, current, before, after = applications(folder, args)
    compatible = after["schema"] == OLD_SCHEMA
    with online(old, before, initialize=True) as initial:
        controller = initial["controller"]
        history = populate(old, controller)
    path = folder / "停机原件.lmb"
    saved = archive(old, path)
    assert saved["schema"] == OLD_SCHEMA and saved["controller_tag"] == controller[:16]
    original = UPGRADE["fingerprints"](old.home)
    candidate = Case(current, folder / "候选恢复")
    rollback = Case(old.program, folder / "dev21 回退")
    if not compatible:
        offline = Case(current, old.home)
        assert offline.call("doctor")["status"]["service"] == "OFFLINE_ONLY"
        offline.call("status", error="INCOMPATIBLE")
    forward_id = restore(candidate, old.home, path, saved, after)
    back_id = restore(rollback, old.home, path, saved, before)
    assert len({controller, forward_id, back_id}) == 3
    assert UPGRADE["fingerprints"](old.home) == original
    if compatible:
        direct(old, before, current, after, controller, history)
        original = UPGRADE["fingerprints"](old.home)
    recovered(candidate, after, forward_id, history)
    stable = UPGRADE["fingerprints"](candidate.home)
    if not compatible:
        Case(old.program, candidate.home).call("status", error="INCOMPATIBLE")
        newer = folder / "新版本.lmb"
        pin = candidate.call("backup", "--output", newer)["sha256"]
        old.call("verify-backup", "--file", newer, "--sha256", pin, error="INCOMPATIBLE")
    recovered(rollback, before, back_id, history)
    assert UPGRADE["fingerprints"](candidate.home) == stable
    assert UPGRADE["fingerprints"](old.home) == original
    assert hashlib.sha256(path.read_bytes()).hexdigest() == saved["sha256"]
    return dict(
        previous=before["version"],
        candidate=after["version"],
        schema=after["schema"],
        edition="source" if args.source else "wheel",
        same_root_switch=compatible,
        races=saved["counts"]["races"],
        archived_rounds=saved["counts"]["race_rounds"],
        archived_points=saved["counts"]["points"],
        additional_trials=2 if compatible else 0,
        restored_roots=2,
        retired_per_restore=1,
        revoked_per_restore=2,
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--dev21-wheel", type=Path, required=True)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--source", action="store_true")
    mode.add_argument("--candidate-wheel", type=Path)
    parser.add_argument("--candidate-sha256")
    args = parser.parse_args()
    if not __debug__ or not sys.flags.isolated or not sys.dont_write_bytecode:
        parser.error("Use python -I -B without optimization")
    if (args.candidate_wheel is None) != (args.candidate_sha256 is None):
        parser.error("Provide --candidate-wheel together with --candidate-sha256")
    if args.candidate_wheel and not re.fullmatch("[0-9a-f]{64}", args.candidate_sha256):
        parser.error("Expected a lowercase SHA-256 digest")
    try:
        with RACING["COMMON"]["disposable"]("lm-race-switch-") as folder:
            outcome = exercise(folder, args)
    except Exception as exc:
        frames = [
            f"{Path(t.filename).name}#{t.lineno}"
            for t in traceback.extract_tb(exc.__traceback__)
            if Path(t.filename).name
            in (
                Path(__file__).name,
                "check-controller-upgrade.py",
                "check-racing.py",
                "install-local.py",
            )
        ]
        raise SystemExit(f"Race switch failed ({type(exc).__name__}, {frames})") from None
    print(json.dumps(outcome))


if __name__ == "__main__":
    main()
