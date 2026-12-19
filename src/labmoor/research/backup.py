"""Explicit, local-only experiment record exports. No restore or authority import."""

from __future__ import annotations

import os
import re
import sqlite3
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

from .. import __version__, state
from ..execution import codec, ledger
from ..inventory import token
from ..private import Problem, Record, decode, digest, encode, local_file, require
from ..snapshot import policy
from . import backup_archive as archive
from . import compatibility, deployment, offline, records, route_registry, verification, workspace
from . import protocol as wire

FORMAT = "records-1"


def owner(home: Path) -> str:
    policy.tree(local_file(home))
    info = home.lstat()
    return digest([os.path.normcase(str(home)), info.st_dev, info.st_ino, ledger.actor()])


def registered(home: Path, db: sqlite3.Connection, protected: list[Path]) -> archive.Members:
    actor = ledger.actor()
    for kind in ("hosts", "projects"):
        latest = db.execute(
            "SELECT subject,outcome FROM audit WHERE rowid IN "
            "(SELECT max(rowid) FROM audit WHERE operation=? GROUP BY subject) "
            "ORDER BY subject LIMIT ?",
            ("research-" + kind, archive.FILES + 1),
        )
        for name, seal in latest:
            path = home / "research" / kind / (token(name) + ".json")
            workspace.source_stat(path, protected)
            raw = policy.stable(path, 262144)
            row = decode(raw)
            codec.fields(row, "name operator digest data")
            require(
                row["operator"] == actor
                and row["name"] == name
                and row["digest"] == digest(row["data"]) == seal
                and raw == encode(row),
                "ASSOCIATION_CHANGED",
                5,
            )
            yield f"{kind}/{digest(row)}.json", (raw,)
    for key, route in sorted(route_registry.entries(db, home).items()):
        route.pop("retired")
        require(digest(route) == key, "ROUTE_CHANGED", 5)
        yield f"routes/{key}.json", (encode(route),)


def sources(home: Path, db: sqlite3.Connection, protected: list[Path]) -> archive.Members:
    actor = ledger.actor()
    seen: set[str] = set()
    for key, run, seal, body, linked in db.execute(
        "SELECT p.id,p.run,p.digest,p.body,r.id FROM research_plans p "
        "LEFT JOIN research_runs r ON p.run=r.id ORDER BY p.rowid"
    ):
        plan = records.checked_plan(key, run, seal, body, actor)
        # A placement preview only records the manifest. Never reread a changed
        # working tree to invent the bytes of an unsubmitted historical plan.
        if linked is None and plan.get("draft_version") != 1:
            continue
        contract = plan["contract"]
        manifest = contract["inputs"]["manifest"] if contract else plan["waiting_manifest"]
        snapshot = wire.manifest(manifest)
        require(snapshot == plan["snapshot"], "SOURCE_MISMATCH", 5)
        if snapshot in seen:
            continue
        path = home / "research" / "snapshots" / snapshot
        try:
            workspace.source_stat(path, protected)
            raw = policy.stable(path, wire.SOURCE)
        except FileNotFoundError as exc:
            raise Problem("SOURCE_MISMATCH", 5) from exc
        wire.unpack(manifest, raw)
        seen.add(snapshot)
        yield f"sources/{snapshot}.bin", (raw,)
    for (ident,) in db.execute("SELECT id FROM research_deployments ORDER BY rowid"):
        current = deployment.load(db, ident)
        sha = current["target"]["runner"]
        codec.sha(sha)
        if sha in seen:
            continue
        path = home / "research" / "archives" / (sha + ".pyz")
        workspace.source_stat(path, protected)
        raw = policy.stable(path, 524288)
        require(policy.hash_bytes(raw) == sha, "ARCHIVE_MISMATCH", 5)
        seen.add(sha)
        yield f"runners/{sha}.pyz", (raw,)


def members(home: Path, db: sqlite3.Connection) -> archive.Members:
    protected = workspace.protected_files(home)
    path = compatibility.standalone(home)
    workspace.source_stat(path, protected)
    yield "ledger.sqlite3", archive.file(path, archive.LIMIT)
    yield from sources(home, db, protected)
    yield from registered(home, db, protected)
    compatibility.standalone(home)


def preview(home: Path, db: sqlite3.Connection, identity: str) -> Record:
    facts = compatibility.inspect(db)
    require(
        not db.execute("SELECT 1 FROM research_grants WHERE revoked IS NULL LIMIT 1").fetchone()
        and not db.execute(
            "SELECT 1 FROM research_calls WHERE finished IS NULL LIMIT 1"
        ).fetchone(),
        "AUTHORITY_UNSETTLED",
        3,
    )
    inventory = archive.inventory(members(home, db))
    require(verification.verify(home)["ok"], "LOCAL_CHECK_FAILED", 5)
    require(compatibility.identity(home) == identity, "CONTROLLER_CHANGED", 3)
    return dict(
        format=FORMAT,
        app=__version__,
        owner=owner(home),
        controller=identity,
        facts=facts,
        inventory=inventory,
    )


def summary(body: Record) -> Record:
    files = body["inventory"]["files"]
    return dict(
        controller_tag=body["controller"][:16],
        at=body["at"],
        version=body["app"],
        **body["facts"],
        files=len(files),
        sources=sum(k.startswith("sources/") for k in files),
        runners=sum(k.startswith("runners/") for k in files),
        bytes=body["inventory"]["bytes"],
        sensitive=True,
        includes_large_objects=False,
        restore=False,
        network=False,
    )


def private_folder(folder: Path) -> None:
    policy.tree(folder)
    if sys.platform != "win32":
        item = folder.stat()
        require(item.st_uid == os.getuid() and item.st_mode & 0o077 == 0, "UNSAFE_BACKUP", 3)


def prepare(home: Path, confirm: str | None) -> Record:
    home = local_file(home).absolute()
    key = compatibility.identity(home)
    with compatibility.closed(home, reserve=confirm is not None), offline.view(home) as db:
        body = preview(home, db, key)
        review = route_registry.confirmation(FORMAT, digest(body), confirm)
        at = datetime.fromtimestamp(int(review[:10]), UTC)
        body["at"] = at.isoformat()
        info = summary(body)
        if confirm is None:
            return dict(
                **info, saved=False, confirm=review, expires=(at + timedelta(minutes=5)).isoformat()
            )
        require(at <= state.now() < at + timedelta(minutes=5), "APPROVAL_EXPIRED", 3)
        folder = policy.folder(home, "research", "backups")
        private_folder(folder)
        result = archive.publish(folder, body, members(home, db))
        require(compatibility.identity(home) == key, "CONTROLLER_CHANGED", 3)
        return dict(**info, saved=True, key=result)


def verify(home: Path, key: str) -> Record:
    codec.sha(key)
    home = local_file(home).absolute()
    require(".." not in home.parts and home.parent != home, "INVALID_ROOT", 3)
    path = home / "research" / "backups" / (key + ".zip")
    private_folder(path.parent)
    body = archive.inspect(path, key)
    codec.fields(body, "format app owner controller facts inventory at")
    require(body["format"] == FORMAT and body["owner"] == owner(home), "BACKUP_BINDING", 3)
    require(
        isinstance(body["app"], str)
        and re.fullmatch(r"[0-9]+(?:[.][0-9]+){2}(?:[.]dev[0-9]+)?", body["app"]),
        "BACKUP_FORMAT",
        5,
    )
    codec.sha(body["controller"])
    codec.timestamp(body["at"])
    codec.fields(body["facts"], "schema runs deployments")
    require(body["facts"]["schema"] == 1, "LEDGER_VERSION", 3)
    for name in ("runs", "deployments"):
        codec.integer(body["facts"][name], 0, 2**63 - 1)
    try:
        same = compatibility.identity(home) == body["controller"]
    except (OSError, Problem):
        same = False
    return dict(**summary(body), key=key, verified=True, same_ledger_file=same)
