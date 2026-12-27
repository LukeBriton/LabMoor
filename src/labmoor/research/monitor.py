"""Separate scheduled capacity, historical measurements and local reservation evidence."""

from __future__ import annotations

import sqlite3

from .. import state
from ..execution import ledger
from ..private import Problem, Record, decode, digest, require
from ..scheduling import spec
from . import planning
from . import protocol as wire
from .exposure import Catalog, device

_INVALID = (OSError, Problem, KeyError, TypeError, AttributeError, ValueError, IndexError)


def history(db: sqlite3.Connection, cat: Catalog, host: str, binding: str) -> Record | None:
    """A failed refresh cannot erase the last success or turn it into current capacity."""
    try:
        row = db.execute(
            "SELECT o.at,o.digest,o.body FROM research_observations o "
            "WHERE o.host=? AND o.kind='system' AND o.binding=? AND o.error IS NULL "
            "AND EXISTS (SELECT 1 FROM audit a WHERE a.operation='research-system' "
            "AND a.actor=? AND a.subject=o.id AND a.outcome='VERIFIED') "
            "ORDER BY o.rowid DESC LIMIT 1",
            (host, binding, ledger.actor()),
        ).fetchone()
        if row is None:
            return None
        body = decode(row[2])
        require(
            digest(body) == row[1] and spec.timestamp(row[0]) <= state.now(),
            "CORRUPT_OBSERVATION",
            5,
        )
        return dict(
            at=row[0],
            cpu=body.get("cpu"),
            memory_mib=body.get("memory_mib"),
            devices=[
                dict(model=cat.title(g["model"]), total_mib=g["total_mib"], free_mib=g["free_mib"])
                for g in body.get("gpus") or []
            ],
        )
    except _INVALID:
        return None


def admitted(cat: Catalog, plan: Record) -> Record | None:
    """Only the selected device from an immutable plan with observed startup is historical."""
    try:
        target = plan["placement"]
        contract = plan["contract"]
        selection = plan["choice"]["candidates"][0]
        facts = selection["observed"]
        require(
            selection["target"] == target and facts["host"] == target["host"], "INVALID_OBSERVATION"
        )
        devices = []
        for card in wire.cards(contract["gpu"]):
            found = [g for g in facts["gpus"] if g["uuid"].lower() == card["uuid"].lower()]
            require(
                len(found) == 1 and found[0]["total_mib"] == card["total_mib"],
                "INVALID_OBSERVATION",
            )
            devices.append(dict(model=cat.title(found[0]["model"]), total_mib=card["total_mib"]))
        spec.timestamp(facts["observed_at"])
        result = dict(
            at=facts["observed_at"],
            run=plan["run"],
            cpu=facts.get("cpu"),
            memory_mib=facts.get("memory_mib"),
            model=devices[0]["model"] if devices else None,
            total_mib=devices[0]["total_mib"] if devices else None,
        )
        if len(devices) > 1:
            result["devices"] = devices
        return result
    except _INVALID:
        return None


def screen(
    cat: Catalog,
    info: Record,
    holds: list[Record] | None,
    fresh: bool,
    install: Record | None = None,
) -> list[Record]:
    result = []
    from .. import operator_limits

    caps = operator_limits.current(cat.home)
    reserved = {key.lower() for hold in holds or [] for key in hold["devices"]}
    for card in info.get("gpus") or []:
        occupied = card["uuid"].lower() in reserved if holds is not None else None
        screened = planning.screen(card, install, holds or [], caps=caps)
        shared = screened.get("shared")
        issues = screened["issues"]
        reserved_mib = None if occupied is None else 0
        if occupied is None:
            issues.append("RESERVATIONS_UNKNOWN")
        elif shared:
            reserved_mib = shared["reserved_mib"]
            if reserved_mib >= shared["capacity_mib"]:
                issues.append("VRAM_RESERVED")
        elif occupied:
            reserved_mib = card["total_mib"]
            issues.append("GPU_RESERVED")
        result.append(
            dict(
                **device(card["uuid"]),
                model=cat.title(card["model"]),
                free_mib=card["free_mib"],
                total_mib=card["total_mib"],
                utilization=card["utilization"],
                issues=issues,
                reserved=occupied,
                reserved_mib=reserved_mib,
                available_mib=screened["free_mib"] if fresh and not issues else None,
            )
        )
    return result


def totals(nodes: list[Record]) -> Record:
    return dict(
        registered=sum(bool(n["registration"]) or n["configured"] for n in nodes),
        observed=sum(n["state"] == "FRESH" for n in nodes),
        stale=sum(n["state"] == "STALE" for n in nodes),
        unreachable=sum(n["state"] == "UNREACHABLE" for n in nodes),
        isolated=sum(n["error"] == "IDENTITY_UNVERIFIED" for n in nodes),
        unknown=sum(n["state"] == "UNKNOWN" and n["error"] != "IDENTITY_UNVERIFIED" for n in nodes),
    )
