"""Separate controller approvals, host events, admission measurements and compute."""

from __future__ import annotations

from ..execution import codec
from ..private import Record, require
from ..scheduling import spec
from . import evidence
from . import protocol as wire
from .exposure import device


def remember(
    history: dict[str, dict[tuple[str, str | None, bool], Record]],
    row: Record,
    contract: Record,
    runtime: Record,
) -> None:
    """Newest Run first, grouped by immutable evidence, independent of live associations."""
    seen = history.setdefault(row["placement"]["host"], {})
    if len(seen) >= 8:
        return
    env = contract["env"]
    fingerprint = env["fingerprint"] if env else None
    codec.sha(contract["deployment"])
    if env:
        codec.sha(fingerprint)
    key = (contract["deployment"], fingerprint, bool(runtime["checked"]))
    seen.setdefault(
        key,
        dict(
            run=row["run"],
            environment=row["environment"],
            fingerprint=fingerprint,
            ready_at=row["ready_at"],
            started_at=row["started_at"],
            deployment=contract["deployment"],
            python=runtime["python"],
            torch=runtime["torch"],
            cuda=runtime["cuda"],
            gpu=bool(runtime["checked"]),
        ),
    )


def milestones(events: list[Record]) -> Record:
    """Compare only timestamps of replay-checked events from the same Attempt."""
    times = {event["kind"]: event["at"] for event in events}
    stamps = [event["at"] for event in events]
    ordered = stamps == sorted(stamps)

    def span(begin: str) -> int | None:
        if not ordered or begin not in times or "exited" not in times:
            return None
        delta = spec.timestamp(times["exited"]) - spec.timestamp(times[begin])
        return int(delta.total_seconds())

    return dict(
        spawned_at=times.get("spawn"),
        ready_at=times.get("ready"),
        started_at=times.get("started"),
        process_seconds=span("spawn"),
        entry_seconds=span("started"),
        clock_reversed=not ordered,
    )


def checks(contract: Record, entry: Record) -> list[Record]:
    """Do not assign the local fence time to the untimestamped remote preflight."""
    rows: list[Record] = []

    def add(stage: str, facts: Record) -> None:
        evidence.admission(contract, facts)
        devices = [
            dict(
                **device(card["uuid"]),
                total_mib=card["total_mib"],
                free_mib=card["free_mib"],
                used_mib=card["used_mib"],
                utilization=card["utilization"],
            )
            for card in wire.cards(facts["gpu"])
        ]
        row = dict(
            stage=stage,
            cpu=facts["cpu"],
            memory_mib=facts["memory_mib"],
            gpu=devices[0] if len(devices) == 1 else None,
        )
        if len(devices) == 2:
            row["devices"] = devices
        rows.append(row)

    preflight = entry.get("preflight")
    if preflight is not None:
        codec.fields(preflight, "contract observed")
        require(preflight["contract"] == wire.h("contract", contract), "PREFLIGHT_MISMATCH", 5)
        add("preflight", preflight["observed"])
    for event in (entry.get("status") or {}).get("events", []):
        if event["kind"] == "spawn":
            add("spawn", event["data"]["capacity"])
    return rows
