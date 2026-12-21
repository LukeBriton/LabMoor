"""Independent Linux admission checks using device-level observations only."""

from __future__ import annotations

import os
import re
from pathlib import Path

from .. import _probe
from ..private import Problem, Record, digest, require
from . import physical, protocol


def command(*args: str) -> str:
    import time

    try:
        status, raw, err, overflow = _probe.capture(
            ("/usr/bin/nvidia-smi", *args, "--format=csv,noheader,nounits"), time.monotonic() + 5
        )
        require(status == 0 and not err and not overflow, "DRIVER_UNAVAILABLE", 4)
        return raw.decode("ascii")
    except (OSError, UnicodeError, TimeoutError) as exc:
        raise Problem("DRIVER_UNAVAILABLE", 4) from exc


def occupancy() -> list[Record]:
    """Check partition mode and report VRAM usage without enumerating CUDA clients."""
    raw = command("--query-gpu=uuid,mig.mode.current,memory.used")
    cards: dict[str, Record] = {}
    for line in raw.splitlines():
        parts = [s.strip() for s in line.split(",")]
        require(len(parts) == 3, "INVALID_GPU_OBSERVATION", 5)
        key, mode, used = parts
        key = key.lower()
        require(
            protocol.GPU.fullmatch(key)
            and key not in cards
            and len(cards) < 32
            and re.fullmatch(r"\d{1,8}", used),
            "INVALID_GPU_OBSERVATION",
            5,
        )
        cards[key] = dict(
            uuid=key,
            physical=mode in ("[N/A]", "N/A", "Disabled", "[Not Supported]"),
            used_mib=int(used),
        )
    require(cards, "UNKNOWN_GPU", 5)
    return [cards[k] for k in sorted(cards)]


def device(gpu: Record, cards: list[Record], usage: list[Record]) -> Record:
    protocol.device(gpu)
    uuids = {row["uuid"].lower() for row in cards}
    require(
        len(cards) == len(uuids) == len(usage) and uuids == {row["uuid"] for row in usage},
        "GPU_IDENTITY_CONFLICT",
        3,
    )
    key = gpu["uuid"]
    require(key in uuids, "GPU_NOT_FOUND", 3)
    item = next(row for row in cards if row["uuid"].lower() == key)
    sample = next(row for row in usage if row["uuid"] == key)
    require(
        item["driver"] == gpu["driver"]
        and item["total_mib"] == gpu["total_mib"]
        and sample["physical"] is True,
        "GPU_CHANGED",
        3,
    )
    # Used and free memory are separate samples. Neither predicts compute activity.
    require(
        type(sample["used_mib"]) is int and 0 <= sample["used_mib"] <= gpu["total_mib"],
        "INVALID_GPU_OBSERVATION",
        5,
    )
    require(
        type(item["free_mib"]) is int
        and gpu["min_free_mib"] <= item["free_mib"] <= gpu["total_mib"],
        "VRAM_LOW",
        3,
    )
    require(
        type(item["utilization"]) is int
        and 0 <= item["utilization"] <= protocol.utilization_limit(shared="shared" in gpu),
        "GPU_BUSY",
        3,
    )
    return dict(
        uuid=key,
        driver=item["driver"],
        total_mib=item["total_mib"],
        free_mib=item["free_mib"],
        used_mib=sample["used_mib"],
        utilization=item["utilization"],
    )


def capacity(spec: Record, gpu: Record | list[Record] | None) -> Record:
    if hasattr(os, "sched_getaffinity"):
        try:
            cores = len(os.sched_getaffinity(0))
        except OSError:
            cores = os.cpu_count() or 0
    else:
        cores = os.cpu_count() or 0
    data = _probe.metadata("/proc", "meminfo")
    memory = re.search(r"(?m)^MemAvailable:\s+(\d+) kB", data) or re.search(
        r"(?m)^MemFree:\s+(\d+) kB", data
    )
    require(cores >= spec["cpu"], "CPU_LOW", 3)
    require(memory and int(memory[1]) // 1024 >= spec["memory_mib"], "MEMORY_LOW", 3)
    assert memory
    actual = None
    if gpu is not None:
        report, raw = _probe.tool("devices")
        require(report["category"] == "OK", "DRIVER_UNAVAILABLE", 4)
        try:
            cards = _probe.devices(raw)
        except ValueError as exc:
            raise Problem("INVALID_GPU_OBSERVATION", 5) from exc
        samples = occupancy()
        actual = protocol.devices([device(card, cards, samples) for card in protocol.cards(gpu)])
    return dict(cpu=cores, memory_mib=int(memory[1]) // 1024, gpu=actual)


def verify_environment(env: Record | None) -> Record | None:
    if env is None:
        return None
    aliases = {link["source"]: link["target"] for link in env["aliases"]}
    require(len(aliases) == len(env["aliases"]), "INVALID_ENVIRONMENT", 3)
    observed = physical.environment(env["prefix"], aliases, env["cooperative"], env["python"])
    require(observed["fingerprint"] == env["fingerprint"], "ENVIRONMENT_CHANGED", 3)
    evidence = observed["evidence"]
    return dict(evidence)


def resource(ref: Record, root: str) -> None:
    require(ref["path"].startswith(root + "/"), "RESOURCE_OUTSIDE_ROOT", 3)
    with physical.directory(ref["path"]) as (fd, desc):
        require(
            ref["identity"] == digest(desc) and os.access(".", os.R_OK | os.X_OK, dir_fd=fd),
            "RESOURCE_CHANGED",
            3,
        )


def check(target: Record, contract: Record) -> tuple[Record, Record | None]:
    protocol.contract(contract)
    require(contract.get("runner") == protocol.VERSION, "RUNNER_CHANGED", 3)
    require(
        contract["node"] == target["node"] and contract["deployment"] == digest(target),
        "DEPLOYMENT_CHANGED",
        3,
    )
    env = verify_environment(contract["env"])
    for ref in contract["references"]:
        resource(ref, target["root"])
    spec = contract["inputs"]
    if hasattr(os, "statvfs"):
        fs = os.statvfs(Path.cwd())
        require(
            fs.f_bavail * fs.f_frsize
            >= 1024**3 + 2 * spec["log_bytes"] + spec["artifact_bytes"] + spec["manifest"]["bytes"],
            "STORAGE_LOW",
            3,
        )
    observed = capacity(spec, contract["gpu"])
    observed.update(
        environment=contract["env"]["fingerprint"] if env else None,
        references=[ref["identity"] for ref in contract["references"]],
    )
    return observed, env
