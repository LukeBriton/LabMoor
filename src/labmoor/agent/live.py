"""Bounded local queries. Grant material and raw controller values stay out of MCP."""

from __future__ import annotations

from pathlib import Path

from .. import state
from ..private import Problem, Record, encode, require
from . import grants, menus, queries, tools
from .contracts import matches

INFO_NAME = "labmoor-local"
ERRORS = frozenset(
    {
        "SHARE_CLOSED",
        "SHARE_EXPIRED",
        "SHARE_CHANGED",
        "NOT_SHARED",
        "INVALID_ARGUMENTS",
        "LOCAL_UNAVAILABLE",
        "CONTROLLER_BUSY",
        "RESULT_LIMIT",
        "INVALID_SHARE",
    }
)


def definitions(home: Path, key: str, typed: bool) -> list[Record]:
    try:
        items = menus.definitions(grants.load(home, key))
    except (
        Problem,
        ValueError,
        OSError,
        TypeError,
        LookupError,
        AttributeError,
        OverflowError,
        RecursionError,
    ):
        return []
    if not typed:
        for row in items:
            row.pop("outputSchema")
    return items


def invoke(home: Path, key: str, name: str, args: Record, typed: bool) -> Record:
    try:
        scope = grants.load(home, key)
        item = next((row for row in menus.definitions(scope) if name == row["name"]), None)
        require(item is not None, "NOT_SHARED", 3)
        assert item is not None
        require(matches(item["inputSchema"], args), "INVALID_ARGUMENTS", 3)
        at = state.now().isoformat()
        values = queries.query(home, scope, name.removeprefix("labmoor_"), args)
        data = dict(
            as_of=at, expires=scope["expires"], source="LOCAL_RECORDS", untrusted=True, **values
        )
        require(matches(item["outputSchema"], data), "LOCAL_UNAVAILABLE", 3)
        result: Record = dict(
            content=[dict(type="text", text=encode(data).decode("ascii"))], isError=False
        )
        if typed:
            result["structuredContent"] = data
        require(len(encode(result)) <= 60000, "RESULT_LIMIT", 3)
        require(grants.load(home, key) == scope, "SHARE_CHANGED", 3)
        return result
    except Problem as exc:
        return tools.failure(exc.code if exc.code in ERRORS else "LOCAL_UNAVAILABLE")
    except Exception:
        # Never echo a private exception, remote text or model-supplied identifier.
        return tools.failure("LOCAL_UNAVAILABLE")
