"""Offline EasyTier 2.6.4 planning. Nothing here starts a process or writes a profile."""

import hashlib
import ipaddress
import json
import re
import stat
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

from .inventory import Host, local_path
from .private import Problem, Record, digest, local_file, read, require

VERSION = "2.6.4"
POLICIES = ("strict", "no-tun-all-peers", "no-tun-paired-tcp")
# Load-time dependency from the verified 2.6.4 Windows x64 archive.
PACKET_SHA256 = "c7c03a87eac7243ccbe331554624b18803010b740e311fc8cfddb573096eacac"
FLAGS = {
    "no_tun": True,
    "enable_encryption": True,
    "enable_ipv6": False,
    "enable_exit_node": False,
    "proxy_forward_by_system": False,
    "disable_p2p": True,
    "disable_tcp_hole_punching": True,
    "disable_udp_hole_punching": True,
    "disable_sym_hole_punching": True,
    "disable_upnp": True,
    "disable_relay_data": True,
    "relay_all_peer_rpc": False,
    "enable_kcp_proxy": False,
    "enable_quic_proxy": False,
    "enable_udp_broadcast_relay": False,
    "accept_dns": False,
    "disable_kcp_input": True,
    "disable_quic_input": True,
    "disable_relay_kcp": True,
    "disable_relay_quic": True,
    "enable_relay_foreign_network_kcp": False,
    "enable_relay_foreign_network_quic": False,
    "latency_first": False,
}
REPLACED = {
    "instance_name",
    "instance_id",
    "hostname",
    "listeners",
    "rpc_portal",
    "rpc_portal_whitelist",
    "stun_servers",
    "stun_servers_v6",
    "dhcp",
    "ipv4",
}


def literal(value: object) -> str:
    require(
        isinstance(value, str)
        and 0 < len(value) <= 512
        and value.isprintable()
        and "$" not in value,
        "INVALID_NETWORK_VALUE",
    )
    return json.dumps(value, ensure_ascii=False)


def ipv4(value: str) -> str:
    try:
        addr = ipaddress.IPv4Address(value)
    except ValueError:
        raise Problem("IPV4_REQUIRED") from None
    require(
        not (
            addr.is_multicast
            or addr.is_loopback
            or addr.is_link_local
            or addr.is_unspecified
            or addr.is_reserved
        ),
        "INVALID_DESTINATION",
    )
    return str(addr)


def packet_verified(core: Path) -> bool:
    packet = core.with_name("Packet.dll")
    try:
        info = packet.lstat()
        if (
            not stat.S_ISREG(info.st_mode)
            or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
            or not 0 < info.st_size <= 1048576
        ):
            return False
        with packet.open("rb") as stream:
            return hashlib.file_digest(stream, "sha256").hexdigest() == PACKET_SHA256
    except OSError:
        return False


def core_status(core: Path, sha256: str) -> Record:
    local_file(core)
    require(
        core.is_absolute()
        and core.name.lower() in ("easytier-core.exe", "easytier-core")
        and ".." not in core.parts,
        "INVALID_CORE_REFERENCE",
    )
    require(re.fullmatch("[0-9a-fA-F]{64}", sha256), "INVALID_CORE_DIGEST")
    present = core.is_file() and not core.is_symlink()
    verified = False
    if present:
        require(0 < core.stat().st_size <= 268435456, "CORE_SIZE")
        with core.open("rb") as stream:
            verified = hashlib.file_digest(stream, "sha256").hexdigest() == sha256.lower()
    return dict(
        available=present,
        digest_matches=verified,
        packet_dll_verified=packet_verified(core)
        if verified and core.suffix.lower() == ".exe"
        else None,
        version_verified=False,
        process="unknown",
        enrollment="unknown",
        forwarding="unknown",
        ssh_service="unknown",
        host_verification="unverified",
    )


@dataclass(frozen=True, repr=False)
class Plan:
    host: Host
    source: Path
    core: Path
    sha256: str
    port: int
    rpc_port: int
    config: bytes = field(repr=False)
    changes: tuple[str, ...]
    peers: int
    policy: str
    udp_retained: int
    udp_omitted: int
    approval: str
    route_only: bool = False

    def summary(self) -> Record:
        return dict(
            host=self.host.id,
            core_candidate=VERSION,
            peer_count=self.peers,
            profile_policy=self.policy,
            udp_retained=self.udp_retained,
            udp_omitted=self.udp_omitted,
            replaced_fields=self.changes,
            loopback_port=None if self.route_only else self.port,
            route_only=self.route_only,
            loopback_rpc=self.rpc_port,
            approval=self.approval,
            authorized=False,
            saved=False,
            runtime_validated=False,
        )

    def recheck(self) -> None:
        require(
            self
            == plan(
                self.host,
                self.source,
                self.core,
                self.sha256,
                self.port,
                self.rpc_port,
                policy=self.policy,
                route_only=self.route_only,
            ),
            "MANAGED_PLAN_CHANGED",
            3,
        )


def restricted_flags(flags: object, policy: str) -> dict[str, bool]:
    if not isinstance(flags, dict):
        raise Problem("UNREVIEWED_OVERLAY_FLAGS")
    conversion = policy != "strict"
    allowed = set(FLAGS)
    if conversion:
        allowed.update(("bind_device", "dev_name"))
    require(
        flags.keys() <= allowed
        and all(
            type(value) is bool
            if key != "dev_name"
            else isinstance(value, str) and len(value) <= 128 and (not value or value.isprintable())
            for key, value in flags.items()
        ),
        "UNREVIEWED_OVERLAY_FLAGS",
    )
    require(
        not flags.get("enable_exit_node")
        and (conversion or not flags.get("proxy_forward_by_system"))
        and flags.get("enable_encryption", True),
        "UNSAFE_NETWORK_POLICY",
    )
    # No virtual interface exists in this mode. bind_device controls outbound sockets.
    result = FLAGS.copy()
    if "bind_device" in flags:
        result["bind_device"] = flags["bind_device"]
    return result


def overlay_acl(destination: str, port: int, route_only: bool = False) -> list[str]:
    # EasyTier 2.6.4 acl.proto: drop by default, allow one outbound TCP flow.
    lines = []
    for kind, name in ((1, "inbound"), (3, "forward"), (2, "outbound")):
        lines.extend(
            [
                "[[acl.acl_v1.chains]]",
                f'name = "{name}"',
                f"chain_type = {kind}",
                "enabled = true",
                "default_action = 2",
            ]
        )
        if name != "outbound" or route_only:
            lines.append("rules = []")
    if route_only:
        return lines
    # The single rule belongs to the final (outbound) TOML array element.
    return lines + [
        "[[acl.acl_v1.chains.rules]]",
        'name = "ssh"',
        "enabled = true",
        "priority = 1000",
        "protocol = 1",
        "action = 1",
        f'destination_ips = ["{destination}/32"]',
        f'ports = ["{port}"]',
    ]


def plan(
    host: Host,
    source: Path,
    core: Path,
    sha256: str,
    port: int,
    rpc_port: int,
    *,
    policy: str = "strict",
    route_only: bool = False,
) -> Plan:
    require(type(route_only) is bool, "INVALID_PURPOSE")
    require(policy in POLICIES, "UNREVIEWED_OVERLAY_POLICY")
    require(host.mode == "external-overlay", "OVERLAY_PROFILE_REQUIRED")
    require(
        all(type(p) is int and 1024 <= p <= 65535 for p in (port, rpc_port)) and port != rpc_port,
        "INVALID_LOOPBACK_PORTS",
    )
    destination = ipv4(host.address)
    require(core_status(core, sha256)["digest_matches"], "CORE_NOT_VERIFIED", 3)
    trust = read(local_path(host.known_hosts), 1048576)
    require(trust.strip() and b"PRIVATE KEY" not in trust, "TRUST_UNAVAILABLE", 3)
    raw = read(source, 65536)
    try:
        data = tomllib.loads(raw.decode("utf-8-sig"))
    except (ValueError, RecursionError):
        raise Problem("INVALID_OVERLAY_TOML") from None
    require(
        set(data) <= REPLACED | {"network_identity", "peer", "flags"}, "UNREVIEWED_OVERLAY_FIELDS"
    )
    identity = data.get("network_identity", {})
    require(
        isinstance(identity, dict) and set(identity) == {"network_name", "network_secret"},
        "INVALID_OVERLAY_IDENTITY",
    )
    name = literal(identity["network_name"])
    secret = literal(identity["network_secret"])
    flags = data.get("flags", {})
    output_flags = restricted_flags(flags, policy)
    peers = data.get("peer", [])
    require(isinstance(peers, list) and 1 <= len(peers) <= 8, "INVALID_OVERLAY_PEERS")
    lines = [
        'hostname = "labmoor"',
        'instance_name = "labmoor"',
        "listeners = []",
        "stun_servers = []",
        "stun_servers_v6 = []",
        "dhcp = true",
        "[network_identity]",
        f"network_name = {name}",
        f"network_secret = {secret}",
    ]
    seen = set()
    for peer in peers:
        require(
            isinstance(peer, dict) and set(peer) == {"uri"} and isinstance(peer["uri"], str),
            "INVALID_OVERLAY_PEERS",
        )
        match = re.fullmatch(r"(tcp|udp)://([0-9.]{7,15}):([1-9][0-9]{0,4})", peer["uri"])
        if not match or int(match[3]) > 65535:
            raise Problem("INVALID_OVERLAY_PEERS")
        ipv4(match[2])
        require(peer["uri"] not in seen, "DUPLICATE_PEER")
        seen.add(peer["uri"])
    udp = {uri.removeprefix("udp://") for uri in seen if uri.startswith("udp://")}
    omitted = 0
    if policy == "no-tun-paired-tcp":
        require(all("tcp://" + endpoint in seen for endpoint in udp), "UNPAIRED_UDP_PEER")
        omitted = len(udp)
    for peer in peers:
        if omitted and peer["uri"].startswith("udp://"):
            continue
        lines.extend(["[[peer]]", "uri = " + literal(peer["uri"])])
    if not route_only:
        lines.extend(
            [
                "[[port_forward]]",
                'proto = "tcp"',
                f'bind_addr = "127.0.0.1:{port}"',
                f'dst_addr = "{destination}:{host.port}"',
            ]
        )
    lines.extend(["[flags]", 'relay_network_whitelist = ""'])
    lines.extend(f"{key} = {str(value).lower()}" for key, value in output_flags.items())
    lines.extend(overlay_acl(destination, host.port, route_only))
    config = ("\n".join(lines) + "\n").encode()
    changes = tuple(sorted((REPLACED & data.keys()) | {"flags." + key for key in flags}))
    key = digest(
        [
            "managed-routes-v1" if route_only else "managed-v3",
            policy,
            host.profile,
            VERSION,
            str(core),
            sha256.lower(),
            str(source),
            port,
            rpc_port,
            *(hashlib.sha256(b).hexdigest() for b in (trust, raw, config)),
        ]
    )
    return Plan(
        host,
        source,
        core,
        sha256,
        port,
        rpc_port,
        config,
        changes,
        len(peers) - omitted,
        policy,
        len(udp) - omitted,
        omitted,
        key,
        route_only,
    )
