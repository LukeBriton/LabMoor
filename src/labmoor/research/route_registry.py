"""Controller-private, direct SSH alternatives. A route never enters the scheduler inventory."""

from __future__ import annotations

import ipaddress
import os
import re
import sqlite3
from contextlib import nullcontext
from dataclasses import asdict
from datetime import UTC, datetime, timedelta
from pathlib import Path

from .. import inventory, state
from ..execution import codec, controller, ledger
from ..inventory import Host, local_path
from ..private import Problem, Record, decode, digest, encode, require
from ..snapshot import policy
from . import access, deployment, offline, records, verification

NETWORKS = ("native", "institution-vpn", "external-overlay")
REGISTER = "route-register-v1"
RETIRE = "route-retire-v1"
MAX_RECORDS = 128
PER_DEPLOYMENT = 8


def folder(home: Path) -> Path:
    return home.absolute() / "research" / "routes"


def owner(home: Path) -> str:
    return digest([str(home.absolute()), ledger.actor()])


def endpoint(host: Host) -> tuple[str, int]:
    try:
        address = str(ipaddress.ip_address(host.address))
    except ValueError:
        address = host.address.casefold()
    return address, host.port


def stored(home: Path, key: str) -> Record:
    codec.sha(key)
    root = folder(home)
    policy.tree(root)
    raw = policy.stable(root / (key + ".json"), 16384)
    body = decode(raw, "ROUTE_CHANGED")
    codec.fields(body, "version owner primary deployment host alternate priority network")
    require(
        raw == encode(body)
        and digest(body) == key
        and body["owner"] == owner(home)
        and body["version"] == 1
        and body["network"] in NETWORKS,
        "ROUTE_CHANGED",
        3,
    )
    codec.integer(body["priority"], 1, 99)
    for field in ("primary", "deployment", "alternate"):
        codec.sha(body[field])
    Host(**body["host"])
    return body


def entries(db: sqlite3.Connection, home: Path) -> dict[str, Record]:
    rows = db.execute(
        "SELECT actor,subject,operation,outcome FROM audit WHERE operation IN (?,?) "
        "ORDER BY rowid LIMIT ?",
        (REGISTER, RETIRE, MAX_RECORDS * 2 + 1),
    )
    catalog: dict[str, Record] = {}
    actor = ledger.actor()
    for op, key, action, binding in rows:
        require(op == actor, "ROUTE_HISTORY", 5)
        if action == REGISTER:
            require(key not in catalog and len(catalog) < MAX_RECORDS, "ROUTE_HISTORY", 5)
            item = stored(home, key)
            require(binding == item["deployment"], "ROUTE_HISTORY", 5)
            catalog[key] = dict(item, retired=False)
        else:
            require(
                key in catalog
                and not catalog[key]["retired"]
                and binding == catalog[key]["deployment"],
                "ROUTE_HISTORY",
                5,
            )
            catalog[key]["retired"] = True
    return catalog


def protected(home: Path) -> list[Path]:
    """Keep credentials protected from source selection even after a route is retired."""
    try:
        with offline.view(home) as db:
            return [
                local_path(row["host"][k])
                for row in entries(db, home).values()
                for k in ("identity_file", "known_hosts")
            ]
    except Problem as exc:
        if exc.code in ("LEDGER_MISSING", "RESEARCH_LEDGER_MISSING") and not os.path.lexists(
            folder(home)
        ):
            return []
        raise


def same_file(a: Path, b: Path) -> bool:
    return a == b or (a.exists() and b.exists() and a.samefile(b))


def pinned(home: Path, original: Host, host: Host, others: list[Host]) -> str:
    """Independent trust must be an explicit single-destination OpenSSH file."""
    nodes = inventory.inventory(home)
    require(
        host.id == original.id
        and host.user == original.user
        and host.alias.lower() != original.alias.lower(),
        "ROUTE_ACCOUNT",
        3,
    )
    require(all(endpoint(host) != endpoint(old) for old in nodes), "DUPLICATE_ROUTE", 3)
    trust = local_path(host.known_hosts)
    key = local_path(host.identity_file)
    for file in (trust, key):
        policy.tree(file.parent)
        policy.plain(file)
    for existing in [*nodes, *others]:
        for value in (existing.identity_file, existing.known_hosts):
            require(not same_file(trust, local_path(value)), "ROUTE_TRUST", 3)
        require(not same_file(key, local_path(existing.known_hosts)), "ROUTE_TRUST", 3)
    require(not same_file(trust, key), "ROUTE_TRUST", 3)
    expected = host.address.lower() if host.port == 22 else f"[{host.address.lower()}]:{host.port}"
    raw = inventory.trust_bytes(host, home)
    lines = [r.split() for r in raw.splitlines() if r.strip() and not r.lstrip().startswith(b"#")]
    require(
        1 <= len(lines) <= 8
        and all(
            len(parts) >= 3
            and parts[0].lower() == expected.encode("ascii")
            and re.fullmatch(rb"ssh-ed25519|ssh-rsa|ecdsa-sha2-nistp(?:256|384|521)", parts[1])
            and re.fullmatch(rb"[A-Za-z0-9+/]{32,4096}={0,2}", parts[2])
            for parts in lines
        ),
        "ROUTE_TRUST",
        3,
    )
    bound = controller.binding(home, host, "0" * 64)
    require(raw == inventory.trust_bytes(host, home), "ROUTE_TRUST", 3)
    return bound


def resolve(home: Path, db: sqlite3.Connection, key: str, install: Record) -> Host:
    codec.sha(key)
    catalog = entries(db, home)
    item = catalog.get(key)
    require(item and not item["retired"], "ROUTE_UNAVAILABLE", 3)
    assert item
    require(
        item["deployment"] == digest(install) and item["primary"] == install["binding"],
        "DEPLOYMENT_CHANGED",
        3,
    )
    host = Host(**item["host"])
    original = deployment.original(home, install)
    others = [Host(**v["host"]) for k, v in catalog.items() if k != key]
    require(pinned(home, original, host, others) == item["alternate"], "ROUTE_CHANGED", 3)
    return host


def confirmation(action: str, key: str, confirm: str | None) -> str:
    at = state.now()
    if confirm is not None:
        require(re.fullmatch(r"[0-9]{10}\.[a-f0-9]{64}", confirm), "REVIEW_REQUIRED", 3)
        at = datetime.fromtimestamp(int(confirm[:10]), UTC)
    stamp = digest([action, key, ledger.actor(), at.isoformat()])
    value = f"{int(at.timestamp())}.{stamp}"
    require(confirm is None or value == confirm, "REVIEW_REQUIRED", 3)
    require(at <= state.now() < at + timedelta(minutes=5), "APPROVAL_EXPIRED", 3)
    return value


def register(
    home: Path, run: str, config: Path, alias: str, network: str, priority: int, confirm: str | None
) -> Record:
    codec.uuid(run)
    codec.integer(priority, 1, 99)
    require(network in NETWORKS, "INVALID_ROUTE", 3)
    mode = "external-overlay" if network == "external-overlay" else "native"
    with access.writer(home) if confirm is not None else nullcontext():
        with offline.view(home) as db:
            plan, entry = records.load(db, run)
            require(entry["phase"] not in ("NOT_SENT", "PREPARING"), "NOT_SUBMITTED", 3)
            install = deployment.load(db, plan["deployment"])
            deployment.association(plan, install)
            original = deployment.original(home, install)
            verification.archive(home, install)
            catalog = entries(db, home)
        require(len(catalog) < MAX_RECORDS, "ROUTE_LIMIT", 3)
        others = [Host(**v["host"]) for v in catalog.values()]
        path = config.absolute()
        policy.tree(path.parent)
        policy.plain(path)
        for node in [*inventory.inventory(home), *others]:
            require(not same_file(path, local_path(node.identity_file)), "PROTECTED_FILE", 3)
        host = inventory.import_ssh(
            path, alias, original.id, original.name, mode, explicit_trust=True
        )
        active = [v for v in catalog.values() if not v["retired"]]
        require(
            sum(v["deployment"] == digest(install) for v in active) < PER_DEPLOYMENT,
            "ROUTE_LIMIT",
            3,
        )
        require(
            not any(endpoint(host) == endpoint(Host(**v["host"])) for v in active),
            "DUPLICATE_ROUTE",
            3,
        )
        alternate = pinned(home, original, host, others)
        body = dict(
            version=1,
            owner=owner(home),
            host=asdict(host),
            primary=install["binding"],
            alternate=alternate,
            deployment=digest(install),
            priority=priority,
            network=network,
        )
        key = digest(body)
        require(key not in catalog, "DUPLICATE_ROUTE", 3)
        ticket = confirmation(REGISTER, key, confirm)
        if confirm is not None:
            dest = policy.folder(home.absolute(), "research", "routes") / (key + ".json")
            if not os.path.lexists(dest):
                policy.publish(dest, encode(body))
            require(stored(home, key) == body, "ROUTE_CHANGED", 3)
            with records.transaction(home) as db:
                require(entries(db, home) == catalog, "REVIEW_REQUIRED", 3)
                ledger.audit(db, key, REGISTER, body["deployment"])
        return dict(
            saved=confirm is not None,
            route=key,
            confirm=ticket if confirm is None else None,
            run=run,
            network=network,
            priority=priority,
            primary=body["primary"],
            alternate=alternate,
            deployment=body["deployment"],
            verified=False,
        )


def retire(home: Path, key: str, confirm: str | None) -> Record:
    codec.sha(key)
    with access.writer(home) if confirm is not None else nullcontext():
        with offline.view(home) as db:
            item = entries(db, home).get(key)
        require(item and not item["retired"], "ROUTE_UNAVAILABLE", 3)
        assert item
        ticket = confirmation(RETIRE, key, confirm)
        if confirm is not None:
            with records.transaction(home) as db:
                ledger.audit(db, key, RETIRE, item["deployment"])
        return dict(
            retired=confirm is not None,
            route=key,
            network=item["network"],
            confirm=ticket if confirm is None else None,
        )
