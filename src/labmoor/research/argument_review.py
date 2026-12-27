"""Match a visible draft's argv to local lexical evidence without evaluating Python."""

from __future__ import annotations

import math
import re
from collections import Counter
from pathlib import Path

from ..execution import codec
from ..private import Problem, Record, digest, require
from ..snapshot import policy
from . import (
    argument_tokens,
    drafts,
    matrix_design,
    offline,
    planning,
    project_scope,
    provenance,
    workspace,
)
from . import protocol as wire
from .argument_tokens import Declaration
from .exposure import Catalog

FORMAT = "research-arguments-1"
_INTEGER = re.compile(r"[+-]?[0-9]+")
_NUMBER = re.compile(r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[Ee][+-]?[0-9]+)?")
_ROLES = {
    "--seed": "seed",
    "--random-seed": "seed",
    "--rng-seed": "seed",
    "--fold": "fold",
    "--fold-id": "fold",
    "--cv-fold": "fold",
    "--lr": "rate",
    "--learning-rate": "rate",
    "--batch-size": "batch",
}


def _role(item: Declaration) -> str | None:
    names = {name.replace("_", "-") for name in item.names}
    roles = {role for name, role in _ROLES.items() if name in names}
    return next(iter(roles), "other") if len(roles) <= 1 else None


def _value(item: Declaration, value: str, role: str) -> tuple[str, str | None]:
    if item.kind == "integer" and not _INTEGER.fullmatch(value):
        return "CHECK_INTEGER", None
    if item.kind == "real" and (not _NUMBER.fullmatch(value) or not math.isfinite(float(value))):
        return "CHECK_REAL", None
    if role in ("seed", "fold"):
        if item.kind != "integer" or not matrix_design._UNIT.fullmatch(value):
            return "CHECK_UNIT", None
        return "MATCH", role
    if (role == "rate" and item.kind != "real") or (role == "batch" and item.kind != "integer"):
        return "CHECK_TYPE", None
    try:
        matrix_design._value(value)
    except Problem:
        return "OUTSIDE_MATRIX", None
    return "MATCH", "parameter"


def _inspect(args: list[str], index: int, item: Declaration | None, repeated: bool) -> Record:
    row: Record = dict(
        index=index + 1,
        value=None,
        line=None,
        kind="unknown",
        role="other",
        use=None,
        code="UNDECLARED",
    )
    if item is None:
        return row
    role = _role(item)
    row.update(line=item.line, kind=item.kind, role=role or "other")
    if repeated:
        row["code"] = "REPEATED"
    elif "=" in args[index]:
        row["code"] = "INLINE"
    elif role is None or item.kind == "custom":
        row["code"] = "CUSTOM"
    elif item.kind == "flag":
        row["code"] = "SWITCH"
    elif index + 1 == len(args) or _option(args[index + 1]):
        row["code"] = "MISSING_VALUE"
    else:
        row["value"] = index + 2
        row["code"], row["use"] = _value(item, args[index + 1], role)
    return row


def _option(word: str) -> bool:
    return word.startswith("-") and word != "-" and not _NUMBER.fullmatch(word)


def match(data: bytes, args: list[str]) -> Record:
    status, declarations = argument_tokens.read(data)
    index = {name: item for item in declarations for name in item.names}
    end = args.index("--") if "--" in args else len(args)
    present = {
        i: index.get(word.partition("=")[0]) for i, word in enumerate(args[:end]) if _option(word)
    }
    counts = Counter(present.values())
    rows = [_inspect(args, i, item, counts[item] > 1) for i, item in present.items()]
    missing = [d.line for d in declarations if d.required and not counts[d]]
    accounted = len(rows) + sum(row["value"] is not None for row in rows)
    return dict(
        status=status,
        declarations=len(declarations),
        missing=missing,
        rows=rows,
        unmapped=len(args) - accounted,
    )


def inspect(home: Path, args: Record) -> Record:
    codec.fields(args, "plan confirm")
    codec.uuid(args["plan"])
    codec.sha(args["confirm"])
    with offline.view(home) as db:
        plan = drafts.pending(db, args["plan"], args["confirm"])
        settings = plan["settings"]
        require(
            matrix_design._local(plan) and settings["gpu_uuid"] is None,
            "MATRIX_DRAFT_REQUIRED",
            3,
        )
        require(project_scope.associated(db, home, plan), "REVIEW_REQUIRED", 3)
        require(Catalog(home).settings(settings) is not None, "PRIVATE_INPUT", 3)
        manifest = plan["waiting_manifest"]
        inputs = workspace.job(settings, manifest, archived=True)
        require(
            planning.input_identity(settings, inputs) == plan["input_identity"]
            and wire.manifest(manifest) == plan["snapshot"],
            "INPUT_CHANGED",
            5,
        )
        source, raw = provenance.select(home, settings, provenance.reference(plan, True))
        require(
            source["snapshot"] == plan["snapshot"] and source["origin"] == plan["origin"],
            "REVIEW_REQUIRED",
            3,
        )
        entry = wire.unpack(manifest, raw)[settings["entry"]]
    result = dict(
        format=FORMAT,
        plan=args["plan"],
        confirm=args["confirm"],
        snapshot=source["snapshot"],
        entry=policy.hash_bytes(entry),
        **match(entry, settings["argv"]),
    )
    return dict(result, digest=digest(result))
