"""Small, closed subset of JSON Schema used for both MCP requests and responses."""

from __future__ import annotations

import math
import re
from collections.abc import Iterable

from ..execution import codec
from ..private import Problem, Record

FLAG: Record = dict(type="boolean")
TIME: Record = dict(type="string", format="date-time", maxLength=25)
NUMBER: Record = dict(type="number", minimum=-1e16, maximum=1e16)


def integer(low: int = 0, high: int = 2**53 - 1) -> Record:
    return dict(type="integer", minimum=low, maximum=high)


def choices(items: Iterable[str]) -> Record:
    return dict(type="string", enum=sorted(items))


def fields(optional: tuple[str, ...] = (), /, **properties: Record) -> Record:
    return dict(
        type="object",
        properties=properties,
        required=[k for k in properties if k not in optional],
        additionalProperties=False,
    )


def maybe(item: Record) -> Record:
    return dict(anyOf=[item, dict(type="null")])


def array(item: Record, limit: int, minimum: int = 0) -> Record:
    return dict(type="array", items=item, minItems=minimum, maxItems=limit)


def matches(schema: Record, value: object) -> bool:
    if "anyOf" in schema:
        return any(matches(item, value) for item in schema["anyOf"])
    kind = schema["type"]
    if kind == "object":
        members = schema["properties"]
        return (
            type(value) is dict
            and set(schema["required"]) <= value.keys() <= members.keys()
            and all(matches(members[key], item) for key, item in value.items())
        )
    if kind == "array":
        return (
            type(value) is list
            and schema["minItems"] <= len(value) <= schema["maxItems"]
            and all(matches(schema["items"], item) for item in value)
        )
    if kind == "null":
        return value is None
    if kind == "boolean":
        return type(value) is bool
    if kind == "string":
        if type(value) is not str or len(value) > schema.get("maxLength", 256):
            return False
        if schema.get("format") == "date-time":
            try:
                codec.timestamp(value)
            except Problem:
                return False
        if "pattern" in schema and not re.fullmatch(schema["pattern"], value):
            return False
        return "enum" not in schema or value in schema["enum"]
    if kind in ("number", "integer"):
        if type(value) is int or kind == "number" and type(value) is float:
            return bool(schema["minimum"] <= value <= schema["maximum"] and math.isfinite(value))
    return False


def tool(
    name: str, description: str, arguments: Record, *, write: bool = False, **result: Record
) -> Record:
    return dict(
        name="labmoor_" + name,
        description=description,
        inputSchema=arguments,
        annotations=dict(
            readOnlyHint=not write,
            destructiveHint=False,
            idempotentHint=not write,
            openWorldHint=False,
        ),
        outputSchema=fields(
            as_of=TIME, expires=TIME, source=choices(["LOCAL_RECORDS"]), untrusted=FLAG, **result
        ),
    )


PAGE = dict(offset=integer(0, 128), limit=integer(1, 8))
OFFSET = maybe(integer(0, 128))


def page(**params: Record) -> Record:
    return fields(("offset", "limit"), **params, **PAGE)


def slice_page(rows: list[Record], args: Record) -> Record:
    offset = args.get("offset", 0)
    end = offset + args.get("limit", 4)
    return dict(items=rows[offset:end], next_offset=end if end < len(rows) else None)
