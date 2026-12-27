"""Explicit local integrity checks for v3 recovery, independent of remote status."""

from __future__ import annotations

import re
import sqlite3
from collections.abc import Callable
from pathlib import Path

from ..execution import codec, ledger
from ..private import Problem, Record, decode, digest, encode, require
from ..snapshot import policy
from . import (
    audit_rows,
    checkpoint_claim,
    deployment,
    evidence,
    fences,
    limits,
    matrix_design,
    matrix_history,
    object_ledger,
    object_transfer,
    offline,
    organization,
    physical,
    records,
    refusals,
    segments,
    storage_budget,
    sync_tasks,
    usage,
)
from . import protocol as wire
from .exposure import ref

DAMAGED = (
    Problem,
    OSError,
    ValueError,
    TypeError,
    KeyError,
    IndexError,
    AttributeError,
    RecursionError,
    OverflowError,
    physical.Refused,
)


def check(issues: list[str], code: str, test: Callable[[], object]) -> None:
    try:
        test()
    except DAMAGED:
        issues.append(code)


def approval(db: sqlite3.Connection, home: Path, entry: Record, item: Record) -> str:
    """Verify the original decision and return its witnessed expiry for this read only."""
    stamp = entry["approval"]
    codec.fields(stamp, "plan grant operator at action authority id")
    codec.uuid(stamp["id"])
    codec.timestamp(stamp["at"])
    require(re.fullmatch("[a-f0-9]{32}", stamp["grant"]), "APPROVAL_MISMATCH")
    row = db.execute(
        "SELECT digest,body FROM research_grants WHERE id=?", (stamp["grant"],)
    ).fetchone()
    require(row, "APPROVAL_MISSING")
    grant = decode(row[1])
    codec.fields(
        grant,
        "policy operator home host binding actions issued expires authority scope "
        "recovery max_storage",
    )
    codec.sha(grant["authority"])
    codec.timestamp(grant["issued"])
    codec.timestamp(grant["expires"])
    codec.integer(grant["max_storage"], 1, storage_budget.MAX_GIB * storage_budget.GIB)
    # A grant can have other audit events, but exactly one original issuance.
    issued = audit_rows.original(db, stamp["grant"], "research-authority")
    require(len(issued) == 1, "APPROVAL_MISMATCH")
    at, actor, checksum = issued[0]
    codec.timestamp(at)
    require(
        encode(grant) == row[1]
        and row[0] == digest(grant) == stamp["authority"] == checksum
        and grant["scope"] == stamp["plan"]
        and grant["operator"] == stamp["operator"] == actor == ledger.actor()
        and grant["home"] == str(home)
        and grant["binding"] == item["binding"]
        and grant["host"] == item["host"]
        and grant["recovery"] is None
        and grant["policy"] == "research-v1"
        and grant["issued"] <= at <= stamp["at"] < grant["expires"]
        and grant["actions"] == sorted(set(grant["actions"]))
        and {"hello", "preflight", "submit"} <= set(grant["actions"])
        and stamp["action"] == "v3-launch",
        "APPROVAL_MISMATCH",
    )
    return str(grant["expires"])


def archived_refusal(home: Path, db: sqlite3.Connection, plan: Record, entry: Record) -> None:
    """Replay the original evidence locally, retaining the verifier's public issue code."""
    from . import absence

    proof = absence if entry["refusal"]["version"] == refusals.ABSENCE else refusals
    try:
        proof.prove(home, db, plan, entry, archived=True)
    except (*DAMAGED, sqlite3.Error) as exc:
        raise Problem(proof.INVALID, 5) from exc


def archive(home: Path, item: Record) -> None:
    target = item["target"]
    key = target["runner"]
    codec.sha(key)
    proof = item["proof"]
    raw = policy.stable(home / "research" / "archives" / (key + ".pyz"), 524288)
    require(
        policy.hash_bytes(raw) == key
        and proof["binding"] == digest(target)
        and proof["bytes"] == len(raw) == item["bytes"]
        and target["node"] == digest(item["node"]),
        "ARCHIVE_MISMATCH",
    )


def runner(
    home: Path, db: sqlite3.Connection, key: str, current: str, bootstrap: str
) -> tuple[Record | None, Record]:
    problems: list[str] = []
    row: Record = dict(host=None, state=None, issues=problems)
    try:
        item = deployment.load(db, key)
        wire.text(key, wire.TARGET)
        require(item["state"] in ("IN_FLIGHT", "INSTALLED", "VERIFIED"), "DEPLOYMENT_CHANGED")
        require(
            db.execute("SELECT host FROM research_deployments WHERE id=?", (key,)).fetchone()
            == (item["host"],),
            "DEPLOYMENT_CHANGED",
        )
        row.update(host=ref("node", item["host"]), state=item["state"])
        if item["state"] != "VERIFIED":
            problems.append("RUNNER_UNCONFIRMED")
        if item["state"] != "IN_FLIGHT":
            check(problems, "RUNNER_ARCHIVE", lambda: archive(home, item))
        if item["bootstrap"] != bootstrap or not deployment.supported(item, current):
            problems.append("RUNNER_CHANGED")
        else:
            row.update(version=item["version"], sha256=item["target"]["runner"])
        return item, row
    except DAMAGED:
        problems.append("DEPLOYMENT_CHANGED")
        return None, row


def preflight(entry: Record, contract: Record) -> None:
    if entry["phase"] in ("PREPARING", "NOT_SENT"):
        require(entry["preflight"] is None and "release_at" not in entry, "SEND_FENCE")
        return
    release = entry["release_at"]
    codec.timestamp(release)
    require(
        entry["approval"]["at"] <= release < entry["submission"]["expires"]
        and entry["preflight"]["contract"] == wire.h("contract", contract),
        "SEND_FENCE",
    )
    evidence.admission(contract, entry["preflight"]["observed"])


def source(home: Path, plan: Record) -> None:
    manifest = plan["contract"]["inputs"]["manifest"]
    key = wire.manifest(manifest)
    require(key == plan["snapshot"] == plan["contract"]["snapshot"], "SOURCE_MISMATCH")
    raw = policy.stable(home / "research" / "snapshots" / key, wire.SOURCE)
    wire.unpack(manifest, raw)


def outputs(db: sqlite3.Connection, entry: Record, row: Record) -> None:
    sub = entry["submission"]
    cursors = entry["copies"]
    stored = {
        r[0]
        for r in db.execute(
            "SELECT DISTINCT name FROM research_segments WHERE run=?", (sub["run"],)
        )
    }
    require(stored <= set(cursors), "CURSOR_CORRUPT")
    verified = set()
    size = 0
    for name, cursor in cursors.items():
        codec.fields(cursor, "offset available sha256 identity verified synced_at")
        codec.sha(cursor["identity"])
        codec.timestamp(cursor["synced_at"])
        require(type(cursor["verified"]) is bool, "CURSOR_CORRUPT")
        scan = segments.inspect(db, entry, name, stop=0, check_prefix=True)
        codec.integer(cursor["available"], scan.size, wire.STREAM)
        size += scan.size
        if cursor["verified"]:
            verified.add(name)
    files = (entry["status"] or {}).get("files", [])
    if files:
        evidence.files(sub["contract"]["inputs"], files)
    remaining = {
        f["name"] for f in files if f["kind"] != "checkpoint" and not f["error"]
    } - verified
    row.update(
        verified=len(verified),
        local_bytes=size,
        partial=len(cursors) - len(verified),
        remaining=len(remaining),
        truncated=sum(f["truncated"] for f in files),
        checkpoints=sum(f["kind"] == "checkpoint" and not f["error"] for f in files),
        unavailable=sum(bool(f["error"]) for f in files),
    )


def attempt(
    home: Path,
    db: sqlite3.Connection,
    key: str,
    deployments: dict[str, tuple[Record | None, Record]],
    at: str,
) -> Record:
    issues: list[str] = []
    row: Record = dict(
        run=None,
        phase=None,
        host=None,
        issues=issues,
        reconcile=False,
        verified=0,
        partial=0,
        remaining=0,
        truncated=0,
        checkpoints=0,
        unavailable=0,
        local_bytes=0,
    )
    try:
        codec.uuid(key)
        row["run"] = key
        plan, entry = records.replay(db, key)
        check(issues, "STATE_HISTORY", lambda: records.history(db, plan, entry))
        row.update(
            phase=entry["phase"],
            host=ref("node", plan["placement"]["host"]),
            reconcile=limits.uncertain(entry, at),
        )
        item, storage = deployments.get(plan["deployment"], (None, {}))
        if item is None:
            issues.append("DEPLOYMENT_MISSING")
        else:
            if storage["issues"]:
                issues.append("RUNNER_REVIEW")
            check(issues, "PLACEMENT_MISMATCH", lambda: deployment.association(plan, item))
            check(issues, "APPROVAL_RECORD", lambda: approval(db, home, entry, item))
        check(issues, "SEND_FENCE", lambda: preflight(entry, plan["contract"]))
        check(issues, "SNAPSHOT_UNAVAILABLE", lambda: source(home, plan))
        if "refusal" in entry:
            try:
                archived_refusal(home, db, plan, entry)
            except Problem as exc:
                issues.append(exc.code)
        check(issues, "OUTPUT_CHANGED", lambda: outputs(db, entry, row))
    except DAMAGED:
        issues.append("LEDGER_CONFLICT")
    return row


def plan_inventory(db: sqlite3.Connection) -> Record:
    reserved = set(fences.reservations(db))
    used: set[str] = set()
    matrices: set[str] = set()
    closed = fences.closures(db)
    previous = {nxt: key for key, nxt in closed.items() if nxt is not None}
    actor = ledger.actor()
    total = 0
    for key, run, sha, raw in db.execute("SELECT id,run,digest,body FROM research_plans"):
        codec.uuid(key)
        codec.uuid(run)
        plan = records.checked_plan(key, run, sha, raw, actor)
        fences.planned(db, key, sha, actor)
        if "matrix" in plan:
            matrices.add(matrix_design.link(plan)["id"])
        require(plan.get("previous_plan") == previous.get(key), "CLOSURE_HISTORY", 5)
        if run in reserved:
            require(key not in closed, "CLOSURE_HISTORY", 5)
            require(run not in used, "PLAN_HISTORY", 5)
            used.add(run)
        total += 1
    count = db.execute("SELECT count(*) FROM audit WHERE operation='research-plan'").fetchone()[0]
    require(used == reserved and count == total, "PLAN_HISTORY", 5)
    for group in sorted(matrices):
        matrix_history.inspect(db, group, closed, reserved)
    linked = db.execute("SELECT count(*) FROM research_runs").fetchone()[0]
    return dict(total=total, linked=linked, closed=len(closed), open=total - linked - len(closed))


def verify(home: Path, run: str | None = None) -> Record:
    home = home.absolute()
    if run is not None:
        codec.uuid(run)
    at = codec.now()
    issues: list[str] = []
    plans = None
    downloads = dict(verified=0, partial=0, bytes=0)
    with offline.view(home) as db:
        if db.execute("PRAGMA quick_check(1)").fetchone() != ("ok",):
            raise Problem("LEDGER_CONFLICT", 5)
        current = policy.hash_bytes(deployment.archive())
        bootstrap = digest(deployment.command())
        if run is None:
            keys = [r[0] for r in db.execute("SELECT id FROM research_runs ORDER BY rowid DESC")]
            try:
                plans = plan_inventory(db)
            except DAMAGED as exc:
                reason = exc.code if isinstance(exc, Problem) else ""
                issues.append(
                    reason
                    if reason in ("CLOSURE_HISTORY", "RESERVATION_HISTORY")
                    else "PLAN_HISTORY"
                )
            if organization.read(db, None) is None:
                issues.append("ANNOTATION_HISTORY")
            if sync_tasks.inventory(db) is None:
                issues.append("SYNC_HISTORY")
            check(issues, "STORAGE_BUDGET_HISTORY", lambda: storage_budget.policies(db))
            check(issues, "DEPLOYMENT_CHANGED", lambda: deployment.installations(db))
            check(
                issues,
                "MEASUREMENT_CONFLICT",
                lambda: usage.measurements(db, verify_coverage=True),
            )
            installations = [r[0] for r in db.execute("SELECT id FROM research_deployments")]
            if db.execute(
                "SELECT 1 FROM research_segments s LEFT JOIN research_runs r ON s.run=r.id "
                "WHERE r.id IS NULL LIMIT 1"
            ).fetchone():
                issues.append("ORPHAN_SEGMENTS")
        else:
            keys = [run]
            if not db.execute("SELECT 1 FROM research_runs WHERE id=?", (run,)).fetchone():
                fences.missing(db, run)
                raise Problem("UNKNOWN_RESEARCH_RUN", 3)
            try:
                plan, _ = records.replay(db, run)
                installations = [plan["deployment"]]
            except DAMAGED:
                installations = []
        try:
            for obj, trace in object_ledger.traces(db).items():
                if run is not None and run != trace.run:
                    continue
                _, entry, item, _ = object_transfer.selected(db, trace.run, obj)
                trace.verify(home)
                if trace.checksum:
                    try:
                        reference = checkpoint_claim.expected(db, entry, item)
                        checkpoint_claim.compare(reference, trace.checksum)
                    except Problem as exc:
                        if exc.code not in ("CHECKPOINT_MISMATCH", "CHECKPOINT_DECLARATION"):
                            raise
                        issues.append(exc.code)
                    downloads["verified"] += 1
                elif trace.parts:
                    downloads["partial"] += 1
                downloads["bytes"] += trace.offset
        except DAMAGED:
            issues.append("OBJECT_EVIDENCE")
        installs = {k: runner(home, db, k, current, bootstrap) for k in installations}
        items = [attempt(home, db, k, installs, at) for k in keys]
        runners = [v for _, v in installs.values()]
    fields = (
        "verified",
        "partial",
        "local_bytes",
        "remaining",
        "truncated",
        "checkpoints",
        "unavailable",
    )
    return dict(
        ok=not issues and not any(r["issues"] for r in runners + items),
        at=at,
        issues=issues,
        plans=plans,
        downloads=downloads,
        runner_sha256=current,
        runners=runners,
        runs=items,
        totals={name: sum(r[name] for r in items) for name in fields},
    )
