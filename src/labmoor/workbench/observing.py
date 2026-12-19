"""Single-use, sequential read-only refreshes. Each selected host has its own review and grant."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

from ..execution import codec
from ..private import Problem, Record, digest, require
from ..research import actions, views
from ..research.exposure import Catalog, code, ref


def prepare(home: Path, args: Record) -> tuple[Record, Record]:
    codec.fields(args, "operation hosts")
    op, keys = args["operation"], args["hosts"]
    require(
        op in ("observe", "refresh")
        and type(keys) is list
        and 1 <= len(keys) <= 3
        and all(isinstance(k, str) for k in keys)
        and len(keys) == len(set(keys)),
        "INVALID_OBSERVATION_SET",
        3,
    )
    cat = Catalog(home)
    members = [actions.preview(home, op, dict(host=cat.host(key))) for key in keys]
    expires = min(m["expires"] for m in members)
    group = codec.identifier()
    order = [digest(m["request"]) for m in members]
    for position, item in enumerate(members):
        # The original action stays intact. Both the decision and its durable record cover this set.
        item.update(expires=expires, batch=dict(id=group, order=order, position=position))
    saved = dict(id=group, expires=expires, members=members, operation=op)
    display = dict(
        operation=op,
        expires=expires,
        rows=[views.review(cat, item) for item in members],
    )
    return saved, display


def perform(home: Path, saved: Record, decide: Callable[[Record], actions.Decision]) -> Record:
    members = saved["members"]
    op = saved["operation"]
    order = [digest(m["request"]) for m in members]
    require(
        op in ("observe", "refresh")
        and 1 <= len(members) <= 3
        and len({m["request"]["host"] for m in members}) == len(members)
        and all(
            m["request"]["operation"] == op
            and m["expires"] == saved["expires"]
            and m["batch"] == dict(id=saved["id"], order=order, position=i)
            for i, m in enumerate(members)
        ),
        "APPROVAL_MISMATCH",
        3,
    )
    rows = []
    for item in members:
        error = None
        try:
            require(codec.now() < saved["expires"], "APPROVAL_EXPIRED", 3)
            actions.perform(home, item, decide(item))
        except Problem as exc:
            error = code(exc.code)
        rows.append(dict(host=ref("node", item["request"]["host"]), error=error))
    return dict(rows=rows)
