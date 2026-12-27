"""Read-only settlement of local grants and calls before a private records export."""

from __future__ import annotations

import re
import sqlite3
from datetime import timedelta
from pathlib import Path

from .. import transport
from ..execution import codec, ledger
from ..private import Record, decode, digest, encode, require
from ..scheduling import spec
from . import access, protocol

# Historical read programs only. Never add this grant to access.OPERATIONS.
_ARCHIVED_PROGRAMS = (
    "fc7fc7179ebcd31aa4c47d1d24420559c936943c95221d757cf148cb0165b95a",
    "e31c28f8077d8142f8918767ea3de70cd6b6e22cff2352fd70377945cddf61a4",
)

_INTENTS = {"research-" + action for action in access.OPERATIONS}


def _grant(
    home: Path, actor: str, key: str, stamp: str, at: str, row: tuple[object, ...]
) -> Record:
    ident, checksum, raw, revoked = row
    require(key == ident and re.fullmatch(r"[a-f0-9]{32}", key) and isinstance(raw, bytes))
    assert isinstance(raw, bytes)
    grant = decode(raw)
    codec.timestamp(grant["issued"])
    codec.timestamp(grant["expires"])
    codec.timestamp(revoked)
    codec.sha(grant["authority"])
    codec.sha(grant["scope"])
    codec.sha(grant["binding"])
    if grant["recovery"] is not None:
        codec.uuid(grant["recovery"])
    actions = grant["actions"]
    require(
        encode(grant) == raw
        and digest(grant) == stamp == checksum
        and grant["operator"] == actor
        and grant["home"] == str(home)
        and grant["issued"] <= at < grant["expires"]
        and isinstance(revoked, str)
        and at <= revoked
        and actions == sorted(set(actions))
        and actions
        and (set(actions) <= access.OPERATIONS or actions == ["postboot"])
    )
    if actions == ["postboot"]:
        codec.fields(
            grant,
            "policy operator home host binding actions issued expires authority scope "
            "recovery max_storage",
        )
        require(
            grant["policy"] == "research-v1"
            and grant["recovery"] is not None
            and grant["authority"] == protocol.h("postboot-terminal-v1", grant["scope"])
            and grant["max_storage"] == access.MAX_STORAGE
            and spec.timestamp(grant["expires"]) - spec.timestamp(grant["issued"])
            <= timedelta(minutes=4)
        )
    if "via" in grant:
        from . import route_recovery

        via = grant["via"]
        require(
            grant["policy"] == "route-status-1"
            and grant["scope"] == route_recovery.authority(via)
            and grant["binding"] == via["primary"]
            and grant["recovery"] == via["attempt"]
            and actions == ["hello", "status"]
        )
    else:
        require(grant["policy"] == "research-v1")
    return dict(grant, last_intent=at, revoked=revoked)


def _authorized(grant: Record, intent: Record) -> None:
    action = intent["operation"]
    if "via" in grant:
        from . import route_recovery

        require(
            intent["protocol"] == "route-status-1"
            and intent["logical"] == grant["host"]
            and intent["host"] == route_recovery.channel(grant["via"]["key"])
            and intent["endpoint"] == grant["via"]["alternate"]
        )
    else:
        require(intent["host"] == grant["host"] and action != "download")
        if grant["actions"] == ["postboot"]:
            codec.fields(
                intent,
                "id host operation grant at binding scope attempt timeout argv stdin sent_bytes "
                "response_limit stderr_limit protocol authorization program",
            )
            codec.sha(intent["argv"])
            codec.sha(intent["stdin"])
            codec.integer(intent["sent_bytes"], 1, 65536)
            require(
                action == "read"
                and intent["protocol"] == "postboot-1"
                and intent["authorization"] == "postboot"
                and intent["program"] in _ARCHIVED_PROGRAMS
                and type(intent["timeout"]) is int
                and intent["timeout"] == 110
                and type(intent["stderr_limit"]) is int
                and intent["stderr_limit"] == 8192
                and intent["response_limit"] in (65536, transport.RESEARCH_OUT)
                and not grant.get("read_seen")
            )
            grant["read_seen"] = True
            action = "postboot"
        elif "protocol" in intent:
            # Object ranges use read for the timeline but only a download grant can send them.
            require(
                intent["protocol"] == "object-1"
                and action == "read"
                and intent["authorization"] == "download"
                and grant["actions"] == ["download"]
            )
            action = "download"
    require(
        action in grant["actions"]
        and grant["scope"] == intent["scope"]
        and grant["binding"] == intent["binding"]
        and (grant["recovery"] is None or grant["recovery"] == intent["attempt"])
    )


def _call(
    grants: dict[str, Record], key: str, op: str, stamp: str, at: str, row: tuple[object, ...]
) -> tuple[str, str]:
    ident, host, grant_id, raw, outcome, size, finish = row
    require(key == ident and re.fullmatch(r"[a-f0-9]{32}", key))
    require(isinstance(raw, bytes) and isinstance(grant_id, str))
    assert isinstance(raw, bytes) and isinstance(grant_id, str)
    grant = grants[grant_id]
    intent = decode(raw)
    codec.timestamp(intent["at"])
    codec.timestamp(finish)
    codec.integer(intent["response_limit"], 1, transport.OBJECT_OUT)
    require(
        encode(intent) == raw
        and digest(intent) == stamp
        and op == "research-" + intent["operation"]
        and key == intent["id"]
        and host == intent["host"]
        and grant_id == intent["grant"]
        and grant["last_intent"] <= intent["at"] <= at <= grant["revoked"]
        and intent["at"] < grant["expires"]
        and isinstance(outcome, str)
        and outcome
        and isinstance(finish, str)
        and at <= finish
    )
    assert isinstance(outcome, str) and isinstance(finish, str)
    if outcome == "TRANSPORT_OK":
        codec.integer(size, 0, intent["response_limit"])
    else:
        require(size is None)
    _authorized(grant, intent)
    grant["last_intent"] = at
    return outcome, finish


def check(home: Path, db: sqlite3.Connection) -> None:
    """Replay three append orders once, including on older ledgers without an audit index."""
    actor, now = ledger.actor(), codec.now()
    grants: dict[str, Record] = {}
    revoked: dict[str, tuple[str, str]] = {}
    pending: dict[str, tuple[str, str]] = {}
    permissions = db.execute("SELECT id,digest,body,revoked FROM research_grants ORDER BY rowid")
    calls = db.execute(
        "SELECT id,host,grant_id,intent,outcome,received,finished "
        "FROM research_calls ORDER BY rowid"
    )
    # Runs and deployments use longer IDs. A survey observation has the same
    # operation name and ID shape as a call, but belongs to the observation table.
    for key, at, owner, op, stamp in db.execute(
        "SELECT subject,at,actor,operation,outcome FROM audit AS a WHERE operation IN "
        "('research-authority','research-revoke','research-transport') OR "
        "(length(subject)=32 AND (operation!='research-survey' OR NOT EXISTS "
        "(SELECT 1 FROM research_observations WHERE id=a.subject AND kind='survey'))) "
        "ORDER BY rowid"
    ):
        if op not in _INTENTS and op not in (
            "research-authority",
            "research-revoke",
            "research-transport",
        ):
            continue
        codec.timestamp(at)
        require(owner == actor and at <= now)
        if op == "research-authority":
            grants[key] = _grant(home, actor, key, stamp, at, next(permissions, ()))
        elif op == "research-revoke":
            require(stamp == "REVOKED")
            if key in grants:
                grant = grants.pop(key)
                require(grant["last_intent"] <= at)
                end = grant["revoked"]
            else:
                # Legacy clients rewrote the time and appended a new event on each cleanup.
                end, prior = revoked[key]
                require(prior <= end)
            revoked[key] = end, at
        elif op == "research-transport":
            # Previously authorized I/O can legitimately finish after revocation.
            outcome, finish = pending.pop(key)
            require(stamp == outcome and finish <= at)
        else:
            pending[key] = _call(grants, key, op, stamp, at, next(calls, ()))
    require(not grants and not pending)
    require(next(permissions, None) is None and next(calls, None) is None)
    require(all(end <= recorded for end, recorded in revoked.values()))
