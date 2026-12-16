"""Approval and observation storage. A cache file is never a connection permit."""

import hashlib
import re
from datetime import UTC, datetime
from pathlib import Path

from . import transport
from .inventory import Host, local_path
from .observations import validate
from .private import Problem, Record, decode, digest, read, require, write

TTL = 300
FAILURES = {
    "SSH_TIMEOUT",
    "SSH_UNAVAILABLE",
    "SSH_TRUST_AUTH_OR_CONNECTION_FAILED",
    "OUTPUT_LIMIT",
    "INCOMPLETE_RESPONSE",
    "PROBE_UNAVAILABLE",
    "INVALID_OBSERVATION",
    "CREDENTIAL_UNAVAILABLE",
    "INSPECTION_FAILED",
}


def now() -> datetime:
    return datetime.now(UTC).replace(microsecond=0)


def record_path(root: Path, host: Host, kind: str) -> Path:
    return root / "state" / f"{kind}-{host.id}.json"


def scope_info(scope: Record) -> Record:
    require(
        (
            set(scope) == {"system", "gpu", "envs"}
            or (
                set(scope) == {"system", "gpu", "envs", "gpu_details"}
                and scope["gpu_details"] is True
                and scope["gpu"] is True
            )
        )
        and type(scope["system"]) is bool
        and type(scope["gpu"]) is bool
        and isinstance(scope["envs"], list)
        and len(scope["envs"]) <= 8,
        "INVALID_SCOPE",
    )
    for folder in scope["envs"]:
        require(
            isinstance(folder, str)
            and len(folder) <= 160
            and all(
                re.fullmatch(r"[A-Za-z0-9_.-]{1,64}", p) and p not in (".", "..")
                for p in folder.split("/")
            ),
            "INVALID_SCOPE",
        )
    return {
        "system": scope["system"],
        "gpu": scope["gpu"],
        "env_count": len(scope["envs"]),
        **({"gpu_details": True} if scope.get("gpu_details") else {}),
    }


def binding(host: Host, scope: Record) -> str:
    try:
        trust = read(local_path(host.known_hosts), 1048576)
    except (OSError, Problem) as exc:
        raise Problem("TRUST_UNAVAILABLE", 3) from exc
    require(bool(trust.strip()) and b"PRIVATE KEY" not in trust, "TRUST_UNAVAILABLE", 3)
    return digest(
        [
            host.profile,
            scope,
            hashlib.sha256(trust).hexdigest(),
            *(["gpu-v2"] if scope["gpu"] else []),
        ]
    )


def authorize(root: Path, host: Host, scope: Record, confirm: str | None) -> Record:
    public = scope_info(scope)
    key = binding(host, scope)
    if confirm is not None:
        require(confirm == key, "PREVIEW_CHANGED", 3)
        write(
            record_path(root, host, "permit"),
            {"profile": host.profile, "binding": key, "scope": scope},
        )
    return {
        "host": host.id,
        "profile": host.profile,
        "binding": key,
        "scope": public,
        "authorized": confirm is not None,
    }


def permit(root: Path, host: Host) -> Record:
    path = record_path(root, host, "permit")
    require(path.is_file(), "NOT_AUTHORIZED", 3)
    data = decode(read(path))
    require(data.get("profile") == host.profile, "IDENTITY_INVALIDATED", 3)
    require(isinstance(data.get("scope"), dict), "INVALID_SCOPE", 3)
    scope_info(data["scope"])
    require(data.get("binding") == binding(host, data["scope"]), "IDENTITY_INVALIDATED", 3)
    return data


def timestamp(value: object) -> datetime:
    require(isinstance(value, str) and len(value) == 25, "CACHE_INVALID", 5)
    parsed = datetime.fromisoformat(str(value))
    require(
        parsed.tzinfo == UTC and parsed <= now() and parsed.isoformat() == value,
        "CACHE_INVALID",
        5,
    )
    return parsed


def load_cache(path: Path, host: Host, grant: Record) -> Record:
    try:
        d = decode(read(path))
        require(
            set(d)
            == {"version", "host", "binding", "scope", "ttl", "observed_at", "data", "failure"}
            and type(d["version"]) is int
            and d["version"] == 1
            and type(d["ttl"]) is int
            and d["ttl"] == TTL,
            "CACHE_INVALID",
            5,
        )
        require(
            d["host"] == host.id
            and d["binding"] == grant["binding"]
            and digest(d["scope"]) == digest(scope_info(grant["scope"])),
            "IDENTITY_INVALIDATED",
            3,
        )
        if d["data"] is not None:
            require(isinstance(d["data"], dict), "CACHE_INVALID", 5)
            timestamp(d["observed_at"])
            validate(d["data"], d["scope"])
        else:
            require(d["observed_at"] is None, "CACHE_INVALID", 5)
        failure = d["failure"]
        if failure is not None:
            require(
                set(failure) == {"code", "at"} and failure["code"] in FAILURES, "CACHE_INVALID", 5
            )
            timestamp(failure["at"])
        return d
    except (ValueError, KeyError, TypeError, AttributeError, OverflowError) as exc:
        raise Problem("CACHE_INVALID", 5) from exc


def transfer(root: Path, host: Host, restore: bool) -> Record:
    source = record_path(root, host, "cache")
    target = record_path(root, host, "backup")
    # Only the public record moves. A new installation must be separately authorized.
    grant = permit(root, host)
    if restore:
        source, target = target, source
    data = load_cache(source, host, grant)
    write(target, data)
    return {"host": host.id, "restored": restore, "observed_at": data["observed_at"]}


def observe(root: Path, host: Host, refresh: bool) -> Record:
    grant = permit(root, host)
    path = record_path(root, host, "cache")
    hold = record_path(root, host, "unverified")
    scope = scope_info(grant["scope"])
    d: Record = dict(
        version=1,
        host=host.id,
        binding=grant["binding"],
        scope=scope,
        ttl=TTL,
        observed_at=None,
        data=None,
        failure=None,
    )
    if path.exists():
        try:
            d = load_cache(path, host, grant)
        except Problem as exc:
            if not refresh or exc.code != "IDENTITY_INVALIDATED":
                raise
    hint = None
    if refresh:
        try:
            payload = transport.inspect_host(host, grant["scope"])
            new = decode(payload, "INVALID_OBSERVATION")
            validate(new, scope)
            d.update(data=new, observed_at=now().isoformat(), failure=None)
        except Problem as exc:
            if isinstance(exc, transport.TransportFailure):
                hint = exc.hint
            elif exc.code in {"INVALID_OBSERVATION", "INCOMPLETE_RESPONSE", "OUTPUT_LIMIT"}:
                hint = "OBSERVATION"
            elif exc.code == "CREDENTIAL_UNAVAILABLE":
                hint = "PUBLIC_KEY"
            else:
                hint = "UNKNOWN"
            if exc.code == "SSH_TRUST_AUTH_OR_CONNECTION_FAILED":
                # An old backup or a later timeout must not clear an identity failure.
                write(hold, {"version": 1})
            d["failure"] = {
                "code": exc.code if exc.code in FAILURES else "INSPECTION_FAILED",
                "at": now().isoformat(),
            }
        require(permit(root, host) == grant, "IDENTITY_INVALIDATED", 3)
        write(path, d)
        if d["failure"] is None:
            hold.unlink(missing_ok=True)
    missing = []
    if d["data"] is None:
        state = "unavailable"
    else:
        missing = validate(d["data"], scope)
        age = (now() - timestamp(d["observed_at"])).total_seconds()
        state = "stale" if age >= TTL or d["failure"] else "fresh"
    if (
        hold.exists()
        or (root / "managed" / f"unverified-{host.id}.json").exists()
        or (d["failure"] and d["failure"]["code"] == "SSH_TRUST_AUTH_OR_CONNECTION_FAILED")
    ):
        state = "identity_unverified"
        d["data"] = None
        missing = []
    return {
        **d,
        **({"diagnostic_hint": hint} if hint else {}),
        "state": state,
        "cached": not refresh,
        "missing": missing,
        "runtime_usability": "unverified",
    }
