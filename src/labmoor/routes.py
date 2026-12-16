"""Pure classification of one pinned, non-verbose EasyTier route-list response."""

import re
from dataclasses import dataclass
from typing import Literal

from .easytier import ipv4
from .private import Problem, Record, decode, digest, require

Policy = Literal["direct", "single-relay", "trusted-overlay"]


def resolve(policy: Policy | None, via: str | None) -> Policy:
    if policy is None:
        return "direct" if via is None else "single-relay"
    require(
        policy in ("direct", "single-relay", "trusted-overlay")
        and (policy == "single-relay") == (via is not None),
        "INVALID_ROUTE_POLICY",
        3,
    )
    return policy


@dataclass(frozen=True, repr=False)
class Route:
    kind: str
    policy: Policy
    local_id: str | None = None
    length: int | None = None
    hop: str | None = None
    neighbor: bool | None = None
    rejection: str | None = None

    def summary(self) -> Record:
        return dict(
            kind=self.kind,
            policy=self.policy,
            path_len=self.length,
            has_next_hop=self.hop is not None,
            direct_neighbor=self.neighbor,
            rejection=self.rejection,
        )

    def allowed(self) -> str | None:
        if self.rejection:
            raise Problem("UNAPPROVED_ROUTE", 3)
        if self.kind in ("direct", "indirect"):
            return self.local_id
        return None


def address(value: object) -> str:
    if not isinstance(value, str) or not re.fullmatch(
        r"[0-9.]{7,15}(?:/(?:[0-9]|[12][0-9]|3[0-2]))?", value
    ):
        raise Problem("INVALID_ROUTES", 5)
    try:
        return ipv4(value.partition("/")[0])
    except Problem:
        raise Problem("INVALID_ROUTES", 5) from None


def classify(
    raw: bytes, build: str, target: str, via: str | None, *, policy: Policy | None = None
) -> Route:
    policy = resolve(policy, via)
    require(len(raw) <= 65536, "OBSERVER_OUTPUT_LIMIT", 5)
    rows = decode(b'{"routes":' + raw + b"}", "INVALID_ROUTES")
    table = rows["routes"]
    require(
        set(rows) == {"routes"}
        and isinstance(table, list)
        and 1 <= len(table) <= 256
        and all(isinstance(row, dict) for row in table),
        "INVALID_ROUTES",
        5,
    )
    local = table[0]
    require(
        local.get("version") == build
        and local.get("hostname") == "labmoor"
        and type(local.get("path_len")) is int
        and local["path_len"] == 0
        and local.get("next_hop_ipv4") == "-",
        "WRONG_CORE",
        3,
    )
    routes = {}
    for row in table:
        if row is not local:
            cost = row.get("path_len")
            require(type(cost) is int and 1 <= cost <= 2147483647, "INVALID_ROUTES", 5)
            hop_field = row.get("next_hop_ipv4")
            if cost == 1:
                require(hop_field == "DIRECT", "INVALID_ROUTES", 5)
            elif hop_field != "":
                address(hop_field)
        if row.get("ipv4") == "":
            continue
        key = address(row.get("ipv4"))
        require(key not in routes, "AMBIGUOUS_ROUTE", 3)
        routes[key] = row
    if not local["ipv4"]:
        return Route("local-pending", policy)
    own = address(local["ipv4"])
    require(own != target and own != via, "AMBIGUOUS_ROUTE", 3)
    identity = digest(local["ipv4"])
    if target not in routes:
        return Route("target-pending", policy, identity)
    dest = routes[target]
    length = dest["path_len"]
    next_hop = dest["next_hop_ipv4"]
    if length == 1:
        return Route(
            "direct",
            policy,
            identity,
            length,
            rejection="RELAY_REQUIRED" if via is not None else None,
        )
    # The pinned CLI emits an empty string for an unaddressed next hop.
    hop = None if next_hop == "" else address(next_hop)
    require(hop not in (own, target), "AMBIGUOUS_ROUTE", 3)
    neighbor = routes[hop]["path_len"] == 1 if hop in routes else None
    reason = None
    if length != 2:
        reason = "UNSUPPORTED_PATH_LENGTH"
    elif policy == "trusted-overlay":
        # An empty projection cannot be associated with a particular neighbor.
        if hop is not None and not neighbor:
            reason = "NEXT_HOP_NOT_DIRECT"
    elif not hop:
        reason = "NEXT_HOP_UNAVAILABLE"
    elif via != hop:
        reason = "UNAPPROVED_NEXT_HOP"
    elif not neighbor:
        reason = "NEXT_HOP_NOT_DIRECT"
    return Route("indirect", policy, identity, length, hop, neighbor, reason)
