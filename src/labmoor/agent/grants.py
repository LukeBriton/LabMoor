"""Controller-local, revocable live sharing. No SSH permission or model-visible credentials."""

from __future__ import annotations

import os
import re
import secrets
import sqlite3
from contextlib import nullcontext
from dataclasses import asdict
from datetime import UTC, datetime, timedelta
from pathlib import Path

from .. import state
from ..execution import codec, ledger
from ..inventory import token
from ..private import Record, decode, digest, encode, require
from ..research import access, input_review, offline, project_scope, records, workspace
from ..research.exposure import Catalog
from ..snapshot import policy
from . import briefs

MAX_RUNS = 24
MAX_NODES = 12
MAX_PROJECTS = 12
SIZE = 16384
WINDOW = timedelta(minutes=5)


def folder(home: Path) -> Path:
    return home.absolute() / "research" / "shares"


def binding(db: sqlite3.Connection, cat: Catalog, kind: str, value: str) -> str:
    if kind == "runs":
        codec.uuid(value)
        plan, entry = records.load(db, value)
        return digest([records.plan_digest(plan), entry["submission_digest"]])
    token(value)
    if kind == "hosts":
        matched = [node for node in cat.nodes if node.id == value]
        require(len(matched) == 1, "UNKNOWN_HOST", 3)
        return digest([asdict(matched[0]), input_review.audited(db, cat, value)[0]])
    require(kind == "projects" and cat.clean(value), "INVALID_SHARE", 3)
    project = workspace.stored(cat.home, "projects", value)
    require(all(cat.clean(f) for f in project["files"]), "PRIVATE_INPUT", 3)
    seal = digest(project)
    require(project_scope.current(db, value, ledger.actor(), seal), "SHARE_CHANGED", 3)
    return seal


def limits(data: Record) -> None:
    base = "version owner nonce created expires runs hosts projects logs metrics"
    editable = data.get("version") == 2
    codec.fields(data, base + (" prepare request" if editable else ""))
    codec.integer(data["version"], 1, 2)
    if editable:
        require(
            type(data["prepare"]) is bool
            and type(data["request"]) is bool
            and data["runs"]
            and (data["prepare"] or data["request"]),
            "INVALID_SHARE",
            3,
        )
    codec.sha(data["owner"])
    codec.sha(data["nonce"])
    for field in ("created", "expires"):
        codec.timestamp(data[field])
    elapsed = datetime.fromisoformat(data["expires"]) - datetime.fromisoformat(data["created"])
    require(timedelta(minutes=1) <= elapsed <= timedelta(hours=1), "INVALID_SHARE", 3)
    for kind, cap in (("runs", MAX_RUNS), ("hosts", MAX_NODES), ("projects", MAX_PROJECTS)):
        items = data[kind]
        require(type(items) is list and len(items) <= cap, "INVALID_SHARE", 3)
        for item in items:
            codec.fields(item, "value binding")
            codec.sha(item["binding"])
            if kind == "runs":
                codec.uuid(item["value"])
            else:
                token(item["value"])
        require(len({i["value"] for i in items}) == len(items), "DUPLICATE_SELECTION", 3)
    require(data["runs"] or data["hosts"] or data["projects"], "INVALID_SHARE", 3)
    require(
        type(data["metrics"]) is bool and (not data["metrics"] or data["runs"]), "INVALID_SHARE", 3
    )
    require(type(data["logs"]) is list and len(data["logs"]) <= MAX_RUNS, "INVALID_SHARE", 3)
    for index in data["logs"]:
        codec.integer(index, 1, len(data["runs"]))
    require(sorted(set(data["logs"])) == data["logs"], "INVALID_SHARE", 3)


def load(home: Path, key: str, *, active: bool = True) -> Record:
    codec.sha(key)
    path = folder(home)
    policy.tree(path)
    raw = policy.stable(path / (key + ".json"), SIZE)
    data = decode(raw, "INVALID_SHARE")
    require(
        digest(data) == key and encode(data) == raw and data.get("owner") == briefs.owner(home),
        "INVALID_SHARE",
        3,
    )
    limits(data)
    if active:
        require(not os.path.lexists(path / (key + ".closed")), "SHARE_CLOSED", 3)
        require(data["created"] <= state.now().isoformat() < data["expires"], "SHARE_EXPIRED", 3)
    return data


def summary(data: Record) -> Record:
    return dict(
        created=data["created"],
        expires=data["expires"],
        hosts=len(data["hosts"]),
        projects=len(data["projects"]),
        runs=len(data["runs"]),
        logs=data["logs"],
        metrics=data["metrics"],
        prepare=data.get("prepare", False),
        request=data.get("request", False),
    )


def review(
    home: Path,
    *,
    runs: list[str],
    hosts: list[str],
    projects: list[str],
    logs: list[str],
    metrics: bool,
    minutes: int,
    confirm: str | None,
    prepare: bool = False,
    request: bool = False,
) -> Record:
    codec.integer(minutes, 1, 60)
    selections = dict(runs=runs, hosts=hosts, projects=projects)
    require(
        all(type(v) is list and len(v) <= MAX_RUNS for v in (*selections.values(), logs)),
        "INVALID_SHARE",
        3,
    )
    require(
        len(hosts) <= MAX_NODES and len(projects) <= MAX_PROJECTS and set(logs) <= set(runs),
        "INVALID_SHARE",
        3,
    )
    now = state.now()
    if confirm is None:
        start = now
        nonce = secrets.token_hex(32)
    else:
        require(
            re.fullmatch(r"[0-9]{10}\.[a-f0-9]{64}\.[a-f0-9]{64}", confirm), "REVIEW_REQUIRED", 3
        )
        stamp, nonce, _ = confirm.split(".")
        start = datetime.fromtimestamp(int(stamp), UTC)
    expires = start + timedelta(minutes=minutes)
    until = min(expires, start + WINDOW)
    require(start <= now < until, "APPROVAL_EXPIRED", 3)
    data: Record = dict(
        version=1,
        owner=briefs.owner(home),
        created=start.isoformat(),
        expires=expires.isoformat(),
        nonce=nonce,
        metrics=metrics,
        logs=sorted(runs.index(key) + 1 for key in logs),
    )
    require(type(prepare) is bool and type(request) is bool, "INVALID_SHARE", 3)
    if prepare or request:
        data.update(version=2, prepare=prepare, request=request)
    with access.writer(home) if confirm is not None else nullcontext():
        cat = Catalog(home)
        with offline.view(home) if runs else offline.calls(home) as db:
            for kind, keys in selections.items():
                data[kind] = [dict(value=k, binding=binding(db, cat, kind, k)) for k in keys]
        limits(data)
        signature = f"{int(start.timestamp())}.{nonce}." + digest(["review-share-v1", data])
        if confirm is None:
            return dict(
                saved=False,
                preview=summary(data),
                confirm=signature,
                review_until=until.isoformat(),
                warning="LIVE_MODEL_DISCLOSURE",
                scope="EXPLICIT_ORDER_ONLY",
            )
        require(confirm == signature, "REVIEW_REQUIRED", 3)
        dest = policy.folder(home.absolute(), "research", "shares")
        key = digest(data)
        require(not os.path.lexists(dest / (key + ".closed")), "SHARE_CLOSED", 3)
        require(not os.path.lexists(dest / (key + ".json")), "REVIEW_CONSUMED", 3)
        require(start <= state.now() < until, "APPROVAL_EXPIRED", 3)
        raw = encode(data)
        require(len(raw) <= SIZE, "FILE_LIMIT", 5)
        policy.publish(dest / (key + ".json"), raw)
        require(load(home, key) == data, "INVALID_SHARE", 3)
    return dict(saved=True, share=key, expires=data["expires"])


def revoke(home: Path, key: str) -> Record:
    codec.sha(key)
    with access.writer(home):
        dest = folder(home)
        policy.tree(dest)
        closed = dest / (key + ".closed")
        if not os.path.lexists(closed):
            policy.plain(dest / (key + ".json"))
            policy.publish(closed, encode(dict(closed=codec.now())))
    return dict(closed=True)
