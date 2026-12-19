"""Separate controller approvals, host events, admission measurements and compute."""

from __future__ import annotations

from ..execution import codec
from ..private import Record, require
from ..scheduling import spec
from . import evidence
from . import protocol as wire
from .exposure import device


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
        card = facts["gpu"]
        rows.append(
            dict(
                stage=stage,
                cpu=facts["cpu"],
                memory_mib=facts["memory_mib"],
                gpu=dict(
                    **device(card["uuid"]),
                    total_mib=card["total_mib"],
                    free_mib=card["free_mib"],
                    used_mib=card["used_mib"],
                    utilization=card["utilization"],
                )
                if card
                else None,
            )
        )

    preflight = entry.get("preflight")
    if preflight is not None:
        codec.fields(preflight, "contract observed")
        require(preflight["contract"] == wire.h("contract", contract), "PREFLIGHT_MISMATCH", 5)
        add("preflight", preflight["observed"])
    for event in (entry.get("status") or {}).get("events", []):
        if event["kind"] == "spawn":
            add("spawn", event["data"]["capacity"])
    return rows
