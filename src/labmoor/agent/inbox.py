"""Bounded local projection for the paired operator. Never send sharing keys to a browser."""

from __future__ import annotations

import os
import re
import sqlite3
from pathlib import Path

from .. import state
from ..execution import codec
from ..private import Problem, Record, require
from ..research import offline, records, views
from ..research import protocol as wire
from ..research.exposure import Catalog, ref
from ..snapshot import policy
from . import grants, prepare, proposals, receipts, study_inbox

PAGE = 4
SCAN = 8192


def candidates(home: Path) -> list[str]:
    root = grants.folder(home)
    if not os.path.lexists(root):
        return []
    policy.tree(root)
    pairs = []
    with os.scandir(root) as source:
        for i, entry in enumerate(source):
            require(i < SCAN, "SHARE_DIRECTORY_LIMIT", 3)
            if re.fullmatch("[0-9a-f]{64}[.]json", entry.name):
                pairs.append((entry.stat(follow_symlinks=False).st_mtime_ns, entry.name[:-5]))
    return [key for _, key in sorted(pairs, reverse=True)]


def resolve(home: Path, share: str) -> str:
    codec.sha(share)
    for key in candidates(home):
        if receipts.handle(key) == share:
            return key
    raise Problem("UNKNOWN_SHARE", 3)


def card(home: Path, key: str, at: str) -> Record:
    scope = grants.load(home, key, active=False)
    closed = os.path.lexists(grants.folder(home) / (key + ".closed"))
    status = (
        "CLOSED" if closed else "ACTIVE" if scope["created"] <= at < scope["expires"] else "EXPIRED"
    )
    requests = []
    drafts = []
    if scope.get("request") or scope.get("prepare"):
        with offline.view(home) as db:
            if scope.get("request"):
                requests = [proposals.public(r) for r in proposals.history(db, key)]
            if scope.get("prepare"):
                drafts = prepare.drafts(db, key, scope, local=True)
    return dict(
        share=receipts.handle(key),
        state=status,
        scope=grants.summary(scope),
        runs=[row["value"] for row in scope["runs"]],
        hosts=[ref("node", row["value"]) for row in scope["hosts"]],
        requests=requests,
        drafts=drafts,
    )


def listing(home: Path, page: int) -> Record:
    codec.integer(page, 0, SCAN // PAGE)
    keys = candidates(home)
    at = state.now().isoformat()
    start = page * PAGE
    cards = []
    problems = 0
    expires = []
    for key in keys[start : start + PAGE]:
        try:
            row = card(home, key, at)
        except (Problem, OSError, sqlite3.Error, KeyError, TypeError, ValueError, RecursionError):
            problems += 1
            continue
        cards.append(row)
        if row["state"] == "ACTIVE":
            expires.append(row["scope"]["expires"])
            expires.extend(r["expires"] for r in row["requests"] if r["state"] == "PENDING")
    studies = study_inbox.page(home, start, PAGE, at)
    for study in studies["rows"]:
        if study["state"] == "ACTIVE":
            expires.extend(v for v in (study["expires"], study["launch_before"]) if v and v > at)
    return dict(
        studies=studies,
        items=cards,
        problems=problems,
        page=page,
        more=start + PAGE < len(keys) or studies["more"],
        total=len(keys),
        next_change=min(expires, default=None),
    )


def review(home: Path, share: str, number: int) -> tuple[Record, Record]:
    key = resolve(home, share)
    scope = grants.load(home, key)
    with offline.view(home) as db:
        row = proposals.pending(db, key, number)
    item = proposals.rebuild(home, key, scope, row)
    show = views.review(Catalog(home), item)
    require(grants.load(home, key) == scope, "SHARE_CHANGED", 3)
    reads = item["request"]["details"].get("reads")
    if reads:
        show["agent_read"] = dict(offset=reads[0]["offset"], bytes=wire.CHUNK)
    return item, dict(show, agent=item["agent"])


def draft(home: Path, share: str, number: int) -> Record:
    key = resolve(home, share)
    scope = grants.load(home, key, active=False)
    with offline.view(home) as db:
        rows = prepare.drafts(db, key, scope, local=True)
        codec.integer(number, 1, len(rows))
        row = rows[number - 1]
        require(row["state"] == "DRAFT", "APPROVAL_CLOSED", 3)
        plan = records.plan(db, row["plan"])
        records.open_plan(db, plan["id"])
        return views.preview(Catalog(home), plan)
