"""A bounded event history is also the atomic receipt. Derive state only after replay."""

import base64
from typing import Any

from ..private import Problem, Record, require
from .codec import check, fields, identifier, integer, now, reference, timestamp, uuid

TERMINAL = ("SUCCEEDED", "FAILED", "CANCELLED", "INTERRUPTED")


def event(sub: Record, history: list[Record], kind: str, **payload: Any) -> Record:
    return dict(
        schema_version=1,
        event_id=identifier(),
        at=now(),
        kind=kind,
        payload=payload,
        sequence=len(history) + 1,
        **reference(sub),
    )


def process(value: Record, uid: int) -> None:
    fields(value, "uid pid start")
    integer(value["uid"], uid, uid)
    integer(value["pid"], 2, 2**31 - 1)
    integer(value["start"], 1, 2**63 - 1)


def replay(sub: Record, history: list[Record]) -> Record:
    check(isinstance(history, list) and 1 <= len(history) <= 16)
    s = sub["spec"]
    result: Record = dict(
        execution="STARTING",
        control="NONE",
        output_error=False,
        supervisor=None,
        child=None,
        exit_code=None,
        reason=None,
    )
    ids = set()
    pending = 0
    signals: list[int] = []
    trigger = None
    for i, item in enumerate(history, 1):
        fields(
            item,
            "schema_version event_id at kind payload sequence run_id attempt_id submission_digest",
        )
        integer(item["schema_version"], 1, 1)
        uuid(item["event_id"])
        timestamp(item["at"])
        check(item["event_id"] not in ids)
        ids.add(item["event_id"])
        require(reference(item) == reference(sub), "CONFLICT", 5)
        require(type(item["sequence"]) is int and item["sequence"] == i, "EVENT_GAP", 5)
        k, p = item["kind"], item["payload"]
        check(isinstance(k, str) and isinstance(p, dict))
        if i == 1:
            fields(p, "boot uid executable_sha256 entry_sha256")
            uuid(p["boot"])
            integer(p["uid"], s["uid"], s["uid"])
            check(
                k == "accepted"
                and all(p[key] == s[key] for key in ("executable_sha256", "entry_sha256"))
            )
            result["boot"] = p["boot"]
            result["accepted_at"] = item["at"]
        elif k == "supervisor":
            check(i == 2)
            process(p, s["uid"])
            result["supervisor"] = p
        elif k == "launch_error":
            fields(p, "reason")
            check(
                i in (2, 3)
                and result["child"] is None
                and i == len(history)
                and p["reason"]
                in (
                    "SUPERVISOR_LAUNCH",
                    "INPUT_CHANGED",
                    "APPROVAL_EXPIRED",
                    "SPAWN",
                    "IDENTITY_MISMATCH",
                    "PERSISTENCE",
                )
            )
            result.update(execution="UNKNOWN", reason=p["reason"])
        elif k == "started":
            check(i == 3 and result["supervisor"] is not None)
            process(p, s["uid"])
            check(p["pid"] != result["supervisor"]["pid"])
            result.update(child=p, execution="RUNNING", started_at=item["at"])
        else:
            check(result["child"] is not None)
            if k == "output_error":
                check(not p and not result["output_error"])
                result["output_error"] = True
            elif k in ("cancel_requested", "deadline"):
                check(not p and trigger is None)
                trigger = k
                if k == "cancel_requested":
                    result["control"] = "CANCEL_REQUESTED"
            elif k == "signal_requested":
                fields(p, "signal")
                check(
                    trigger
                    and not pending
                    and result["reason"] is None
                    and len(signals) < 2
                    and (not signals or s["escalate"])
                )
                pending = 9 if signals else 15
                integer(p["signal"], pending, pending)
            elif k == "signal_sent":
                fields(p, "signal")
                check(pending)
                integer(p["signal"], pending, pending)
                signals.append(pending)
                pending = 0
            elif k == "signal_unverified":
                check(not p and pending and result["reason"] is None)
                result["reason"] = "IDENTITY_MISMATCH"
                pending = 0
            else:
                fields(p, "code stdout_bytes stderr_bytes stdout_truncated stderr_truncated")
                check(k == "exited" and i == len(history) and not pending)
                for name in ("stdout", "stderr"):
                    integer(p[name + "_bytes"], 0, s["output_bytes"])
                    check(type(p[name + "_truncated"]) is bool)
                rc = p["code"]
                integer(rc, -64, 255)
                state = "SUCCEEDED" if rc == 0 else "FAILED"
                if trigger == "cancel_requested" and -rc in signals:
                    state = "CANCELLED"
                result.update(execution=state, exit_code=rc, output=p)
    return result


def observation(sub: Record, data: Record, log: Record | None = None) -> Record:
    fields(data, "events live boot cancel_pending" + (" log" if log else ""))
    uuid(data["boot"])
    check(type(data["live"]) is bool and type(data["cancel_pending"]) is bool)
    result = replay(sub, data["events"])
    if result["execution"] in TERMINAL:
        check(not data["live"])
    else:
        if result["boot"] != data["boot"]:
            result.update(execution="INTERRUPTED", reason="BOOT_CHANGED")
        elif not data["live"]:
            reason = "PROCESS_UNVERIFIED" if result["supervisor"] else "START_UNVERIFIED"
            result.update(execution="UNKNOWN", reason=result["reason"] or reason)
        else:
            check(result["supervisor"] is not None and result["execution"] != "UNKNOWN")
        if data["cancel_pending"]:
            result["control"] = "CANCEL_REQUESTED"
    if log:
        block = data["log"]
        fields(block, "stream offset base64")
        check(block["stream"] == log["stream"] and isinstance(block["base64"], str))
        integer(block["offset"], log["offset"], log["offset"])
        try:
            raw = base64.b64decode(block["base64"], validate=True)
        except ValueError:
            raise Problem("INVALID_MESSAGE", 5) from None
        check(len(raw) <= log["limit"] and base64.b64encode(raw).decode() == block["base64"])
        if result.get("output"):
            length = result["output"][log["stream"] + "_bytes"]
            require(
                len(raw) == min(log["limit"], max(0, length - log["offset"])), "LOG_UNAVAILABLE", 5
            )
    return result
