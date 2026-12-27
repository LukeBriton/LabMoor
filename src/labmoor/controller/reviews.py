"""Explicit review requests and final closure of unconsumed plans."""

from __future__ import annotations

from ..execution import codec
from ..private import Problem, Record, digest, require
from . import continuation, grid_history, records, store, training
from . import review_history as history
from .identity import OPERATOR, fields, identifier, number
from .records import Scope
from .store import DB

ACTION = {"DECLINE": "REVIEW_DECLINED", "WITHDRAW": "APPROVAL_WITHDRAWN"}


def _filter(state: str, now: str) -> tuple[str, tuple[object, ...]]:
    """Narrow by project, effective state and latest decision before taking a page."""
    if state == "CONSUMED":
        return "p.state='CONSUMED'", ()
    if state in ("APPROVED", "EXPIRED"):
        condition = ">" if state == "APPROVED" else "<="
        return f"p.state='APPROVED' AND p.expires{condition}?", (now,)
    latest = (
        ("DRAFT", "APPROVAL_RESET")
        if state == "DRAFT"
        else tuple(k for k, v in history.SPECIAL.items() if v == state)
    )
    selected = ",".join("?" * len(latest))
    return (
        f"{history.LATEST} IN ({selected})",
        (*history.KINDS, *latest),
    )


def page(db: DB, scope: Scope, args: Record) -> Record:
    fields(args, "", "project before limit review_state plan")
    project = scope.select(args.get("project"))
    before = number(args.get("before", history.MAX_REVISION), 1, history.MAX_REVISION)
    limit = number(args.get("limit", 20), 1, 50)
    now = codec.now()
    sql = "SELECT p.rowid,p.id FROM plans AS p WHERE p.rowid<?"
    params: list[object] = [before]
    if project:
        sql += " AND p.project=?"
        params.append(project)
    if "plan" in args:
        sql += " AND p.id=?"
        params.append(identifier(args["plan"]))
    if "review_state" in args:
        state = args["review_state"]
        require(state in history.STATES, "INVALID_REQUEST")
        clause, values = _filter(state, now)
        sql += " AND " + clause
        params.extend(values)
    rows = db.execute(sql + " ORDER BY p.rowid DESC LIMIT ?", (*params, limit + 1)).fetchall()
    source = training.source() if rows and scope.actor == OPERATOR else None
    items = []
    templates: grid_history.Cache = {}
    for row in rows[:limit]:
        plan = records.plan_info(db, scope, row["id"])
        info = history.current(db, plan, now)
        grid_history.origin(db, plan, templates)
        status = info["status"]
        require("review_state" not in args or args["review_state"] == status, history.DAMAGED, 5)
        if status in history.TERMINAL:
            plan["state"] = status
        if scope.actor == OPERATOR:
            plan["review_blocker"] = continuation.review_blocker(plan, current=source)
        plan["review"] = info
        items.append(plan)
    return dict(items=items, next=rows[limit - 1]["rowid"] if len(rows) > limit else None)


def guard(db: DB, plan: Record, args: Record, *, approving: bool = False) -> Record:
    view = history.current(db, plan)
    grid_history.origin(db, plan, {})
    require(view["status"] != "CONSUMED", "ALREADY_CONSUMED", 3)
    require(view["status"] not in history.TERMINAL, "REVIEW_CLOSED", 3)
    if "revision" in args:
        revision = number(args["revision"], 1, history.MAX_REVISION)
        require(view["revision"] == revision, "REVIEW_CHANGED", 3)
    elif approving:
        require(view["status"] != "REQUESTED", "REVIEW_REQUIRED", 3)
    return view


def change(db: DB, scope: Scope, action: str, args: Record) -> Record:
    requesting = action == "review-request"
    require(requesting or action == "review-close", "UNSUPPORTED_OPERATION")
    if not requesting:
        require(scope == Scope(), "PERMISSION_DENIED", 3)
    fields(args, "plan digest revision " + ("intent" if requesting else "decision reason"))
    plan = records.plan_info(db, scope, args["plan"])
    if scope.actor != OPERATOR:
        require(
            scope.role in ("prepare", "execute") and scope.actor == plan["actor"],
            "PERMISSION_DENIED",
            3,
        )
    require(plan["digest"] == args["digest"], "INPUT_CHANGED", 3)
    view = guard(db, plan, args)
    if requesting:
        kind, choice = "REVIEW_REQUESTED", args["intent"]
        require(choice in history.INTENTS, "INVALID_REQUEST")
        require(view["status"] == "DRAFT", "REVIEW_CONFLICT", 3)
        blocker = continuation.review_blocker(plan)
        if blocker:
            raise Problem(blocker, 3)
    else:
        decision, choice = args["decision"], args["reason"]
        require(
            isinstance(decision, str) and decision in ACTION and choice in history.REASONS,
            "INVALID_REQUEST",
        )
        kind = ACTION[decision]
        allowed = ("DRAFT", "REQUESTED") if decision == "DECLINE" else ("APPROVED", "EXPIRED")
        require(view["status"] in allowed, "REVIEW_CONFLICT", 3)
        if decision == "WITHDRAW":
            updated = db.execute(
                "UPDATE plans SET state='DRAFT',expires=NULL WHERE id=? AND state='APPROVED'",
                (plan["id"],),
            )
            require(updated.rowcount == 1, "REVIEW_CHANGED", 3)
    prior = view["revision"]
    seq = store.event(
        db,
        scope.actor,
        kind,
        project=plan["project"],
        subject=plan["id"],
        state=history.SPECIAL[kind],
        evidence=history.seal(plan, scope.actor, kind, prior, choice),
    )
    db.execute("INSERT INTO review_actions VALUES(?,?,?,?)", (seq, plan["id"], prior, choice))
    saved = records.plan_info(db, scope, plan["id"])
    return dict(review=history.current(db, saved))


def verify_receipt(db: DB, actor: str, action: str, stamp: str, view: object) -> int:
    """Check a saved decision against the historical event, even after later decisions."""
    error = "REQUEST_CHANGED"
    if not isinstance(view, dict) or type(view.get("revision")) is not int:
        raise Problem(error, 5)
    seq = int(view["revision"])
    require(0 < seq <= history.MAX_REVISION, error, 5)
    row = db.execute(
        "SELECT p.id,p.digest,p.project,e.at,e.kind,e.actor,a.prior,a.selection "
        "FROM review_actions a JOIN events e ON a.seq=e.seq "
        "JOIN plans p ON a.plan=p.id WHERE e.seq=?",
        (seq,),
    ).fetchone()
    require(row and row["actor"] == actor and row["kind"] in history.SPECIAL, error, 5)
    kind = row["kind"]
    requesting = kind == "REVIEW_REQUESTED"
    require(action == ("review-request" if requesting else "review-close"), error, 5)
    latest = db.execute(
        "SELECT e.at,a.selection FROM events e JOIN review_actions a ON e.seq=a.seq "
        "WHERE e.subject=? AND e.kind='REVIEW_REQUESTED' AND e.seq<=? ORDER BY e.seq DESC LIMIT 1",
        (row["id"], seq),
    ).fetchone()
    fields_in: Record = dict(plan=row["id"], digest=row["digest"], revision=row["prior"])
    if requesting:
        fields_in["intent"] = row["selection"]
    else:
        fields_in["decision"] = "DECLINE" if kind == "REVIEW_DECLINED" else "WITHDRAW"
        fields_in["reason"] = row["selection"]
    expected = dict(
        plan=row["id"],
        project=row["project"],
        digest=row["digest"],
        revision=seq,
        status=history.SPECIAL[kind],
        at=row["at"],
        expires=None,
        requested_at=latest[0] if latest else None,
        intent=latest[1] if latest else None,
        reason=None if requesting else row["selection"],
    )
    require(stamp == digest([action, fields_in]) and view == expected, error, 5)
    return seq
