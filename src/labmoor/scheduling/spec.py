"""Bounded queue declarations and observation adapters. Never refresh a host."""

from __future__ import annotations

import ipaddress
import os
import re
import tomllib
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from .. import state
from .._probe import UUID
from ..execution import bundle, controller
from ..inventory import Host, inventory, local_path
from ..private import Problem, Record, decode, digest, local_file, require
from ..snapshot import policy, source

SHA = r"[a-f0-9]{64}"
ID = r"[A-Za-z0-9][A-Za-z0-9_-]{0,47}"
LABEL = r"[A-Za-z0-9][A-Za-z0-9_.+-]{0,63}"


def valid(ok: object) -> None:
    require(ok, "INVALID_QUEUE_INPUT")


def match(value: Any, pattern: str) -> None:
    valid(isinstance(value, str) and re.fullmatch(pattern, value))


def number(n: Any, low: int, high: int) -> None:
    valid(type(n) is int and low <= n <= high)


def strings(value: Any, pattern: str) -> list[str]:
    valid(type(value) is list and len(value) <= 32)
    for item in value:
        match(item, pattern)
    valid(len(value) == len(set(value)))
    return list(value)


def resources(rows: Any) -> None:
    valid(type(rows) is list and len(rows) <= 32)
    keys = set()
    for item in rows:
        valid(type(item) is dict and set(item) == {"kind", "id", "version", "sha256"})
        valid(item["kind"] in ("dataset", "model"))
        match(item["id"], LABEL)
        match(item["version"], LABEL)
        match(item["sha256"], SHA)
        key = item["kind"], item["id"]
        valid(key not in keys)
        keys.add(key)


def declaration(job: Record) -> None:
    for key, default in dict(
        gpu_uuids=[], preferred_hosts=[], max_age_seconds=60, environment=None, resources=[]
    ).items():
        job.setdefault(key, default)
    valid(
        set(job)
        == set(
            "project tracked untracked entry argv hosts cpu memory_mib gpu_count "
            "min_free_mib max_attempts gpu_uuids preferred_hosts max_age_seconds "
            "environment resources".split()
        )
    )
    valid(isinstance(job["project"], str) and 0 < len(job["project"]) <= 512)
    valid(type(job["entry"]) is str and job["entry"].endswith(".py"))
    valid(type(job["argv"]) is list and len(job["argv"]) <= 64)
    for arg in job["argv"]:
        valid(
            isinstance(arg, str)
            and len(arg) <= 512
            and arg.isprintable()
            and not re.search(r"(?i)(password|secret|token|api[_-]?key|private key|://|sk-)", arg)
        )
    valid(type(job["tracked"]) is list and type(job["untracked"]) is list)
    policy.names(job["tracked"] + job["untracked"])
    hosts = strings(job["hosts"], ID)
    valid(len(set(map(str.lower, hosts))) == len(hosts))
    valid(hosts and set(strings(job["preferred_hosts"], ID)) <= set(hosts))
    job["hosts"] = sorted(hosts)
    number(job["cpu"], 1, 2**20)
    number(job["memory_mib"], 1, 2**40)
    number(job["gpu_count"], 0, 32)
    number(job["min_free_mib"], 0, 2**32)
    number(job["max_age_seconds"], 1, state.TTL)
    number(job["max_attempts"], 1, 16)
    devices = sorted(x.lower() for x in strings(job["gpu_uuids"], UUID))
    valid(len(devices) == len(set(devices)) and len(devices) in (0, job["gpu_count"]))
    valid(job["gpu_count"] or not job["min_free_mib"])
    job["gpu_uuids"] = devices
    if job["environment"] is not None:
        match(job["environment"], SHA)
    resources(job["resources"])


def inputs(home: Path, path: Path, fixture: Path | None) -> tuple[Record, bytes]:
    path = local_file(path).absolute()
    protected = [path]
    if fixture is not None:
        protected.append(local_file(fixture).absolute())
    for host in inventory(home):
        for location in (host.identity_file, host.known_hosts):
            ref = local_path(location)
            if ref.exists():
                require(not any(x.samefile(ref) for x in protected), "PROTECTED_FILE", 3)
                protected.append(ref)
    try:
        job = tomllib.loads(policy.stable(path, 16384).decode("utf-8-sig"))
        declaration(job)
        root = local_file(Path(job.pop("project")))
        root = (path.parent / root).absolute()
        valid(".." not in root.parts)
        store = local_file(home).absolute()
        policy.tree(store)
        policy.tree(root)
        require(
            not root.resolve().is_relative_to(store.resolve())
            and not store.resolve().is_relative_to(root.resolve()),
            "INVALID_ROOT",
        )
        info, raw = source.select(
            root, job.pop("tracked"), job.pop("untracked"), protected=tuple(protected)
        )
        require(
            not info["provenance"]["deleted"] and not info["exclusions"]["ignored_or_unlisted"],
            "INCOMPLETE_SELECTION",
        )
        valid(job["entry"] in policy.unpack(info["manifest"], raw))
        return dict(job=job, source=info), raw
    except (ValueError, RecursionError, TypeError) as exc:
        raise Problem("INVALID_QUEUE_INPUT") from exc


def timestamp(value: str) -> datetime:
    valid(isinstance(value, str) and len(value) == 25)
    dt = datetime.fromisoformat(value)
    valid(dt.tzinfo == UTC and dt.isoformat() == value)
    return dt


def synthetic(path: Path) -> dict[str, Record]:
    raw = decode(policy.stable(local_file(path).absolute(), 262144), "INVALID_OBSERVATIONS")
    valid(set(raw) == {"version", "source", "nodes"} and raw["source"] == "synthetic")
    number(raw["version"], 1, 1)
    rows = raw["nodes"]
    valid(type(rows) is list and len(rows) <= 32)
    result: dict[str, Record] = {}
    for row in rows:
        valid(
            type(row) is dict
            and set(row)
            <= set(
                "host profile trusted authorized isolated "
                "reachable observed_at cpu memory_mib gpus environment resources".split()
            )
        )
        match(row.get("host"), ID)
        valid(row["host"].lower() not in {k.lower() for k in result})
        match(row.get("profile"), SHA)
        for name in ("trusted", "authorized", "isolated", "reachable"):
            valid(row.get(name) is None or type(row[name]) is bool)
        if row.get("observed_at") is not None:
            try:
                timestamp(row["observed_at"])
            except ValueError as exc:
                raise Problem("INVALID_OBSERVATIONS") from exc
        for name, maximum in (("cpu", 2**20), ("memory_mib", 2**40)):
            if row.get(name) is not None:
                number(row[name], 0, maximum)
        cards = row.get("gpus")
        if cards is not None:
            valid(type(cards) is list and len(cards) <= 32)
            seen = set()
            for card in cards:
                valid(type(card) is dict and set(card) == {"uuid", "free_mib"})
                match(card["uuid"], UUID)
                card["uuid"] = card["uuid"].lower()
                valid(card["uuid"] not in seen)
                seen.add(card["uuid"])
                if card["free_mib"] is not None:
                    number(card["free_mib"], 0, 2**32)
        env = row.get("environment")
        if env is not None:
            valid(
                type(env) is dict
                and set(env) == {"fingerprint", "verified"}
                and type(env["verified"]) is bool
            )
            match(env["fingerprint"], SHA)
        if row.get("resources") is not None:
            resources(row["resources"])
        result[row["host"]] = dict(row, binding=row["profile"], mode="synthetic")
    return result


def capacity_group(address: str) -> str:
    try:
        ip = ipaddress.ip_address(address)
        if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped:
            ip = ip.ipv4_mapped
        normalized = str(ip)
    except ValueError:
        normalized = address.lower()
    return digest(["address", normalized])


def cached(home: Path, h: Host, runner: str, *, gpu: bool = False) -> Record:
    row: Record = dict(
        host=h.id,
        capacity_group=capacity_group(h.address),
        profile=h.profile,
        mode=h.mode,
        isolated=any(
            os.path.lexists(x)
            for x in (
                state.record_path(home, h, "unverified"),
                home / "managed" / f"unverified-{h.id}.json",
            )
        ),
    )
    try:
        grant = state.permit(home, h)
        row.update(
            authorized=True,
            binding=digest([grant["binding"], controller.binding(home, h, runner)]),
            trusted=True,
        )
        if gpu and not grant["scope"]["gpu"]:
            row["gpu_authorized"] = False
        record = state.observe(home, h, False)
        if record["state"] == "identity_unverified":
            return dict(row, isolated=True)
        data = record["data"] or {}
        row.update(
            observed_at=record["observed_at"],
            reachable=False if record["failure"] else True if data else None,
            cpu=data.get("cpu"),
            memory_mib=data.get("memory_mib"),
            gpus=data.get("gpus"),
        )
    except (Problem, OSError) as exc:
        row["issue"] = exc.code if isinstance(exc, Problem) else "CACHE_UNAVAILABLE"
    return row


def observations(
    home: Path, hosts: list[str], fixture: Path | None, *, gpu: bool = False
) -> dict[str, Record]:
    if fixture is not None:
        for h in inventory(home):
            for name in (h.identity_file, h.known_hosts):
                ref = local_path(name)
                require(not ref.exists() or not fixture.samefile(ref), "PROTECTED_FILE", 3)
        return synthetic(fixture)
    runner = bundle.build(snapshot=True)["runner"]
    return {h.id: cached(home, h, runner, gpu=gpu) for h in inventory(home) if h.id in hosts}
