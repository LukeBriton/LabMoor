"""Check saved parameter versions and the template in effect when a draft was created."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager

from ..execution import codec
from ..private import Problem, Record, decode, digest, encode, require
from . import TARGET, records, review_history, training
from .identity import OPERATOR, identifier, label, number
from .store import DB

FORMAT = "grid-template-1"
EVENT = "TEMPLATE_SAVED"
DAMAGED = "TEMPLATE_DAMAGED"
FIELDS = ("seeds", "rates", "epochs", "priority")
LIMIT = 128
TOTAL = 1024
VERSIONS = 32
Chain = list[tuple[int, Record]]
Cache = dict[str, Chain]


@contextmanager
def checking() -> Iterator[None]:
    try:
        yield
    except (
        Problem,
        KeyError,
        ValueError,
        TypeError,
        IndexError,
        OverflowError,
        RecursionError,
    ) as e:
        raise Problem(DAMAGED, 5) from e


def changes(row: Record, plan: Record) -> list[str]:
    return [key for key in FIELDS if row[key] != plan[key]]


def body(
    key: str,
    name: str,
    version: int,
    previous: str | None,
    plan: Record,
    revision: int,
    created: str,
) -> Record:
    return dict(
        format=FORMAT,
        id=key,
        name=name,
        version=version,
        previous=previous,
        plan=plan["id"],
        project=plan["project"],
        plan_digest=plan["digest"],
        revision=revision,
        source=plan["source"],
        created=created,
        **{k: plan[k] for k in FIELDS},
    )


def _source(db: DB, plan: Record, seq: int, revision: int) -> None:
    require("continuation" not in plan and plan["target"] == TARGET, DAMAGED, 5)
    origin = records.project_info(db, records.Scope(), plan["project"])
    require(origin["source"] == plan["source"], DAMAGED, 5)
    review_history.current(db, plan)
    kinds = review_history.KINDS
    latest = db.execute(
        "SELECT max(seq) FROM events WHERE subject=? AND seq<? "
        f"AND kind IN ({','.join('?' * len(kinds))})",
        (plan["id"], seq, *kinds),
    ).fetchone()[0]
    require(latest == revision, DAMAGED, 5)
    seeds, rates = plan["seeds"], plan["rates"]
    require(
        type(seeds) is list
        and type(rates) is list
        and 1 <= len(seeds) <= 8
        and 1 <= len(rates) <= 4
        and len(seeds) * len(rates) <= 16
        and len(set(seeds)) == len(seeds)
        and len(set(rates)) == len(rates),
        DAMAGED,
        5,
    )
    number(plan["priority"], 0, 9)
    for seed in seeds:
        for rate in rates:
            training.parameters(seed, rate, plan["epochs"])


def chain(db: DB, key: str, cache: Cache) -> Chain:
    """An empty history means unknown. A missing side of the event relation is damage."""
    if key in cache:
        return cache[key]
    result: Chain = []
    with checking():
        identifier(key)
        events = db.execute(
            "SELECT * FROM events WHERE kind=? AND subject=? ORDER BY seq", (EVENT, key)
        )
        versions = db.execute("SELECT * FROM grid_templates WHERE id=? ORDER BY version", (key,))
        previous: Record | None = None
        for version, (event, row) in enumerate(zip(events, versions, strict=True), 1):
            seq = event["seq"]
            prior = db.execute("SELECT stamp FROM events WHERE seq=?", (seq - 1,)).fetchone()
            require(
                1 < seq <= review_history.MAX_REVISION
                and prior
                and event["stamp"] == digest([prior[0], *event[:-1]])
                and event["actor"] == OPERATOR
                and event["state"] == ("CREATED" if version == 1 else "UPDATED")
                and event["project"] is None
                and event["task"] is None
                and event["evidence"] == row["stamp"]
                and row["seq"] == seq
                and row["version"] == version <= VERSIONS,
                DAMAGED,
                5,
            )
            codec.timestamp(event["at"])
            name = label(row["name"])
            plan = records.plan_info(db, records.Scope(), row["plan"])
            parsed = decode(row["body"])
            revision = number(parsed["revision"], 1, seq - 1)
            _source(db, plan, seq, revision)
            if previous is not None:
                require(
                    name == previous["name"]
                    and row["project"] == previous["project"]
                    and changes(previous, plan),
                    DAMAGED,
                    5,
                )
            frozen = body(
                key,
                name,
                version,
                previous["digest"] if previous else None,
                plan,
                revision,
                event["at"],
            )
            require(
                row["project"] == plan["project"]
                and encode(frozen) == row["body"]
                and digest(frozen) == row["stamp"],
                DAMAGED,
                5,
            )
            previous = dict(frozen, digest=row["stamp"])
            result.append((seq, previous))
    cache[key] = result
    return result


def describe(item: Record, head: Record) -> Record:
    return dict(item, head=head["digest"], head_version=head["version"])


def origin(db: DB, plan: Record, cache: Cache) -> None:
    if "template" not in plan:
        return
    with checking():
        marker = plan["template"]
        require(
            plan["actor"] == OPERATOR
            and plan["after"] is None
            and "continuation" not in plan
            and type(marker) is dict,
            DAMAGED,
            5,
        )
        draft = db.execute(
            "SELECT seq FROM events WHERE kind='DRAFT' AND subject=?", (plan["id"],)
        ).fetchone()[0]
        key = identifier(marker["id"])
        earlier = [item for seq, item in chain(db, key, cache) if seq < draft]
        version = number(marker["version"], 1, len(earlier))
        base = earlier[version - 1]
        expected = dict(
            id=key,
            version=version,
            digest=base["digest"],
            head=earlier[-1]["digest"],
            changed=changes(base, plan),
        )
        require(
            base["project"] == plan["project"]
            and base["source"] == plan["source"]
            and encode(marker) == encode(expected),
            DAMAGED,
            5,
        )


def counts(db: DB) -> Record:
    names, versions = db.execute(
        "SELECT count(DISTINCT id),count(*) FROM grid_templates"
    ).fetchone()
    return dict(templates=names, template_versions=versions)


def check_index(db: DB) -> Record:
    """An empty page must not silently hide a missing template row."""
    totals = counts(db)
    require(
        totals["templates"] <= LIMIT
        and totals["template_versions"] <= TOTAL
        and totals["template_versions"]
        == db.execute("SELECT count(*) FROM events WHERE kind=?", (EVENT,)).fetchone()[0],
        DAMAGED,
        5,
    )
    return totals


def verify(db: DB) -> Cache:
    """Keep verified rows only for this audit transaction."""
    check_index(db)
    cache: Cache = {}
    for (key,) in db.execute("SELECT DISTINCT id FROM grid_templates"):
        chain(db, key, cache)
    return cache
