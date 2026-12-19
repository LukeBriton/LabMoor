"""Bounded deployment accounting. No input paths or filenames from an API client."""

from __future__ import annotations

from pathlib import Path

from ..execution import codec, controller
from ..private import Problem, Record, decode, digest, encode, require
from . import access, deployment, physical, records, requalification, retained, survey, workspace
from . import protocol as wire


def command() -> str:
    source = Path(physical.__file__).read_text(encoding="utf-8")
    source += "\n" + Path(retained.__file__).read_text(encoding="utf-8")
    return survey.fixed(source + "\nretained_main()\n")


def selection(home: Path, name: str) -> Record:
    profile = workspace.host_profile(home, name)
    key = profile["install"]
    require(key, "RUNNER_MISSING", 3)
    attempts = {}
    with records.transaction(home) as db:
        saved = deployment.load(db, key)
        target = saved["target"]
        require(
            saved["state"] == "VERIFIED"
            and saved["binding"] == profile["binding"]
            and saved["host"] == name
            and target["root"] == profile["target"]["root"]
            and target["node"] == digest(saved["node"])
            and saved["proof"]["binding"] == digest(target),
            "DEPLOYMENT_CHANGED",
            3,
        )
        requalification.require_original(db, saved)
        for run in records.keys(db):
            plan, entry = records.load(db, run)
            if plan["deployment"] != key or entry["phase"] == "NOT_SENT":
                continue
            require(entry["phase"] in records.DONE, "DEPLOYMENT_BUSY", 3)
            require(
                plan["placement"]["host"] == name
                and plan["contract"]["deployment"] == digest(target),
                "DEPLOYMENT_CHANGED",
                3,
            )
            codec.uuid(plan["attempt"])
            attempts[plan["attempt"]] = [
                digest(entry["submission"]),
                digest(entry["status"]["events"]),
            ]
    require(len(attempts) <= 128, "MEASURE_LIMIT", 3)
    return dict(install=saved, attempts=attempts, reader=digest(command()))


def verify(raw: bytes, request: Record) -> Record:
    data = decode(raw, "INVALID_MEASUREMENT")
    require(encode(data) + b"\n" == raw, "INVALID_MEASUREMENT", 5)
    if set(data) == {"refused"}:
        wire.text(data["refused"], wire.CODE)
        raise Problem("MEASURE_" + data["refused"], 5)
    codec.fields(data, "request attempts groups")
    groups = data["groups"]
    codec.integer(data["attempts"], 0, 128)
    require(
        data["request"] == digest(request) and data["attempts"] == len(request["attempts"]),
        "MEASUREMENT_CONFLICT",
        5,
    )
    codec.fields(groups, " ".join(retained.CATEGORIES))
    fields = "files directories logical allocated"
    total = dict.fromkeys(fields.split(), 0)
    for group in groups.values():
        codec.fields(group, fields)
        for key, value in group.items():
            codec.integer(value, 0, 2**52)
            total[key] += value
    runner = groups["runner"]
    metadata = groups["metadata"]
    require(
        runner["logical"] == request["proof"]["bytes"]
        and runner["files"] == 1
        and runner["directories"] == 0
        and metadata["directories"] == data["attempts"] + 1
        and metadata["files"] >= data["attempts"] + 1
        and total["files"] + total["directories"] <= retained.LIMIT
        and total["logical"] < 2**53
        and total["allocated"] < 2**53,
        "MEASUREMENT_CONFLICT",
        5,
    )
    return dict(attempts=data["attempts"], groups=groups, **total)


def measure(home: Path, name: str, grant: str, scope: str) -> Record:
    """Caller holds the single writer lock across the recheck and both exchanges."""
    selected = selection(home, name)
    require(wire.h("retained", selected) == scope, "REVIEW_REQUIRED", 3)
    host = controller.target(home, name)
    saved = selected["install"]
    bound = saved["binding"]
    request = dict(
        target=saved["target"],
        proof=saved["proof"],
        attempts=selected["attempts"],
        nonce=codec.identifier(),
    )
    saved_ref = digest(saved["target"])
    try:
        deployment.rpc(home, host, saved, grant, scope, "hello", {})
        raw = access.exchange(
            home, host, grant, "measure", scope, command(), encode(request), timeout=35
        )
        totals = verify(raw, request)
        require(bound == access.endpoint(home, host), "IDENTITY_INVALIDATED", 3)
    except Problem as exc:
        access.keep(home, host, "retained", bound, dict(deployment=saved_ref), exc.code)
        raise
    access.keep(
        home, host, "retained", bound, dict(deployment=saved_ref, scope=scope, totals=totals)
    )
    return totals
