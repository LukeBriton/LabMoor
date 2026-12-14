"""Local, non-persistent preview of a small synthetic EasyTier TOML subset."""

import tomllib
from pathlib import Path

from .private import Problem, Record, read, require


def preview(path: Path, version: str) -> Record:
    require(version in ("2.4.3", "2.6.4"), "UNSUPPORTED_CORE_VERSION")
    try:
        data = tomllib.loads(read(path, 65536).decode("utf-8"))
    except (ValueError, RecursionError) as exc:
        raise Problem("INVALID_OVERLAY_TOML") from exc
    require(set(data) <= {"network_identity", "flags", "peer"}, "UNSUPPORTED_OVERLAY_FIELD")
    identity = data.get("network_identity", {})
    require(
        isinstance(identity, dict)
        and set(identity) <= {"network_name", "network_secret"}
        and isinstance(identity.get("network_name"), str)
        and identity["network_name"].strip()
        and isinstance(identity.get("network_secret", ""), str),
        "INVALID_OVERLAY_IDENTITY",
    )
    flags = data.get("flags", {})
    require(
        isinstance(flags, dict)
        and set(flags) <= {"no_tun"}
        and isinstance(flags.get("no_tun", False), bool),
        "UNSUPPORTED_OVERLAY_FLAGS",
    )
    peers = data.get("peer", [])
    require(
        isinstance(peers, list)
        and len(peers) <= 32
        and all(
            isinstance(p, dict)
            and set(p) == {"uri"}
            and isinstance(p["uri"], str)
            and 1 <= len(p["uri"]) <= 512
            for p in peers
        ),
        "INVALID_OVERLAY_PEERS",
    )
    return {
        "preview_only": True,
        "version_hint": version,
        "secret_present": "network_secret" in identity,
        "peer_count": len(peers),
        "no_tun_requested": flags.get("no_tun"),
        "saved": False,
        "runtime_validated": False,
    }
