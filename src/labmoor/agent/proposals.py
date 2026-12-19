"""An MCP proposal confers no authority. Only the paired operator can decide it."""

from __future__ import annotations

import sqlite3
from pathlib import Path

from .. import state
from ..execution import codec, ledger
from ..private import Record, digest, require
from ..research import access, actions, offline, records, sync_tasks
from ..research.exposure import Catalog
from . import grants, queries, receipts

TOOLS = {"request_status", "request_sync", "list_requests"}
STATES = ("PENDING", "EXPIRED", "DECLINED", "APPROVED", "RETURNED", "CHECK_REQUIRED")


def history(db: sqlite3.Connection, key: str) -> list[Record]:
    rows = receipts.history(db, key, receipts.REQUEST)
    for i, r in enumerate(rows, 1):
        codec.fields(r, "operation run object issued expires id stamp")
        codec.uuid(r["id"])
        codec.sha(r["stamp"])
        codec.timestamp(r["issued"])
        codec.timestamp(r["expires"])
        require(r["operation"] in ("status", "sync"), "AGENT_HISTORY", 5)
        r.update(number=i, state="PENDING")
    for decision in receipts.history(db, key, receipts.DECISION):
        codec.fields(decision, "number stamp state")
        codec.integer(decision["number"], 1, len(rows))
        row = rows[decision["number"] - 1]
        valid = {"PENDING": ("APPROVED", "DECLINED"), "APPROVED": ("RETURNED", "CHECK_REQUIRED")}
        require(
            decision["stamp"] == row["stamp"] and decision["state"] in valid.get(row["state"], ()),
            "AGENT_HISTORY",
            5,
        )
        row["state"] = decision["state"]
    now = state.now().isoformat()
    for row in rows:
        if row["state"] == "PENDING" and not row["issued"] <= now < row["expires"]:
            row["state"] = "EXPIRED"
    return rows


def public(row: Record) -> Record:
    return queries.pick(row, "number", "operation", "run", "object", "issued", "expires", "state")


def parameters(home: Path, scope: Record, run: int, index: int | None) -> Record:
    require(scope.get("request") is True, "NOT_SHARED", 3)
    with offline.view(home) as db:
        plan, entry = queries.experiment(db, scope, run)
        args = dict(run=plan["run"])
        if index is not None:
            cat = Catalog(home)
            tasks = sync_tasks.inventory(db)
            require(tasks is not None, "LOCAL_UNAVAILABLE", 3)
            rows = sync_tasks.objects(cat, entry, tasks)
            require(1 <= index <= len(rows), "NOT_SHARED", 3)
            row = rows[index - 1]
            if row["kind"] == "log":
                require(run in scope["logs"], "NOT_SHARED", 3)
            require(
                row["can_read"] and not row["verified"] and not row["download"],
                "SYNC_UNAVAILABLE",
                3,
            )
            name = sync_tasks.identities(entry)[row["key"]]
            require(cat.clean(name), "SYNC_UNAVAILABLE", 3)
            args["names"] = [name]
        return args


def origin(key: str, number: int) -> Record:
    return dict(share=receipts.handle(key), number=number)


def invoke(home: Path, key: str, scope: Record, name: str, args: Record) -> Record:
    require(scope.get("request") is True and name in TOOLS, "NOT_SHARED", 3)
    if name == "list_requests":
        with offline.view(home) as db:
            items = [public(x) for x in history(db, key)]
        return dict(items=items, remaining=receipts.LIMIT - len(items))
    op = "sync" if name == "request_sync" else "status"
    run, index = args["run"], args.get("object")
    require((op == "status") == (index is None), "INVALID_ARGUMENTS", 3)
    with access.writer(home):
        require(grants.load(home, key) == scope, "SHARE_CHANGED", 3)
        params = parameters(home, scope, run, index)
        with offline.view(home) as db:
            prior = history(db, key)
        pending = next(
            (
                r
                for r in prior
                if r["run"] == run and r["object"] == index and r["state"] == "PENDING"
            ),
            None,
        )
        if pending:
            rebuild(home, key, scope, pending)
            return dict(item=public(pending), remaining=receipts.LIMIT - len(prior))
        require(len(prior) < receipts.LIMIT, "SHARE_LIMIT", 3)
        review = actions.preview(home, op, params)
        review["expires"] = min(review["expires"], scope["expires"])
        review["agent"] = origin(key, len(prior) + 1)
        body = dict(
            operation=op,
            run=run,
            object=index,
            stamp=digest(review),
            **queries.pick(review, "id", "issued", "expires"),
        )
        with records.transaction(home) as db:
            number = receipts.save(db, key, receipts.REQUEST, body)
            require(
                number == len(prior) + 1 and grants.load(home, key) == scope, "SHARE_CHANGED", 3
            )
            return dict(item=public(history(db, key)[-1]), remaining=receipts.LIMIT - number)


def rebuild(home: Path, key: str, scope: Record, row: Record) -> Record:
    require(row["state"] == "PENDING", "APPROVAL_CLOSED", 3)
    params = parameters(home, scope, row["run"], row["object"])
    review = dict(
        request=actions.request(home, row["operation"], params),
        operator=ledger.actor(),
        home=str(home.absolute()),
        agent=origin(key, row["number"]),
        **queries.pick(row, "id", "issued", "expires"),
    )
    require(digest(review) == row["stamp"], "REVIEW_REQUIRED", 3)
    return review


def pending(db: sqlite3.Connection, key: str, number: int) -> Record:
    rows = history(db, key)
    codec.integer(number, 1, len(rows))
    row = rows[number - 1]
    require(row["state"] == "PENDING", "APPROVAL_CLOSED", 3)
    return row


def decide(home: Path, key: str, number: int, decision: str, review: Record | None = None) -> None:
    """The decision commits once under the same writer lock as revocation."""
    with access.writer(home):
        scope = grants.load(home, key)
        with offline.view(home) as db:
            row = pending(db, key, number)
        if decision == "APPROVED":
            require(
                review
                and digest(review) == row["stamp"]
                and rebuild(home, key, scope, row) == review,
                "REVIEW_REQUIRED",
                3,
            )
        else:
            require(decision == "DECLINED" and review is None, "INVALID_REQUEST", 3)
        with records.transaction(home) as db:
            require(
                grants.load(home, key) == scope and pending(db, key, number) == row,
                "REVIEW_REQUIRED",
                3,
            )
            receipts.save(
                db, key, receipts.DECISION, dict(number=number, stamp=row["stamp"], state=decision)
            )


def execute(home: Path, key: str, review: Record, approval: actions.Decision) -> Record:
    number = review["agent"]["number"]
    require(
        approval.review == digest(review) and review["agent"] == origin(key, number),
        "APPROVAL_MISMATCH",
        3,
    )
    decide(home, key, number, "APPROVED", review)
    outcome = "CHECK_REQUIRED"
    try:
        result = actions.perform(home, review, approval)
        outcome = "RETURNED"
        return result
    finally:
        # Losing the final receipt leaves APPROVED, never another pending proposal.
        with records.transaction(home) as db:
            receipts.save(
                db, key, receipts.DECISION, dict(number=number, stamp=digest(review), state=outcome)
            )
