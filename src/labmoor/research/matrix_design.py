"""Exact two-position substitutions for repeated, offline research drafts."""

from __future__ import annotations

import re
from decimal import Decimal, InvalidOperation
from uuid import UUID

from ..execution import codec
from ..private import Problem, Record, digest, require
from . import planning, provenance, records, workspace
from . import protocol as wire
from .exposure import Catalog

FIELDS = "plan confirm position values axis unit_position units"
_NUMBER = re.compile(r"(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[Ee][+-]?[0-9]+)?")
_UNIT = re.compile(r"(?:0|[1-9][0-9]{0,5})")
_CATEGORY = re.compile(r"[A-Za-z][A-Za-z0-9_]*")


def _valid(test: object) -> None:
    require(test, "INVALID_MATRIX", 3)


def _value(text: str) -> Decimal | str:
    _valid(type(text) is str and 1 <= len(text) <= 32)
    if _CATEGORY.fullmatch(text):
        _valid(text.lower() not in {"nan", "snan", "inf", "infinity"})
        return text
    _valid(_NUMBER.fullmatch(text))
    try:
        number = Decimal(text)
    except InvalidOperation as exc:
        raise Problem("INVALID_MATRIX", 3) from exc
    _valid(number.is_finite() and not number.is_zero() and -100 <= number.adjusted() <= 100)
    return number


def spec(data: Record) -> Record:
    _valid(type(data) is dict and set(data) == set(FIELDS.split()))
    codec.uuid(data["plan"])
    codec.sha(data["confirm"])
    a, b = data["position"], data["unit_position"]
    _valid(type(a) is int and type(b) is int and 1 <= a <= 64 and 1 <= b <= 64 and a != b)
    _valid(data["axis"] in ("seed", "fold"))
    for key in ("values", "units"):
        items = data[key]
        _valid(type(items) is list and 2 <= len(items) <= 4)
        _valid(all(type(item) is str and 1 <= len(item) <= 32 for item in items))
    values, units = data["values"].copy(), data["units"].copy()
    _valid(len({_value(item) for item in values}) == len(values))
    _valid(all(_UNIT.fullmatch(unit) for unit in units) and len(set(units)) == len(units))
    return dict(data, values=values, units=units)


def identity(request: Record) -> str:
    # The confirmation binds the entire source plan, including its settings and snapshot.
    return digest(["research-matrix-1", request])


def member(key: str, index: int) -> str:
    return str(UUID(hex=digest(["research-matrix-member-1", key, index])[:32]))


def _local(plan: Record) -> bool:
    return (
        type(plan.get("draft_version")) is int
        and plan["ready"] is False
        and plan["contract"] is None
        and provenance.local(plan)
    )


def link(plan: Record) -> Record:
    """Only a validated link, never the raw spec, belongs in a general plan view."""
    data = plan.get("matrix")
    require(
        type(data) is dict and set(data) == {"id", "index", "count", "spec"}, "MATRIX_HISTORY", 5
    )
    assert isinstance(data, dict)
    request = spec(data["spec"])
    key, index, count = data["id"], data["index"], data["count"]
    require(
        key == identity(request)
        and type(index) is int
        and type(count) is int
        and 1 <= index <= count == len(request["values"]) * len(request["units"])
        and member(key, index) == plan["id"]
        and _local(plan)
        and "previous_plan" not in plan,
        "MATRIX_HISTORY",
        5,
    )
    return dict(id=key, index=index, count=count)


def checked_parent(parent: Record, request: Record) -> None:
    require(
        parent["id"] == request["plan"] and records.plan_digest(parent) == request["confirm"],
        "REVIEW_REQUIRED",
        3,
    )
    require(
        _local(parent) and parent["settings"]["gpu_uuid"] is None,
        "MATRIX_DRAFT_REQUIRED",
        3,
    )
    settings = parent["settings"]
    args = settings["argv"]
    a, b = request["position"], request["unit_position"]
    _valid(max(a, b) <= len(args))
    _value(args[a - 1])
    _valid(_UNIT.fullmatch(args[b - 1]))
    manifest = parent["waiting_manifest"]
    require(
        wire.manifest(manifest) == parent["snapshot"]
        and planning.input_identity(settings, workspace.job(settings, manifest, archived=True))
        == parent["input_identity"],
        "MATRIX_HISTORY",
        5,
    )


def visible(cat: Catalog, parent: Record, request: Record) -> Record:
    settings = cat.settings(parent["settings"])
    require(
        settings is not None and all(cat.clean(x) for x in request["values"] + request["units"]),
        "PRIVATE_INPUT",
        3,
    )
    assert settings is not None
    return settings


def rows(parent: Record, request: Record) -> list[Record]:
    key = identity(request)
    result: list[Record] = []
    for value in request["values"]:
        for unit in request["units"]:
            argv = parent["settings"]["argv"].copy()
            argv[request["position"] - 1] = value
            argv[request["unit_position"] - 1] = unit
            settings = dict(parent["settings"], argv=argv)
            inputs = workspace.job(settings, parent["waiting_manifest"], archived=True)
            index = len(result) + 1
            result.append(
                dict(
                    index=index,
                    value=value,
                    unit=unit,
                    argv=argv,
                    input=planning.input_identity(settings, inputs),
                    draft=member(key, index),
                    current=None,
                    confirm=None,
                    phase="PREVIEW",
                    run=None,
                    attempt=None,
                )
            )
    return result


def result(
    request: Record, parent: Record, public: Record, items: list[Record], *, saved: bool
) -> Record:
    fields = {k: v for k, v in request.items() if k != "plan"}
    return dict(
        **fields,
        id=identity(request),
        parent=parent["id"],
        snapshot=parent["snapshot"],
        settings=public,
        count=len(items),
        saved=saved,
        rows=items,
    )
