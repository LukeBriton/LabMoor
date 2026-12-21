"""Replay durable v3 facts. No transport result implies a process result."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from ..execution.codec import fields, integer, now, sha
from ..private import Problem, Record, require
from . import protocol as wire

TERMINAL = frozenset({"SUCCEEDED", "FAILED", "CANCELLED", "REJECTED"})


def valid(value: object) -> None:
    require(value, "INVALID_RECEIPT", 5)


def event(ref: Record, previous: list[Record], kind: str, data: Record) -> Record:
    prior = previous[-1]["digest"] if previous else wire.h("origin", ref)
    record = dict(index=len(previous) + 1, prior=prior, at=now(), kind=kind, data=data)
    return dict(record, digest=wire.h("event", record))


def process(data: Record, uid: int) -> None:
    fields(data, "pid uid start")
    integer(data["pid"], 1, 2**31 - 1)
    integer(data["uid"], uid, uid)
    integer(data["start"], 1, 2**63 - 1)


def startup(contract: Record, ready: Record, child: Record, executable: list[int]) -> None:
    fields(ready, "pid executable python packages gpu")
    integer(ready["pid"], child["pid"], child["pid"])
    valid(ready["executable"] == executable and all(type(i) is int for i in ready["executable"]))
    version = ready["python"]
    valid(
        type(version) is list
        and len(version) == 3
        and all(type(i) is int for i in version)
        and version >= [3, 8, 0]
    )
    packages = ready["packages"]
    valid(isinstance(packages, list) and len(packages) == len(contract["inputs"]["imports"]))
    for name, item in zip(contract["inputs"]["imports"], packages, strict=True):
        fields(item, "name version")
        valid(
            item["name"] == name
            and (
                item["version"] is None
                or isinstance(item["version"], str)
                and len(item["version"]) <= 60
            )
        )
    selected = wire.cards(contract["gpu"])
    observed = wire.cards(ready["gpu"])
    valid(len(observed) == len(selected))
    for card, actual in zip(selected, observed, strict=True):
        fields(actual, "uuid count integer_result torch cuda driver_api total_mib")
        integer(actual["count"], len(selected), len(selected))
        integer(actual["total_mib"], max(1, card["total_mib"] - 512), card["total_mib"] + 512)
        integer(actual["driver_api"], 1, 10**7)
        valid(
            actual["uuid"] == card["uuid"]
            and actual["integer_result"] == [4, 6]
            and all(type(x) is int for x in actual["integer_result"])
            and all(
                isinstance(actual[k], str) and 1 <= len(actual[k]) <= 60 for k in ("torch", "cuda")
            )
        )


def admission(contract: Record, result: Record) -> None:
    fields(result, "cpu memory_mib gpu environment references")
    spec = contract["inputs"]
    integer(result["cpu"], spec["cpu"], 2**20)
    integer(result["memory_mib"], spec["memory_mib"], 2**40)
    env = contract["env"]
    valid(
        result["environment"] == (env["fingerprint"] if env else None)
        and result["references"] == [r["identity"] for r in contract["references"]]
    )
    selected = wire.cards(contract["gpu"])
    observed = wire.cards(result["gpu"])
    valid(len(observed) == len(selected))
    for card, actual in zip(selected, observed, strict=True):
        fields(actual, "uuid driver total_mib free_mib used_mib utilization")
        valid(all(actual[k] == card[k] for k in ("uuid", "driver", "total_mib")))
        integer(actual["free_mib"], card["min_free_mib"], card["total_mib"])
        legacy = contract.get("runner") not in wire.BUDGET_RUNNERS
        integer(actual["used_mib"], 0, wire.LEGACY_USED_MIB if legacy else card["total_mib"])
        limit = wire.utilization_limit(legacy=legacy, shared="shared" in card)
        integer(actual["utilization"], 0, limit)


def files(spec: Record, items: Any) -> None:
    expected = {name: "log" for name in wire.LOGS}
    expected.update({name: "artifact" for name in spec["outputs"]})
    expected.update({name: "checkpoint" for name in spec["checkpoints"]})
    valid(type(items) is list and len(items) == len(expected))
    total = 0
    for item in items:
        fields(item, "name kind bytes sha256 identity truncated error")
        name, kind = item["name"], item["kind"]
        valid(type(name) is str and name in expected and expected.pop(name) == kind)
        valid(type(item["truncated"]) is bool and (kind == "log" or not item["truncated"]))
        if item["error"] is not None:
            valid(item["error"] in ("MISSING", "UNSAFE", "LIMIT", "CHANGED", "IO", "SENSITIVE"))
            valid(all(item[k] is None for k in ("bytes", "sha256", "identity")))
            continue
        sha(item["identity"])
        integer(item["bytes"], 0, 2**63 - 1)
        if kind == "checkpoint":
            valid(item["sha256"] is None)
        else:
            sha(item["sha256"])
        if kind == "log":
            valid(item["bytes"] <= spec["log_bytes"])
        elif kind == "artifact":
            total += item["bytes"]
    valid(total <= spec["artifact_bytes"])


def replay(sub: Record, events: list[Record], node: Record) -> Record:
    ref = wire.reference(sub)
    contract = sub["contract"]
    valid(type(events) is list and 1 <= len(events) <= 20)
    last = wire.h("origin", ref)
    phase = "NONE"
    supervisor = child = ready = reason = signal = code = error = None
    outputs: list[Record] = []
    executable: list[int] = []
    for count, entry in enumerate(events, 1):
        fields(entry, "index prior at kind data digest")
        integer(entry["index"], count, count)
        valid(entry["prior"] == last)
        raw = {k: v for k, v in entry.items() if k != "digest"}
        last = wire.h("event", raw)
        valid(entry["digest"] == last)
        try:
            stamp = datetime.fromisoformat(entry["at"])
            valid(stamp.tzinfo == UTC and stamp.isoformat(timespec="seconds") == entry["at"])
        except (ValueError, TypeError) as exc:
            raise Problem("INVALID_RECEIPT", 5) from exc
        kind = entry["kind"]
        data = entry["data"]
        valid(type(data) is dict and phase not in TERMINAL)
        if kind == "accepted":
            fields(data, "boot uid")
            valid(phase == "NONE" and data["boot"] == node["boot"])
            integer(data["uid"], node["uid"], node["uid"])
            phase = "ACCEPTED"
        elif kind == "supervisor":
            valid(phase == "ACCEPTED")
            process(data, node["uid"])
            supervisor = data
            phase = "SUPERVISING"
        elif kind == "rejected":
            valid(phase in ("ACCEPTED", "SUPERVISING"))
            fields(data, "code")
            wire.text(data["code"], wire.CODE)
            error = data["code"]
            phase = "REJECTED"
        elif kind == "spawn":
            fields(data, "child capacity executable")
            valid(phase == "SUPERVISING")
            child = data["child"]
            process(child, node["uid"])
            admission(contract, data["capacity"])
            executable = data["executable"]
            valid(
                type(executable) is list
                and len(executable) == 2
                and all(type(i) is int for i in executable)
            )
            phase = "SPAWNED"
        elif kind == "ready":
            valid(phase == "SPAWNED" and child is not None and reason is None)
            assert child is not None
            startup(contract, data, child, executable)
            ready = data
            phase = "READY"
        elif kind == "started":
            valid(phase == "READY" and not data and reason is None)
            phase = "STARTED"
        elif kind in ("cancel_requested", "deadline"):
            valid(phase in ("SPAWNED", "READY", "STARTED") and reason is None and not data)
            valid(kind != "deadline" or contract["inputs"]["seconds"] > 0)
            reason = kind
        elif kind in ("signal_sent", "signal_unverified"):
            valid(reason is not None and signal is None and not data)
            signal = kind
        elif kind == "exited":
            valid(phase in ("SPAWNED", "READY", "STARTED"))
            fields(data, "code files output_error")
            code = data["code"]
            integer(code, -127, 255)
            valid(type(data["output_error"]) is bool)
            outputs = data["files"]
            files(contract["inputs"], outputs)
            if phase != "STARTED":
                error = "START_UNVERIFIED"
            elif data["output_error"]:
                error = "OUTPUT_ERROR"
            if reason == "cancel_requested" and signal == "signal_sent" and code == -15:
                phase = "CANCELLED"
            elif phase == "STARTED" and code == 0:
                phase = "SUCCEEDED"
            else:
                phase = "FAILED"
        else:
            raise Problem("INVALID_RECEIPT", 5)
    return dict(
        phase=phase,
        supervisor=supervisor,
        child=child,
        ready=ready,
        reason=reason,
        signal=signal,
        code=code,
        error=error,
        files=outputs,
    )


def reconcile(sub: Record, node: Record, prior: Record | None, observation: Record) -> Record:
    fields(observation, "ref events live pending boot")
    valid(observation["ref"] == wire.reference(sub) and observation["boot"] == node["boot"])
    for key in ("live", "pending"):
        valid(type(observation[key]) is bool)
    events = observation["events"]
    facts = replay(sub, events, node)
    if prior:
        old = prior["events"]
        require(events[: len(old)] == old, "RECEIPT_CONFLICT", 5)
        if prior["phase"] in TERMINAL:
            valid(events == old)
    if facts["phase"] in TERMINAL:
        valid(not observation["live"])
        state = facts["phase"]
    elif observation["live"]:
        valid(bool(facts["supervisor"]))
        state = "RUNNING" if facts["phase"] == "STARTED" else "STARTING"
    else:
        state = "UNKNOWN"
    return dict(
        facts, execution=state, events=events, pending=observation["pending"], observed_at=now()
    )
