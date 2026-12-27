"""Exercise bounded CPU search through separate CLI processes in disposable local roots.

Use python -I -B tools/check-racing.py --source or --python PYTHON, with PYTHON
from an existing wheel installation. --require-wheel checks the current interpreter.
No installs, external inputs, existing controllers or remote services are needed.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import runpy
import secrets
import subprocess
import sys
import sysconfig
import time
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime, timedelta
from decimal import Decimal, localcontext
from itertools import product
from pathlib import Path
from typing import Any, NamedTuple, Protocol

HERE = Path(__file__).resolve()
COMMON = runpy.run_path(str(HERE.with_name("check-controller-series.py")))
FORMAT = "local-race-1"
SEEDS = [11, 23]
RECEIPT = "id project digest state revision plans expires".split()
Record = dict[str, Any]


class Case(Protocol):
    folder: Path
    home: Path
    env: dict[str, str]
    entry: list[str]
    stage: str

    def call(self, action: str, *args: object, error: str | None = None) -> Record: ...


class Start(NamedTuple):
    preview: Record
    command: list[str]
    first: Record


def canonical(value: object) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def digest(value: object) -> str:
    return hashlib.sha256(canonical(value)).hexdigest()


@contextmanager
def serving(case: Case) -> Iterator[Record]:
    try:
        health = case.call("start")
        assert health["service"] == "ONLINE" and not health["already"]
        assert FORMAT in health["features"] and health["target"] == "local-cpu"
        assert health["schema"] == 8011 and health["capacity"] == 1
        yield health
    finally:
        previous = case.stage
        if (case.home / "runtime.json").exists():
            assert case.call("stop")["service"] == "STOPPED"
        case.stage = previous


def lose_receipt(case: Case, command: list[str]) -> None:
    """Let the signed request finish but discard stdout before the next client opens."""
    case.stage = "discard first receipt"
    result = subprocess.run(
        [
            sys.executable,
            "-I",
            "-B",
            "-X",
            "utf8",
            *case.entry,
            "controller",
            "--home",
            case.home,
            *command,
            "--json",
        ],
        env=case.env,
        cwd=case.folder,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
        timeout=70,
    )
    assert result.returncode == 0 and not result.stderr


def detail(case: Case, start: Start) -> Record:
    row: Record = case.call("race", "--race", start.first["id"])["race"]
    assert canonical(row["preview"]) == canonical(start.preview)
    assert row["digest"] == start.first["digest"] == start.preview["digest"]
    assert row["expires"] == start.first["expires"]
    assert datetime.fromisoformat(row["expires"]) - datetime.fromisoformat(
        row["created"]
    ) == timedelta(seconds=300)
    assert row["plans"] == [item["plan"] for item in row["rounds"]]
    assert row["plans"][:1] == start.first["plans"]
    assert row["revision"] >= start.first["revision"]
    for field in ("trials", "work"):
        stages = start.preview["stages"]
        maximum = sum(stage[field] for stage in stages)
        used = sum(stage[field] for stage in stages[: len(row["rounds"])])
        assert row["max_" + field] == maximum and row["used_" + field] == used
        assert row["remaining_" + field] == maximum - used
    return row


def launch(case: Case, project: Record, controller: str, *, full: bool = False) -> Start:
    rates = [25, 80, 180, 350] if full else [25, 180]
    epochs = [1, 3, 5] if full else [1, 3]
    costs = [(2, 8, 8), (1, 4, 12), (0, 2, 10)] if full else [(1, 4, 4), (0, 2, 6)]
    key = project["id"]
    params = [
        "--project",
        key,
        "--seeds",
        *map(str, SEEDS),
        "--rates",
        *map(str, rates),
        "--epochs",
        *map(str, epochs),
        "--metric",
        "val_loss",
    ]
    preview = case.call("race-preview", *params)["preview"]
    expected = dict(
        format=FORMAT,
        controller=controller,
        source=project["source"],
        runtime=digest(
            [sys.implementation.name, sys.version, sysconfig.get_platform(), sys.byteorder]
        ),
        input=dict(
            project=key, seeds=SEEDS, rates=rates, epochs=epochs, metric="val_loss", target=None
        ),
        direction="minimize",
        priority=5,
        seconds=300,
        stages=[
            dict(index=i, epochs=epochs[i - 1], keep=keep, trials=n, work=work)
            for i, (keep, n, work) in enumerate(costs, 1)
        ],
        max_trials=14 if full else 6,
        max_work=30 if full else 10,
    )
    assert canonical(preview) == canonical(dict(expected, digest=digest(expected)))
    command = [
        "race-start",
        *params,
        "--reviewed",
        preview["digest"],
        "--request",
        secrets.token_hex(16),
    ]
    if full:
        case.call(*command, "--target", 0, error="RACE_REVIEW_REQUIRED")
        lose_receipt(case, command)
        page = case.call("races", "--project", key)
        (summary,) = page["items"]
        assert page["next"] is None
        first = {k: summary[k] for k in RECEIPT}
        case.call(*command, "--target", 0, error="REQUEST_CONFLICT")
    else:
        first = case.call(*command)["race"]
    assert first["state"] == "ACTIVE" and first["project"] == key and len(first["plans"]) == 1
    start = Start(preview, command, first)
    row = detail(case, start)
    (stage,) = row["rounds"]
    assert stage["decision"]["outcome"] == "WAIT" and not stage["decision"]["selected"]
    assert stage["finished"] == stage["completed_epochs"] == 0
    assert stage["total"] == row["used_trials"] == row["used_work"] == costs[0][1]
    assert all(t["state"] == "QUEUED" and t["value"] is None for t in stage["trials"])
    return start


def replay(case: Case, start: Start) -> None:
    actual = case.call(*start.command)
    assert actual == dict(ok=True, request=start.command[-1], race=start.first)


def close(case: Case, start: Start) -> tuple[list[str], Record]:
    first = start.first
    ref = ["race-close", "--race", first["id"], "--revision"]
    case.call(
        *ref,
        first["revision"] + 1,
        "--request",
        secrets.token_hex(16),
        error="RACE_REVIEW_REQUIRED",
    )
    command = [*ref, str(first["revision"]), "--request", secrets.token_hex(16)]
    before = detail(case, start)
    receipt = case.call(*command)["race"]
    assert receipt["state"] == "CLOSED" and receipt["revision"] > first["revision"]
    assert receipt == dict(first, state="CLOSED", revision=receipt["revision"])
    assert detail(case, start) == dict(before, state="CLOSED", revision=receipt["revision"])
    case.call(*ref, first["revision"], "--request", secrets.token_hex(16), error="RACE_CLOSED")
    return command, receipt


def wait(case: Case, count: int, *, draining: bool = False, blocked: int = 0) -> None:
    """Observe only health while the service independently advances the grid."""
    if draining:
        assert case.call("drain")["mode"] == "DRAINING"
    deadline = time.monotonic() + 90
    while True:
        health = case.call("health")
        case.stage = "drain" if draining else "background search"
        states = health["counts"]
        assert states["BLOCKED"] == blocked
        assert sum(states.values()) == sum(
            states[s] for s in ("QUEUED", "RUNNING", "SUCCEEDED", "BLOCKED")
        )
        assert states["RUNNING"] <= 1 and states["SUCCEEDED"] <= count
        if states["SUCCEEDED"] == count and health["mode"] == ("PAUSED" if draining else "RUNNING"):
            assert sum(states.values()) == count + blocked
            return
        assert health["mode"] == ("DRAINING" if draining else "RUNNING")
        assert time.monotonic() < deadline
        time.sleep(0.25)


def decision(values: dict[int, list[float]], keep: int) -> Record:
    """Reference sample statistics from per-task measurements, independent of race_rules."""
    groups = []
    with localcontext() as ctx:
        ctx.prec = 120
        samples = {rate: list(map(Decimal.from_float, sample)) for rate, sample in values.items()}
        means = {rate: sum(sample, Decimal(0)) / len(sample) for rate, sample in samples.items()}
        for rate, sample in samples.items():
            mean = means[rate]
            variance = sum(((v - mean) ** 2 for v in sample), Decimal(0)) / (len(sample) - 1)
            groups.append(
                dict(
                    rate=rate,
                    n=len(sample),
                    mean=float(mean),
                    stdev=float(variance.sqrt()),
                    rank=1 + sum(other < mean for other in means.values()),
                )
            )
    selected = [group["rate"] for group in groups if group["rank"] <= keep]
    assert len(selected) == keep
    return dict(
        outcome="PROMOTE" if keep else "COMPLETE",
        direction="minimize",
        groups=groups,
        selected=selected,
    )


def measurements(case: Case, race: Record, traces: dict[tuple[int, int], list[Record]]) -> None:
    """Read the original, unrounded time series and check repeated grids from epoch one."""
    preview = race["preview"]
    rates = preview["input"]["rates"]
    for index, stage in enumerate(race["rounds"], 1):
        budget = preview["stages"][index - 1]
        epochs = budget["epochs"]
        assert stage["index"] == index and stage["epochs"] == epochs
        assert stage["total"] == stage["finished"] == budget["trials"]
        assert stage["completed_epochs"] == budget["work"]
        assert stage["seeds"] == SEEDS and stage["rates"] == rates
        losses: dict[int, list[float]] = {r: [] for r in rates}
        for trial, pair in zip(stage["trials"], product(SEEDS, rates), strict=True):
            seed, rate = pair
            history = case.call("task", "--task", trial["id"])
            task, points = history["task"], history["points"]
            assert history["next"] is None and history["checkpoint"]
            assert task["id"] == trial["id"] and task["plan"] == stage["plan"]
            assert task["project"] == race["project"] and task["source"] == preview["source"]
            assert task["state"] == trial["state"] == "SUCCEEDED"
            assert task["seed"] == trial["seed"] == seed and task["rate"] == trial["rate"] == rate
            assert task["epochs"] == task["epoch"] == trial["epoch"] == epochs == len(points)
            assert "continuation" not in task and task["after"] is None
            assert task["metrics"] == points[-1]
            for epoch, point in enumerate(points, 1):
                assert point["epoch"] == epoch and point["samples"] == epoch * 3072
                assert point["lr"] == rate / 1000 and math.isfinite(point["val_loss"])
            prior = traces.get(pair, [])
            common = min(len(prior), epochs)
            assert canonical(prior[:common]) == canonical(points[:common])
            if len(prior) < epochs:
                traces[pair] = points
            loss = points[-1]["val_loss"]
            assert type(loss) is float and loss >= 0 and trial["value"] == loss
            losses[rate].append(loss)
        expected = decision(losses, budget["keep"])
        assert canonical(stage["decision"]) == canonical(expected)
        rates = expected["selected"]


def ledger(case: Case, rows: list[Record]) -> None:
    project = rows[0]["project"]
    listing = ["races", "--project", project, "--limit", "2"]
    first = case.call(*listing)
    assert type(first["next"]) is int
    second = case.call(*listing, "--before", first["next"])
    names = RECEIPT + ["metric", "target", "created", "max_trials", "max_work"]
    assert second["next"] is None and len(first["items"]) == 2
    assert first["items"] + second["items"] == [{k: r[k] for k in names} for r in reversed(rows)]

    plans = case.call("plans", "--project", project)
    tasks = case.call("tasks", "--project", project, "--limit", 50)
    assert plans["next"] is tasks["next"] is None
    available = {plan["id"]: plan for plan in plans["items"]}
    work = {task["id"]: task for task in tasks["items"]}
    assert len(available) == len(plans["items"]) == 6 and len(work) == len(tasks["items"]) == 26
    for row in rows:
        for stage in row["rounds"]:
            plan = available.pop(stage["plan"])
            assert plan["state"] == plan["review"]["status"] == "CONSUMED"
            body = dict(
                id=stage["plan"],
                project=project,
                source=row["preview"]["source"],
                runtime=row["preview"]["runtime"],
                actor="operator",
                target="local-cpu",
                created=plan["created"],
                seeds=SEEDS,
                rates=stage["rates"],
                epochs=stage["epochs"],
                priority=5,
                after=None,
            )
            assert plan["digest"] == stage["digest"] == digest(body)
            assert all(plan[k] == v for k, v in body.items())
            for trial in stage["trials"]:
                task = work.pop(trial["id"])
                assert task["plan"] == plan["id"]
                assert all(task[k] == trial[k] for k in ("state", "epoch", "seed", "rate"))
                if trial["state"] == "BLOCKED":
                    assert task["reason"] == "RESTORED_REVIEW_REQUIRED"
    assert not work and not available


def restore(case: Case, controller: str) -> str:
    archive = case.folder / "private-copy 分轮 & 恢复.lmb"
    saved = case.call("backup", "--output", archive)
    raw = archive.read_bytes()
    assert saved["sha256"] == hashlib.sha256(raw).hexdigest()
    counts = saved["counts"]
    assert counts["projects"] == 1 and counts["plans"] == counts["consumed"] == 6
    assert counts["tasks"] == 26 and counts["points"] == 38 and counts["queued"] == 4
    assert not counts["approved"]
    assert counts["races"] == 4 and counts["active_races"] == 2 and counts["race_rounds"] == 6
    params = ["--file", archive, "--sha256", saved["sha256"]]
    assert case.call("verify-backup", *params) == saved
    case.home = case.folder / "恢复 & 分轮"
    dry = case.call("restore", *params, "--dry-run")
    assert dry["dry_run"] and not dry["restored"] and not case.home.exists()
    result = case.call("restore", *params)
    assert result["restored"] and result["mode"] == "PAUSED" and result["service"] == "STOPPED"
    assert result["counts"] == dry["counts"] and result["blocked"] == dry["blocked"] == 4
    assert result["counts"]["queued"] == 0 and raw == archive.read_bytes()
    assert result["retired_races"] == dry["retired_races"] == 2
    assert result["counts"]["active_races"] == 0
    assert result["counts"]["races"] == 4 and result["counts"]["race_rounds"] == 6
    assert isinstance(result["controller"], str) and result["controller"] != controller
    return result["controller"]


def exercise(case: Case) -> Record:
    import labmoor
    from labmoor.controller import identity, training

    case.call("init", "--capacity", 1)
    with serving(case) as health:
        controller = health["controller"]
        assert health["version"] == labmoor.__version__ and health["build"] == identity.build()
        assert case.call("pause")["mode"] == "PAUSED"
        project = case.call("register", "--name", "分轮核验")["project"]
        assert project["source"] == hashlib.sha256(Path(training.__file__).read_bytes()).hexdigest()
        full = launch(case, project, controller, full=True)
        manual = launch(case, project, controller)
        command, receipt = close(case, manual)
        before = [detail(case, s) for s in (full, manual)]
        restarted = case.call("restart")
        assert restarted["controller"] == controller and restarted["mode"] == "PAUSED"
        assert restarted["instance"] != health["instance"] and restarted["counts"]["QUEUED"] == 12
        replay(case, full)
        assert [detail(case, s) for s in (full, manual)] == before
        assert case.call("resume")["mode"] == "RUNNING"
        wait(case, 18)
        wait(case, 18, draining=True)
        completed, closed = detail(case, full), detail(case, manual)
        assert completed["state"] == "COMPLETE" and len(completed["rounds"]) == 3
        assert closed["state"] == "CLOSED" and len(closed["rounds"]) == 1
        replay(case, full)
        replay(case, manual)
        assert case.call(*command) == dict(ok=True, request=command[-1], race=receipt)
        case.call(*full.command, "--target", 0, error="REQUEST_CONFLICT")
        traces: dict[tuple[int, int], list[Record]] = {}
        measurements(case, completed, traces)
        measurements(case, closed, traces)

        # Drain a complete, promotable grid without granting permission for the next round.
        eligible = launch(case, project, controller)
        wait(case, 22, draining=True)
        ready = detail(case, eligible)
        assert ready["state"] == "ACTIVE" and len(ready["rounds"]) == 1
        measurements(case, ready, traces)
        queued = launch(case, project, controller)
        backlog = detail(case, queued)
        ledger(case, [completed, closed, ready, backlog])

    restored = restore(case, controller)
    with serving(case) as current:
        assert current["controller"] == restored and current["mode"] == "PAUSED"
        assert current["counts"]["SUCCEEDED"] == 22 and current["counts"]["BLOCKED"] == 4
        retired, blocked = detail(case, eligible), detail(case, queued)
        assert retired["revision"] > ready["revision"]
        assert retired == dict(ready, state="RETIRED", revision=retired["revision"])
        assert blocked["state"] == "RETIRED" and blocked["revision"] > backlog["revision"]
        (stage,) = blocked["rounds"]
        assert stage["finished"] == stage["total"] == 4 and not stage["completed_epochs"]
        assert stage["decision"]["outcome"] == "INCOMPLETE" and not stage["decision"]["selected"]
        assert stage["trials"] == [dict(t, state="BLOCKED") for t in backlog["rounds"][0]["trials"]]
        case.call(*eligible.command, error="RACE_REVIEW_REQUIRED")
        assert case.call("resume")["mode"] == "RUNNING"
        wait(case, 22, blocked=4)
        wait(case, 22, draining=True, blocked=4)
        rows = [detail(case, s) for s in (full, manual, eligible, queued)]
        assert rows == [completed, closed, retired, blocked]
        ledger(case, rows)
    return dict(
        version=labmoor.__version__,
        schema=health["schema"],
        metric="val_loss",
        selected=[stage["decision"]["selected"] for stage in completed["rounds"][:-1]],
        trials=completed["used_trials"],
        work=completed["used_work"],
        executed=22,
        completed_epochs=38,
        closed_queued_completed=4,
        retired=2,
        blocked=4,
        restarted=True,
        receipt_replayed=True,
        restored=True,
    )


def installed(python: Path) -> int:
    # Preserve the venv interpreter path even when it is a symlink.
    executable = python.absolute()
    if executable.as_posix().startswith("//") or not executable.is_file():
        raise SystemExit("Provide an existing local Python interpreter.")
    with COMMON["disposable"]("lm-racing-bootstrap-") as folder:
        env = COMMON["Check"]([], folder).env
        env["PATH"] = os.pathsep.join([str(executable.parent), os.defpath])
        return subprocess.run(
            [executable, "-I", "-B", "-X", "utf8", HERE, "--require-wheel"],
            stdin=subprocess.DEVNULL,
            cwd=folder,
            env=env,
        ).returncode


def main() -> None:
    if not __debug__ or not sys.flags.isolated or not sys.dont_write_bytecode:
        raise SystemExit("Run with python -I -B without optimization.")
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--source", action="store_true", help="Use this checkout")
    mode.add_argument("--python", type=Path, help="Use a local Python with the candidate installed")
    mode.add_argument(
        "--require-wheel", action="store_true", help="Check the current wheel installation"
    )
    args = parser.parse_args()
    case = None
    try:
        if args.python is not None:
            raise SystemExit(installed(args.python))
        entry = COMMON["app"](args.require_wheel)
        with COMMON["disposable"]("lm-racing-") as folder:
            case = COMMON["Check"](entry, folder)
            outcome = exercise(case)
    except Exception as error:
        stage = case.stage if case else "installation"
        tb = error.__traceback__
        line = 0
        while tb is not None:
            if tb.tb_frame.f_code.co_filename == __file__:
                line = tb.tb_lineno
            tb = tb.tb_next
        raise SystemExit(f"Racing check failed during {stage} (line {line})") from None
    print(json.dumps(dict(edition="wheel" if args.require_wheel else "source", **outcome)))


if __name__ == "__main__":
    main()
