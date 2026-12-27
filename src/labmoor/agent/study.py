"""An operator seals exact local CPU alternatives. Only the CLI can issue or close a study."""

from __future__ import annotations

import os
import re
import secrets
import sqlite3
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import UUID

from .. import operator_limits, state
from ..execution import codec, ledger
from ..private import Record, decode, digest, encode, require
from ..research import access, offline, planning, provenance, records, workspace
from ..research.exposure import Catalog
from ..snapshot import policy
from . import briefs

OPTIONS = ("--steps", "--epochs", "--width", "--lr", "--learning-rate", "--batch-size")
MAX_TRIALS = 8
STATUS_LIMIT = 4
LIMIT = 65536
OPEN = "study-open-v1"
CLOSE = "study-close-v1"
PROTOCOL = "reviewed-cpu-1"


def directory(home: Path) -> Path:
    return home.absolute() / "research" / "studies"


def subject(key: str) -> str:
    return digest([PROTOCOL, key])


def authorize(db: sqlite3.Connection, key: str, data: Record) -> None:
    history = db.execute(
        "SELECT actor,operation,outcome FROM audit WHERE subject=? "
        "AND operation IN (?,?) ORDER BY rowid LIMIT 2",
        (subject(key), OPEN, CLOSE),
    ).fetchall()
    require(history == [(ledger.actor(), OPEN, digest(data))], "STUDY_CLOSED", 3)
    require(data["created"] <= state.now().isoformat() < data["expires"], "STUDY_EXPIRED", 3)


def load(home: Path, key: str, *, active: bool = True) -> Record:
    codec.sha(key)
    folder = directory(home)
    policy.tree(folder)
    raw = policy.stable(folder / (key + ".json"), LIMIT)
    data = decode(raw, "INVALID_STUDY")
    require(
        data.get("protocol") == PROTOCOL
        and data["owner"] == briefs.owner(home)
        and encode(data) == raw
        and digest(data) == key,
        "INVALID_STUDY",
        3,
    )
    if active:
        with offline.view(home) as db:
            authorize(db, key, data)
    return data


def close(home: Path, key: str) -> Record:
    load(home, key, active=False)
    with access.writer(home), records.transaction(home) as db:
        if not db.execute(
            "SELECT 1 FROM audit WHERE subject=? AND operation=?", (subject(key), CLOSE)
        ).fetchone():
            ledger.audit(db, subject(key), CLOSE, "CLOSED")
    return dict(closed=True)


def setting(home: Path, file: Path, axis: int, values: list[str]) -> Record:
    caps = operator_limits.current(home)
    source = workspace.from_toml(home, file)
    spec = workspace.defaults(source["project"], source["files"], source["entry"], source["hosts"])
    spec["seconds"] = 90  # Preserve the separately authorized, bounded study default.
    spec.update(source)
    codec.integer(axis, 1, 63)
    args = spec["argv"]
    require(type(args) is list and all(type(x) is str for x in args), "INVALID_STUDY_AXIS", 3)
    require(
        type(args) is list
        and axis < len(args)
        and args[axis - 1] in OPTIONS
        and sum(a.split("=")[0] == args[axis - 1] for a in args) == 1
        and 1 <= len(values) <= caps["study_trials"]
        and len(set(values)) == len(values)
        and all(
            isinstance(x, str)
            and re.fullmatch(r"(?:0|[1-9][0-9]{0,6})(?:\.[0-9]{1,8})?", x)
            and 0 < float(x) <= 1000000
            for x in values
        )
        and len({float(x) for x in values}) == len(values),
        "INVALID_STUDY_AXIS",
        3,
    )
    require(
        len(spec["hosts"]) == 1
        and spec["gpu_count"] == 0
        and spec["gpu_uuid"] is None
        and not spec["references"]
        and not spec["checkpoints"]
        and spec["outputs"] == ["metrics.json"]
        and not spec["libraries"]
        and type(spec["seconds"]) is int
        and 1 <= spec["seconds"] <= caps["study_seconds"]
        and spec["cpu"] <= caps["study_cpu"]
        and spec["memory_mib"] <= caps["study_memory_mib"]
        and spec["log_bytes"] <= 4194304
        and spec["artifact_bytes"] <= 1048576,
        "STUDY_SCOPE",
        3,
    )
    spec["argv"] = list(args)
    spec["argv"][axis] = values[0]
    require(Catalog(home).settings(spec) is not None, "PRIVATE_INPUT", 3)
    return spec


def create_plan(home: Path, db: sqlite3.Connection, data: Record, index: int) -> Record:
    codec.integer(index, 1, len(data["values"]))
    limits = operator_limits.current(home)
    require(
        len(data["values"]) <= limits["study_trials"]
        and all(
            data["settings"][k] <= limits["study_" + k] for k in ("memory_mib", "seconds", "cpu")
        ),
        "STUDY_SCOPE",
        3,
    )
    spec = dict(data["settings"], argv=list(data["settings"]["argv"]))
    spec["argv"][data["axis"]] = data["values"][index - 1]
    selected, _ = provenance.select(home, spec, None)
    ids = planning.identifiers()
    for name in ("id", "run", "attempt"):
        ids[name] = str(UUID(digest([data["nonce"], index, name])[:32], version=4))
    plan = planning.build(home, db, spec, selected, ids, state.now().isoformat())
    require(plan["ready"], "STUDY_NOT_READY", 3)
    return plan


def fingerprint(plan: Record) -> str:
    return digest(
        [
            plan[k]
            for k in (
                "id",
                "run",
                "attempt",
                "origin",
                "git",
                "settings",
                "contract",
                "placement",
                "deployment",
                "operator",
            )
        ]
    )


def review(
    home: Path,
    file: Path,
    axis: int,
    values: list[str],
    metric: str,
    minutes: int,
    confirm: str | None,
) -> Record:
    codec.integer(minutes, 5, 30)
    require(metric in briefs.FIELDS, "INVALID_METRIC", 3)
    now = state.now().replace(microsecond=0)
    if confirm is None:
        start, nonce = now, secrets.token_hex(32)
    else:
        require(
            re.fullmatch(r"[0-9]{10}\.[a-f0-9]{64}\.[a-f0-9]{64}", confirm), "REVIEW_REQUIRED", 3
        )
        stamp, nonce, _ = confirm.split(".")
        start = datetime.fromtimestamp(int(stamp), UTC)
    require(start <= now < start + timedelta(seconds=90), "APPROVAL_EXPIRED", 3)
    spec = setting(home, file, axis, values)
    require(minutes * 60 > spec["seconds"] + 100, "INSUFFICIENT_WINDOW", 3)
    data = dict(
        protocol=PROTOCOL,
        owner=briefs.owner(home),
        nonce=nonce,
        created=start.isoformat(),
        expires=(start + timedelta(minutes=minutes)).isoformat(),
        settings=spec,
        axis=axis,
        values=values,
        metric=metric,
    )
    with access.writer(home), records.transaction(home) as db:
        require(minutes <= operator_limits.current(home)["study_minutes"], "STUDY_SCOPE", 3)
        plans = [create_plan(home, db, data, i + 1) for i in range(len(values))]
        from . import study_results

        data["example"] = study_results.example(plans[0], spec["argv"][axis - 1])
        data["trials"] = [
            dict(run=p["run"], attempt=p["attempt"], seal=fingerprint(p)) for p in plans
        ]
        until = min(
            (start + timedelta(seconds=90)).isoformat(), *(planning.review_until(p) for p in plans)
        )
        data["launch_before"] = min(planning.review_until(p) for p in plans)
        key = digest(data)
        signature = f"{int(start.timestamp())}.{nonce}." + digest(["approve-study", data])
        require(len(encode(data)) <= LIMIT, "FILE_LIMIT", 3)
        require(start.isoformat() <= state.now().isoformat() < until, "APPROVAL_EXPIRED", 3)
        if confirm is None:
            return dict(
                saved=False,
                confirm=signature,
                review_until=until,
                expires=data["expires"],
                launch_before=min(planning.review_until(p) for p in plans),
                warning="APPROVES_REAL_CPU_RUNS_AND_METRIC_SHARING",
                settings=Catalog(home).settings(spec),
                manifest=plans[0]["contract"]["inputs"]["manifest"],
                axis=axis,
                values=values,
                metric=metric,
                contracts=[digest(p["contract"]) for p in plans],
                attempts=len(values),
                connections_per_trial=3 + STATUS_LIMIT * 2 + 2,
                terminal_files=["stdout", "stderr", "metrics.json"],
                bytes_per_file=524288,
            )
        require(confirm == signature, "REVIEW_REQUIRED", 3)
        path = policy.folder(home.absolute(), "research", "studies") / (key + ".json")
        require(
            not os.path.lexists(path)
            and not db.execute("SELECT 1 FROM audit WHERE subject=?", (subject(key),)).fetchone(),
            "REVIEW_CONSUMED",
            3,
        )
        policy.publish(path, encode(data))
        ledger.audit(db, subject(key), OPEN, key)
    return dict(
        saved=True,
        study=key,
        expires=data["expires"],
        launch_before=min(planning.review_until(p) for p in plans),
    )
