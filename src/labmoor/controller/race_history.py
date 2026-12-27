"""Read-only replay of bounded local searches. Never infer a fresh approval from history."""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime, timedelta

from ..execution import codec
from ..private import Problem, Record, decode, digest, encode, require
from . import plan_watch, race_rules, records, reports, review_history
from .identity import OPERATOR, identifier
from .store import DB

_DAMAGED = "RACE_DAMAGED"
_REQUEST = "REQUEST_CHANGED"
_PROVEN = ("TARGET_MET", "TIED", "COMPLETE", "INCOMPLETE")
_ENDS = (*_PROVEN, "CLOSED", "RETIRED", "EXPIRED", "INPUT_CHANGED")
_RECEIPT = "id project digest state revision plans expires".split()
_SUMMARY = [*_RECEIPT, *"metric target created max_trials max_work".split()]
_EVENTS = "SELECT e.*,p.stamp AS previous FROM events e LEFT JOIN events p ON p.seq=e.seq-1 "


@contextmanager
def _checking(code: str = _DAMAGED) -> Iterator[None]:
    try:
        yield
    except Problem as exc:
        if exc.code == _DAMAGED:
            raise
        raise Problem(code, 5) from None
    except (
        KeyError,
        IndexError,
        ValueError,
        TypeError,
        ArithmeticError,
        AttributeError,
        RecursionError,
        sqlite3.DatabaseError,
    ):
        raise Problem(code, 5) from None


def _check(test: object) -> None:
    require(test, _DAMAGED, 5)


def _event(
    row: sqlite3.Row, race: sqlite3.Row, kind: str, actor: str, state: str, evidence: str
) -> None:
    plan_watch._sealed(row)
    _check(
        row["kind"] == kind
        and row["actor"] == actor
        and row["state"] == state
        and row["project"] == race["project"]
        and row["subject"] == race["id"]
        and row["task"] is None
        and row["evidence"] == evidence
    )


def _generation(db: DB, seq: int, controller: str, end: sqlite3.Row | None) -> None:
    """RESTORED names the departed root, not the newly staged identity."""
    first = db.execute("SELECT * FROM events WHERE seq=1").fetchone()
    _check(
        first["kind"] == "SERVICE"
        and first["state"] == "INITIALIZED"
        and first["actor"] == OPERATOR
        and first["project"] is first["task"] is first["evidence"] is None
        and first["stamp"] == digest(["", *first[:-1]])
    )
    codec.timestamp(first["at"])
    initial = identifier(first["subject"])
    restore = _EVENTS + "WHERE e.kind='SERVICE' AND e.state='RESTORED' "
    previous = db.execute(restore + "AND e.seq<? ORDER BY e.seq DESC LIMIT 1", (seq,)).fetchone()
    following = db.execute(restore + "AND e.seq>? ORDER BY e.seq LIMIT 1", (seq,)).fetchone()
    for row in (previous, following):
        if row:
            plan_watch._sealed(row)
            identifier(row["subject"])
            codec.sha(row["evidence"])
            _check(row["actor"] == OPERATOR and row["project"] is row["task"] is None)
    if not previous:
        _check(controller == initial)
    else:
        _check(
            controller != initial
            and not db.execute(
                "SELECT 1 FROM events WHERE kind='SERVICE' AND state='RESTORED' "
                "AND subject=? AND seq<? LIMIT 1",
                (controller, seq),
            ).fetchone()
        )
    if following:
        _check(
            controller == following["subject"] and end is not None and end["seq"] < following["seq"]
        )
    if end and end["reason"] == "RETIRED":
        # Retirement is a restore operation, never an ordinary way to close an active race.
        after = db.execute(
            "SELECT seq FROM events WHERE kind='SERVICE' AND seq>? ORDER BY seq LIMIT 1",
            (end["seq"],),
        ).fetchone()
        _check(following and after and after[0] == following["seq"])


def _issuance(
    db: DB,
    previous_event: sqlite3.Row,
    event: sqlite3.Row,
    plan: Record,
    tasks: list[Record],
    index: int,
    boundary: int,
    expires: str,
) -> None:
    # A single transaction issues a normal grid. No intervening operation can borrow approval.
    first = event["seq"] - len(tasks) - 3
    _check(first == previous_event["seq"] + 1 if index == 1 else first > boundary)
    mode = db.execute(
        _EVENTS + "WHERE e.kind='SERVICE' AND e.seq<? ORDER BY e.seq DESC LIMIT 1", (first,)
    ).fetchone()
    plan_watch._sealed(mode)
    identifier(mode["subject"])
    _check(
        mode["project"] is mode["task"] is mode["evidence"] is None
        and (
            (mode["state"] == "RUNNING" and mode["actor"] == OPERATOR)
            or (index == 1 and mode["state"] == "PAUSED" and mode["actor"] in (OPERATOR, "worker"))
        )
    )
    rows = db.execute(
        _EVENTS + "WHERE e.seq>=? AND e.seq<? ORDER BY e.seq", (first, event["seq"])
    ).fetchall()
    _check(len(rows) == len(tasks) + 3)
    draft, approved, consumed, *queued = rows
    kinds = review_history.KINDS
    decisions = db.execute(
        f"SELECT count(*) FROM events WHERE subject=? AND kind IN ({','.join('?' * len(kinds))})",
        (plan["id"], *kinds),
    ).fetchone()
    _check(decisions[0] == 3)
    previous = plan["created"]
    _check(previous_event["at"] <= previous)
    for row in rows:
        plan_watch._sealed(row)
        _check(
            row["project"] == plan["project"]
            and row["subject"] == plan["id"]
            and row["actor"] == OPERATOR
            and previous <= row["at"] <= event["at"] < expires
        )
        previous = row["at"]
    # _bound verifies all three decision seals, each queue receipt and all task transitions.
    _check([r["kind"] for r in rows[:3]] == ["DRAFT", "APPROVED", "CONSUMED"])
    issued = (datetime.fromisoformat(plan["expires"]) - timedelta(seconds=300)).isoformat()
    _check(draft["at"] <= issued <= approved["at"])
    created = tasks[0]["created"]
    _check(approved["at"] <= created <= consumed["at"] < plan["expires"])
    for row, task in zip(queued, tasks, strict=True):
        _check(
            row["kind"] == "TASK"
            and row["state"] == "QUEUED"
            and row["task"] == task["id"]
            and task["created"] == created
        )


def _round(
    db: DB,
    race: sqlite3.Row,
    preview: Record,
    previous_event: sqlite3.Row,
    entry: sqlite3.Row,
    event: sqlite3.Row,
    index: int,
    prior: str,
    rates: list[int],
    boundary: int,
) -> tuple[Record, int]:
    spec = preview["input"]
    stage = preview["stages"][index - 1]
    key = entry["plan"]
    _check(
        type(entry["stage"]) is int
        and entry["stage"] == index
        and entry["prior"] == prior
        and entry["seq"] == event["seq"]
    )
    _event(
        event,
        race,
        "RACE_ROUND",
        OPERATOR if index == 1 else "worker",
        "ACTIVE",
        digest([race["id"], index, key, entry["digest"], prior]),
    )
    binding = dict(
        plan=key, digest=entry["digest"], metric=spec["metric"], threshold=spec["target"] or 0
    )
    plan, grid = plan_watch._bound(db, race["project"], binding)
    _check(
        plan["actor"] == OPERATOR
        and plan["runtime"] == preview["runtime"]
        and plan["source"] == preview["source"]
        and plan["priority"] == preview["priority"]
        and plan["after"] is None
        and "template" not in plan
        and "continuation" not in plan
        and plan["epochs"] == stage["epochs"]
        and plan["rates"] == rates
        and plan["seeds"] == spec["seeds"]
        and len(grid) == stage["trials"]
    )
    tasks = sorted((task for task, _ in grid), key=lambda t: (t["seed"], t["rate"]))
    _issuance(db, previous_event, event, plan, tasks, index, boundary, race["expires"])
    trials = []
    boundary = event["seq"]
    for task in tasks:
        if task["epoch"]:
            reports._check_points(task, records.history(db, task))
            # _bound checks the latest frame. Earlier measurements must also retain
            # their original event seals before a completed grid can authorize another.
            if task["epoch"] > 1:
                for proof in db.execute(
                    _EVENTS + "WHERE e.task=? AND e.kind='PROGRESS' ORDER BY e.seq",
                    (task["id"],),
                ):
                    plan_watch._sealed(proof)
                    codec.sha(proof["subject"])
        last = db.execute(
            "SELECT seq FROM events WHERE task=? AND kind='TASK' ORDER BY seq DESC LIMIT 1",
            (task["id"],),
        ).fetchone()
        boundary = max(boundary, last[0])
        value = task["metrics"][spec["metric"]] if task["state"] == "SUCCEEDED" else None
        trials.append(
            dict(
                id=task["id"],
                seed=task["seed"],
                rate=task["rate"],
                state=task["state"],
                epoch=task["epoch"],
                value=value,
            )
        )
    result = dict(
        index=index,
        plan=key,
        digest=plan["digest"],
        epochs=stage["epochs"],
        rates=rates,
        seeds=spec["seeds"],
        trials=trials,
        total=len(trials),
        finished=sum(t["state"] not in records.PENDING for t in trials),
        completed_epochs=sum(t["epoch"] for t in trials),
        decision=race_rules.decide(preview, index, rates, trials),
    )
    return result, boundary


def _read(db: DB, key: str) -> tuple[Record, list[int]]:
    # The closed preview is under 1 KiB at every legal grid size.
    race = db.execute("SELECT * FROM races WHERE id=? AND length(preview)<=4096", (key,)).fetchone()
    _check(race is not None)
    identifier(key)
    raw = race["preview"]
    _check(type(raw) is bytes)
    preview = race_rules._reviewed(decode(raw))
    spec = preview["input"]
    _check(encode(preview) == raw and spec["project"] == race["project"])
    entries = db.execute(
        "SELECT r.*,p.digest FROM race_rounds r LEFT JOIN plans p ON p.id=r.plan "
        "WHERE r.race=? ORDER BY r.stage LIMIT 4",
        (key,),
    ).fetchall()
    end = db.execute("SELECT * FROM race_ends WHERE race=?", (key,)).fetchone()
    events = db.execute(
        _EVENTS + "WHERE e.subject=? AND e.kind GLOB 'RACE_*' ORDER BY e.seq LIMIT 6",
        (key,),
    ).fetchall()
    _check(
        1 <= len(entries) <= len(preview["stages"])
        and len(events) == len(entries) + 1 + int(end is not None)
    )
    start = events[0]
    expires = race["expires"]
    _event(start, race, "RACE_STARTED", OPERATOR, "ACTIVE", digest([key, preview, expires]))
    created = start["at"]
    _check(
        start["seq"] == race["seq"]
        and expires
        == (datetime.fromisoformat(created) + timedelta(seconds=preview["seconds"])).isoformat()
    )
    _generation(db, start["seq"], preview["controller"], end)
    prior = preview["digest"]
    rates = spec["rates"]
    rounds: list[Record] = []
    revisions = []
    boundary = start["seq"]
    for index, entry in enumerate(entries, 1):
        if rounds:
            _check(rounds[-1]["decision"]["outcome"] == "PROMOTE")
            prior = digest(rounds[-1])
            rates = rounds[-1]["decision"]["selected"]
        current, boundary = _round(
            db,
            race,
            preview,
            events[index - 1],
            entry,
            events[index],
            index,
            prior,
            rates,
            boundary,
        )
        rounds.append(current)
        revisions.append(entry["seq"])
    state = "ACTIVE"
    if end:
        state = end["reason"]
        closed = events[-1]
        _check(
            state in _ENDS
            and end["seq"] == closed["seq"]
            and closed["at"] >= created
            and (state != "EXPIRED" or closed["at"] >= expires)
        )
        proof = None
        if state in _PROVEN:
            last = rounds[-1]
            _check(
                boundary < end["seq"]
                and last["finished"] == last["total"]
                and last["decision"]["outcome"] == state
            )
            proof = digest(last)
        # Administrative closures leave in-flight trials free to change afterwards.
        _event(
            closed,
            race,
            "RACE_ENDED",
            OPERATOR if state in ("CLOSED", "RETIRED") else "worker",
            state,
            digest([key, revisions[-1], state, proof]),
        )
    used = sum(row["total"] for row in rounds)
    work = sum(row["total"] * row["epochs"] for row in rounds)
    maximum, budget = preview["max_trials"], preview["max_work"]
    _check(used <= maximum and work <= budget)
    result = dict(
        id=key,
        project=spec["project"],
        digest=preview["digest"],
        state=state,
        revision=events[-1]["seq"],
        plans=[r["plan"] for r in rounds],
        expires=expires,
        metric=spec["metric"],
        target=spec["target"],
        created=created,
        max_trials=maximum,
        max_work=budget,
        preview=preview,
        rounds=rounds,
        used_trials=used,
        used_work=work,
        remaining_trials=maximum - used,
        remaining_work=budget - work,
    )
    return result, revisions


def detail(db: DB, key: str) -> Record:
    """Rebuild one search from the caller's consistent snapshot, without consulting a clock."""
    identifier(key)
    with _checking():
        exists = db.execute("SELECT 1 FROM races WHERE id=?", (key,)).fetchone()
        if exists:
            return _read(db, key)[0]
        _check(
            not db.execute(
                "SELECT 1 FROM events WHERE subject=? AND kind GLOB 'RACE_*' LIMIT 1", (key,)
            ).fetchone()
        )
    raise Problem("UNKNOWN_RACE", 3)


def summary(db: DB, key: str, *, controller: str | None = None) -> Record:
    data = detail(db, key)
    if controller is not None and data["state"] == "ACTIVE":
        _check(data["preview"]["controller"] == controller)
    return {name: data[name] for name in _SUMMARY}


def receipt(db: DB, action: str, stamp: str, result: Record) -> None:
    """A repeated start must reproduce the first receipt even after promotion or closure."""
    with _checking(_REQUEST):
        require(
            action in ("race-start", "race-close")
            and type(result) is dict
            and result.keys() == {"race"}
            and type(result["race"]) is dict,
            _REQUEST,
            5,
        )
        key = identifier(result["race"]["id"])
        require(db.execute("SELECT 1 FROM races WHERE id=?", (key,)).fetchone(), _REQUEST, 5)
        with _checking():
            data, revisions = _read(db, key)
        original = {name: data[name] for name in _RECEIPT}
        if action == "race-start":
            params = dict(data["preview"]["input"], reviewed=data["digest"])
            original.update(state="ACTIVE", revision=revisions[0], plans=data["plans"][:1])
        else:
            require(data["state"] == "CLOSED", _REQUEST, 5)
            params = dict(race=key, revision=revisions[-1])
        expected = dict(race=original)
        require(
            stamp == digest([action, params])
            and result == expected
            and encode(result) == encode(expected),
            _REQUEST,
            5,
        )


def counts(db: DB) -> Record:
    row = db.execute(
        "SELECT count(*),count(*)-count(e.seq) FROM races r LEFT JOIN race_ends e ON e.race=r.id"
    ).fetchone()
    return dict(
        races=row[0],
        active_races=row[1],
        race_rounds=db.execute("SELECT count(*) FROM race_rounds").fetchone()[0],
    )


def verify(db: DB) -> None:
    """Replay each search exactly once, accounting for orphan rows, events and live slots."""
    with _checking():
        searches = ended = rounds = 0
        active: set[str] = set()
        plans: set[str] = set()
        controller = None
        for event in db.execute(
            "SELECT kind,subject,state FROM events WHERE kind GLOB 'RACE_*' "
            "OR (kind='SERVICE' AND state IN ('INITIALIZED','RESTORED')) ORDER BY seq"
        ):
            kind, key, state = event
            if kind == "SERVICE":
                _check(not active)
                controller = None
            elif kind == "RACE_STARTED":
                data, _ = _read(db, key)
                origin = data["preview"]["controller"]
                _check(controller in (None, origin) and key not in active and len(active) < 4)
                controller = origin
                active.add(key)
                searches += 1
                for plan in data["plans"]:
                    _check(plan not in plans)
                    plans.add(plan)
            elif kind == "RACE_ROUND":
                _check(key in active)
                rounds += 1
            else:
                _check(kind == "RACE_ENDED" and key in active)
                active.remove(key)
                ended += 1
        _check(
            searches == db.execute("SELECT count(*) FROM races").fetchone()[0]
            and rounds == len(plans) == db.execute("SELECT count(*) FROM race_rounds").fetchone()[0]
            and ended == db.execute("SELECT count(*) FROM race_ends").fetchone()[0]
        )
