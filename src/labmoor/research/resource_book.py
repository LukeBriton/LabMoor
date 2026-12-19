"""Audited local annotations and identity history for named resource declarations."""

from __future__ import annotations

import sqlite3
from pathlib import Path

from .. import state
from ..execution import codec, ledger
from ..private import Problem, Record, decode, digest, encode, require
from ..scheduling import spec
from . import (
    access,
    bindings,
    deployment,
    input_review,
    offline,
    organization,
    planning,
    records,
    requalification,
    workspace,
)
from .exposure import Catalog, ref

ACTION = "resource-description-v1"
TABLE = "research_resource_notes_v1"
ERRORS = (Problem, OSError, ValueError, KeyError, TypeError, IndexError, AttributeError)
Uses = dict[tuple[str, str, str], list[Record]]


def remember(uses: Uses, plan: Record, summary: Record) -> None:
    if not summary["started_at"]:
        return
    host = plan["placement"]["host"]
    contract = plan["contract"]
    if contract["env"]:
        key = host, "environment", plan["settings"]["environment"]
        uses.setdefault(key, []).append(
            dict(run=plan["run"], kind="environment", original=contract["env"])
        )
    for item in contract["references"]:
        key = host, "directory", item["name"]
        uses.setdefault(key, []).append(dict(run=plan["run"], kind=item["kind"], original=item))


def validate(values: Record, category: str, cat: Catalog) -> None:
    codec.fields(values, "role version note baseline")
    require(
        values["role"]
        in (("environment",) if category == "environment" else ("directory", "dataset", "model")),
        "INVALID_ANNOTATION",
    )
    version = values["version"]
    require(type(version) is str, "INVALID_ANNOTATION")
    fields = dict(tags=[version] if version else [], note=values["note"], archived=False)
    organization.validate("run", fields)
    require(organization.visible(cat, fields), "PRIVATE_INPUT", 3)
    if values["baseline"] is not None:
        codec.sha(values["baseline"])


def history(db: sqlite3.Connection, cat: Catalog) -> dict[str, Record] | None:
    try:
        if not offline.optional(db, TABLE, ACTION):
            return {}
        changes = db.execute(
            "SELECT subject,actor,outcome FROM audit WHERE operation=? ORDER BY rowid", (ACTION,)
        )
        result: dict[str, Record] = {}
        for key, stamp, raw in db.execute(
            "SELECT id,stamp,body FROM research_resource_notes_v1 ORDER BY rowid"
        ):
            codec.sha(key)
            row = decode(raw)
            codec.fields(row, "id category values actor at previous")
            require(
                row["id"] == key
                and row["actor"] == ledger.actor()
                and row["category"] in ("environment", "directory")
                and digest([ACTION, row]) == stamp
                and row["previous"] == result.get(key, {}).get("stamp")
                and changes.fetchone() == (key, row["actor"], stamp),
                "ANNOTATION_HISTORY",
                5,
            )
            spec.timestamp(row["at"])
            validate(row["values"], row["category"], cat)
            result[key] = dict(row["values"], stamp=stamp)
        require(changes.fetchone() is None, "ANNOTATION_HISTORY", 5)
        return result
    except (*ERRORS, sqlite3.DatabaseError):
        return None


def observation(
    db: sqlite3.Connection, cat: Catalog, host: str, profile: Record
) -> tuple[Record | None, bool]:
    try:
        # Check the live local binding before looking at the last survey.
        require(workspace.host_profile(cat.home, host) == profile, "REVIEW_REQUIRED", 3)
        sample = access.latest(db, host, "survey")
        if (
            not sample
            or sample["error"]
            or sample["binding"] != profile["binding"]
            or sample["body"]["scope"] != digest(profile["target"])
        ):
            return None, False
        report = sample["body"]["report"]
        install = deployment.load(db, profile["install"])
        require(
            install["host"] == host
            and install["state"] == "VERIFIED"
            and install["binding"] == profile["binding"]
            and not requalification.changes(install, report),
            "REVIEW_REQUIRED",
            3,
        )
        age = (state.now() - spec.timestamp(sample["at"])).total_seconds()
        return sample, 0 <= age < planning.SURVEY_AGE
    except ERRORS:
        return None, False


def fingerprint(target: Record, sample: Record | None, env: bool, name: str) -> str | None:
    if sample is None:
        return None
    try:
        report = sample["body"]["report"]
        item = report["environments" if env else "resources"][name]
        if item["ok"] is not True:
            return None
        result = item["result"]
        if env:
            bindings.environment(target, name, result)
            codec.sha(result["fingerprint"])
            return str(result["fingerprint"])
        root = report["storage"]["result"]["path"]
        return digest(bindings.resource(target, name, result["path"], root))
    except ERRORS:
        return None


def usage(items: list[Record], target: Record, name: str, identity: str | None) -> list[Record]:
    rows = []
    for item in items:
        kind, original = item["kind"], item["original"]
        key = "fingerprint" if kind == "environment" else "identity"
        try:
            verdict = input_review.matches(target, name, kind, original)
            if verdict == "SAME":
                verdict = (
                    "UNKNOWN"
                    if identity is None
                    else ("SAME" if identity == original[key] else "CHANGED")
                )
        except ERRORS:
            verdict = "UNKNOWN"
        rows.append(dict(run=item["run"], kind=kind, comparison=verdict))
    return rows


def listing(db: sqlite3.Connection, cat: Catalog, uses: Uses) -> list[Record]:
    notes = history(db, cat)
    result = []
    for host in cat.nodes:
        try:
            profile, registered = input_review.audited(db, cat, host.id)
        except ERRORS:
            continue
        target = profile["target"]
        sample, fresh = observation(db, cat, host.id, profile)
        for section, category in (("environments", "environment"), ("resources", "directory")):
            env = category == "environment"
            for name, pin in sorted(target[section].items()):
                if not cat.clean(name):
                    continue
                path = pin["prefix"] if env else pin
                _, links = bindings.resolve(
                    path, target["aliases"], None if env else target["root"]
                )
                key = digest([ACTION, host.id, profile["binding"], category, name, pin, links])
                identity = fingerprint(target, sample, env, name)
                evidence = usage(uses.get((host.id, category, name), []), target, name, identity)
                roles = {row["kind"] for row in evidence}
                inferred = not env and len(roles) == 1 and key not in (notes or {})
                fields = (notes or {}).get(
                    key,
                    dict(
                        role=next(iter(roles)) if inferred else category,
                        version="",
                        note="",
                        stamp=None,
                        baseline=None,
                    ),
                )
                baseline = fields["baseline"]
                comparison = (
                    "NONE"
                    if not baseline
                    else "UNKNOWN"
                    if not identity
                    else "SAME"
                    if identity == baseline
                    else "CHANGED"
                )
                confirm = digest(
                    [key, digest(profile), registered, sample["id"] if sample else None, identity]
                )
                result.append(
                    dict(
                        key=key,
                        confirm=confirm,
                        host=ref("node", host.id),
                        name=name,
                        category=category,
                        inferred=inferred,
                        comparison=comparison,
                        registered=registered,
                        observed=sample["at"] if sample and identity else None,
                        identity=identity,
                        fresh=bool(identity and fresh),
                        uses=evidence,
                        available=notes is not None,
                        **fields,
                    )
                )
    return result


def update(home: Path, args: Record) -> Record:
    codec.fields(args, "key stamp confirm role version note comparison")
    key = args["key"]
    codec.sha(key)
    codec.sha(args["confirm"])
    if args["stamp"] is not None:
        codec.sha(args["stamp"])
    choice = args["comparison"]
    require(choice in ("keep", "adopt", "clear"), "INVALID_ANNOTATION")
    with access.writer(home), records.transaction(home) as db:
        cat = Catalog(home)
        entry = next((x for x in listing(db, cat, {}) if x["key"] == key), None)
        require(
            entry
            and entry["available"]
            and entry["confirm"] == args["confirm"]
            and entry["stamp"] == args["stamp"],
            "ANNOTATION_CHANGED",
            3,
        )
        assert entry
        baseline = entry["baseline"]
        if choice == "adopt":
            require(entry["fresh"] and entry["identity"], "OBSERVATION_EXPIRED", 3)
            baseline = entry["identity"]
        if choice == "clear":
            baseline = None
        values = dict(
            role=args["role"], version=args["version"], note=args["note"], baseline=baseline
        )
        validate(values, entry["category"], cat)
        row = dict(
            id=key,
            category=entry["category"],
            actor=ledger.actor(),
            at=codec.now(),
            previous=args["stamp"],
            values=values,
        )
        stamp = digest([ACTION, row])
        db.execute(
            "CREATE TABLE IF NOT EXISTS research_resource_notes_v1 "
            "(id TEXT,stamp TEXT PRIMARY KEY,body BLOB NOT NULL)"
        )
        db.execute(
            "INSERT INTO research_resource_notes_v1 VALUES(?,?,?)", (key, stamp, encode(row))
        )
        ledger.audit(db, key, ACTION, stamp)
    return dict(saved=True, stamp=stamp)
