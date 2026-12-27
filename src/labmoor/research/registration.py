"""Private TOML registration and single-use handoff to an authenticated local workbench."""

from __future__ import annotations

import os
import sqlite3
from datetime import timedelta
from pathlib import Path

from ..execution import codec, controller, ledger
from ..inventory import token
from ..private import Record, decode, encode, local_file, require
from ..scheduling import spec
from . import access, configuration, offline, records, survey, workspace
from . import protocol as wire
from .exposure import Catalog, ref


def prepare(
    home: Path, path: Path, host: str | None, *, staged: bool, expected: str | None = None
) -> Record:
    source = workspace.from_toml(home, path)
    if expected is not None:
        # A changed TOML must not redirect even the local review to new files.
        require(wire.h("registration-config", source) == expected, "REGISTRATION_CHANGED", 3)
    config = dict(source)
    kind = "projects" if host is None else "hosts"
    key = token(config.get("project", "") if host is None else host)
    dest = workspace.directory(home, kind) / (key + ".json")
    existing = workspace.stored(home, kind, key) if os.path.lexists(dest) else {}
    if "labmoor_base" in config:
        require(
            existing
            and config.pop("labmoor_base") == configuration.revision(home, kind, key, existing),
            "CONFIG_STALE",
            3,
        )
    if host is not None:
        target = controller.target(home, key)
        from .. import operator_limits

        survey.validate(config, extended=True)
        operator_limits.check_directories(home, config)
        require(
            not existing or existing["target"]["root"] == config["root"],
            "ROOT_CHANGE_REQUIRES_REVIEW",
            3,
        )
        summary = dict(
            binding=access.endpoint(home, target),
            cooperative=sum(e["cooperative"] for e in config["environments"].values()),
            environments=len(config["environments"]),
            aliases=len(config["aliases"]),
            resources=len(config["resources"]),
            listings=len(config["catalog"]),
        )
    else:
        codec.fields(config, "project root files")
        root = local_file(Path(config["root"]))
        require(not staged or root.is_absolute(), "INVALID_ROOT", 3)
        project = dict(root=str(root.absolute()), files=config["files"])
        selected, _ = workspace.select(home, project, config["files"])
        summary = dict(
            snapshot=selected["snapshot"],
            files=len(config["files"]),
            bytes=selected["manifest"]["bytes"],
        )
    if existing:
        summary["changes"] = configuration.changes(existing, config, host is not None)
    return dict(
        kind=kind,
        name=key,
        home=str(home.absolute()),
        config=source,
        current=existing,
        summary=summary,
    )


def save(home: Path, review: Record) -> None:
    config = dict(review["config"])
    config.pop("labmoor_base", None)
    if review["kind"] == "hosts":
        workspace.associate(home, review["name"], config, install=review["current"].get("install"))
    else:
        data = dict(
            root=str(local_file(Path(config["root"])).absolute()), files=sorted(config["files"])
        )
        workspace.save(home, "projects", review["name"], data)


def table(db: sqlite3.Connection) -> None:
    ledger.ensure(db, "research_imports")


def slot(data: Record) -> str:
    return wire.h("registration-key", [ledger.actor(), data["kind"], data["name"]])


def register(
    home: Path, path: Path, host: str | None, *, confirm: str | None = None, stage: bool = False
) -> Record:
    require(not (stage and confirm is not None), "INVALID_REQUEST")
    with access.writer(home):
        path = local_file(path).absolute()
        review = prepare(home, path, host, staged=stage)
        stamp = wire.h("registration", review)
        summary = review["summary"]
        if confirm is not None:
            require(confirm == stamp, "REVIEW_REQUIRED", 3)
            with records.transaction(home) as db:
                table(db)
                db.execute("DELETE FROM research_imports WHERE slot=?", (slot(review),))
            save(home, review)
            return dict(saved=True, **summary)
        response = dict(saved=False, confirm=stamp, replaces=bool(review["current"]), **summary)
        if stage:
            created = codec.now()
            data = dict(
                id=codec.identifier(),
                operator=ledger.actor(),
                kind=review["kind"],
                name=review["name"],
                home=review["home"],
                path=str(path),
                expected=wire.h("registration-config", review["config"]),
                created=created,
                expires=(spec.timestamp(created) + timedelta(hours=1)).isoformat(),
                preview=response,
            )
            seal = wire.h("registration-request", data)
            with records.transaction(home) as db:
                table(db)
                db.execute(
                    "INSERT INTO research_imports VALUES(?,?,?,?) ON CONFLICT(slot) DO UPDATE SET "
                    "id=excluded.id, digest=excluded.digest, body=excluded.body",
                    (slot(data), data["id"], seal, encode(data)),
                )
                ledger.audit(db, data["id"], "research-stage", seal)
            return dict(response, staged=data["id"], expires=data["expires"])
        return response


def pending(home: Path, row: tuple[str, str, str, bytes]) -> Record:
    key, ident, seal, body = row
    data = decode(body)
    require(
        seal == wire.h("registration-request", data)
        and data["id"] == ident
        and data["operator"] == ledger.actor()
        and data["home"] == str(home.absolute())
        and key == slot(data),
        "REGISTRATION_CHANGED",
        3,
    )
    return data


def listing(db: sqlite3.Connection, cat: Catalog, at: str) -> list[Record]:
    if not offline.optional(db, "research_imports", "research-stage"):
        return []
    result = []
    for row in db.execute("SELECT slot,id,digest,body FROM research_imports ORDER BY rowid DESC"):
        data = pending(cat.home, row)
        if data["expires"] <= at:
            continue
        name = data["name"]
        is_host = data["kind"] == "hosts"
        keys = (
            ("cooperative", "environments", "aliases", "resources", "listings")
            if is_host
            else ("snapshot", "files", "bytes")
        )
        result.append(
            dict(
                id=data["id"],
                stamp=row[2],
                host=ref("node", name) if is_host else None,
                project=cat.title(name) if not is_host else None,
                created=data["created"],
                expires=data["expires"],
                changes=configuration.checked_counts(
                    data["preview"].get("changes"), is_host, extended=True
                ),
                **{k: data["preview"][k] for k in ("confirm", "replaces", *keys)},
            )
        )
    return result


def decide(home: Path, ident: str, stamp: str, decision: str) -> Record:
    codec.uuid(ident)
    codec.sha(stamp)
    require(decision in ("save", "dismiss"), "INVALID_REQUEST")
    with access.writer(home):
        with records.transaction(home) as db:
            table(db)
            row = db.execute(
                "SELECT slot,id,digest,body FROM research_imports WHERE id=?", (ident,)
            ).fetchone()
            require(row and row[2] == stamp, "REGISTRATION_CHANGED", 3)
            data = pending(home, row)
            require(data["expires"] > codec.now(), "REGISTRATION_EXPIRED", 3)
        if decision == "save":
            host = data["name"] if data["kind"] == "hosts" else None
            review = prepare(home, Path(data["path"]), host, staged=True, expected=data["expected"])
            require(
                wire.h("registration", review) == data["preview"]["confirm"],
                "REGISTRATION_CHANGED",
                3,
            )
        with records.transaction(home) as db:
            require(data["expires"] > codec.now(), "REGISTRATION_EXPIRED", 3)
            require(
                db.execute(
                    "DELETE FROM research_imports WHERE id=? AND digest=?", (ident, stamp)
                ).rowcount
                == 1,
                "REGISTRATION_CHANGED",
                3,
            )
            ledger.audit(db, ident, "research-registration-" + decision, stamp)
        if decision == "save":
            save(home, review)
        return dict(saved=decision == "save")
