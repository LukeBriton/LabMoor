"""The complete tool vocabulary. No ledger, command, path, log or network argument."""

from __future__ import annotations

from pathlib import Path

from ..private import Problem, Record, encode
from . import briefs

STATUS = "labmoor_status"
RESULT = "labmoor_result"


def schema(properties: Record, *, optional: bool = False) -> Record:
    return dict(
        type="object",
        properties=properties,
        required=[] if optional else list(properties),
        additionalProperties=False,
    )


def definitions(typed: bool) -> list[Record]:
    index = dict(type="integer", minimum=1, maximum=briefs.LIMIT)
    timestamp = dict(type="string", format="date-time")
    common = dict(
        index=index,
        phase=dict(type="string", enum=sorted(briefs.PHASES)),
        execution=dict(type="string", enum=sorted(briefs.STATES)),
        observed_at=dict(anyOf=[timestamp, dict(type="null")]),
        reconcile=dict(type="boolean"),
    )
    count = dict(type="integer", minimum=0, maximum=18)
    detail = schema(
        dict(
            **common,
            verified_files=count,
            remote_checkpoints=count,
            unavailable=count,
            score_status=dict(type="string", enum=sorted(briefs.SCORES)),
            scores=schema(
                {name: dict(type="number") for name in sorted(briefs.FIELDS)}, optional=True
            ),
        )
    )
    info = dict(created=timestamp, expires=timestamp)
    annotations = dict(
        readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False
    )
    tools = [
        dict(
            name=STATUS,
            description="Read a static, operator-selected local summary. Indices apply only "
            "to this brief. No live status or dispatch.",
            inputSchema=schema({}),
            annotations=annotations,
            outputSchema=schema(
                dict(
                    **info,
                    items=dict(
                        type="array", items=schema(common), minItems=1, maxItems=briefs.LIMIT
                    ),
                )
            ),
        ),
        dict(
            name=RESULT,
            description="Read one selected record by index with file counts and optional "
            "approved scores. Rates are fractions. No inferred comparability.",
            inputSchema=schema(dict(index=index)),
            annotations=annotations,
            outputSchema=schema(dict(**info, item=detail)),
        ),
    ]
    if not typed:
        for item in tools:
            item.pop("outputSchema")
    return tools


def failure(code: str) -> Record:
    return dict(content=[dict(type="text", text=code)], isError=True)


def call(home: Path, key: str, name: str, args: Record, typed: bool) -> Record:
    if name == STATUS:
        if args:
            return failure("NO_ARGUMENTS_EXPECTED")
    elif name == RESULT:
        if (
            set(args) != {"index"}
            or type(args["index"]) is not int
            or not 1 <= args["index"] <= briefs.LIMIT
        ):
            return failure("INVALID_INDEX")
    else:
        return failure("UNKNOWN_TOOL")
    try:
        data = briefs.load(home, key)
    except Problem as exc:
        if exc.code in ("BRIEF_EXPIRED", "BRIEF_CLOSED"):
            return failure(exc.code)
        return failure("BRIEF_UNAVAILABLE")
    except (
        ValueError,
        TypeError,
        LookupError,
        AttributeError,
        OSError,
        RecursionError,
        OverflowError,
    ):
        return failure("BRIEF_UNAVAILABLE")
    payload: Record = dict(created=data["created"], expires=data["expires"])
    if name == STATUS:
        summary = ("index", "phase", "execution", "observed_at", "reconcile")
        payload["items"] = [{k: item[k] for k in summary} for item in data["items"]]
    else:
        if args["index"] > len(data["items"]):
            return failure("INDEX_UNAVAILABLE")
        payload["item"] = data["items"][args["index"] - 1]
    result: Record = dict(content=[dict(type="text", text=encode(payload).decode())], isError=False)
    if typed:
        result["structuredContent"] = payload
    return result
