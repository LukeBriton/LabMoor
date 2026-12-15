"""Validate the entire wire record before storing any observation."""

import re
from typing import Any

from ._probe import SMI_ERRORS, UUID, VERSION
from .private import Record, require


def check(ok: object) -> None:
    require(ok, "INVALID_OBSERVATION", 5)


def matches(value: Any, pattern: str) -> bool:
    return isinstance(value, str) and len(value) <= 96 and re.fullmatch(pattern, value) is not None


def validate_tools(data: Record, details: bool, missing: list[str]) -> None:
    operations = ["devices"]
    if data["gpus"]:
        operations.append("capability")
    if details:
        operations.append("compiler")
    tools = data["tools"]
    check(isinstance(tools, list) and len(tools) == len(operations))
    for op, report in zip(operations, tools, strict=True):
        check(
            isinstance(report, dict)
            and set(report) == {"operation", "available", "exit", "duration_ms", "category", "nvml"}
        )
        check(
            report["operation"] == op
            and type(report["duration_ms"]) is int
            and 0 <= report["duration_ms"] <= 12000
        )
        rc, cat, lib = report["exit"], report["category"], report["nvml"]
        check(rc is None or (type(rc) is int and -127 <= rc <= 255))
        available: bool | None = True
        if rc is None:
            check(
                cat in ("TIMEOUT", "OUTPUT_LIMIT", "NOT_FOUND", "NOT_EXECUTABLE", "UNKNOWN_FAILURE")
            )
            if cat in ("NOT_FOUND", "NOT_EXECUTABLE"):
                available = False
            elif cat == "UNKNOWN_FAILURE":
                available = None
        elif rc == 0:
            check(cat in ("OK", "INVALID_OUTPUT") or (op == "devices" and cat == "SMI_NO_DEVICES"))
        elif op == "compiler":
            check(cat == "UNKNOWN_FAILURE")
        elif rc == 18:
            check(cat in ("NVIDIA_DRIVER_LIBRARY_MISMATCH", "UNKNOWN_FAILURE"))
        else:
            check(cat == SMI_ERRORS.get(rc, "UNKNOWN_FAILURE"))
        check(report["available"] is available)
        check(lib is None or (cat == "NVIDIA_DRIVER_LIBRARY_MISMATCH" and matches(lib, VERSION)))
        if cat not in ("OK", "SMI_NO_DEVICES"):
            missing.append(f"{op}:{cat}")
        if op == "devices":
            cards = data["gpus"]
            check((cat == "OK") == bool(cards) and (cat == "SMI_NO_DEVICES") == (cards == []))
            if not cards:
                check(data["driver_cuda"] is None)
        elif op == "capability":
            check((cat == "OK") == (data["driver_cuda"] is not None))
        else:
            check((cat == "OK") == (data["nvcc"] is not None) == (data["nvcc_release"] is not None))


def validate(data: Record, scope: Record) -> list[str]:
    expected = {"version", "os", "arch", "environments"}
    missing = []
    if scope["system"]:
        expected.update(("cpu", "memory_mib"))
    if scope["gpu"]:
        expected.update(("gpus", "driver_cuda", "toolkit", "tools"))
        if scope.get("gpu_details"):
            expected.update(("kernel_driver", "nvcc", "nvcc_release"))
    check(
        set(data) == expected
        and type(data["version"]) is int
        and data["version"] == (2 if scope["gpu"] else 1)
    )
    check(data["os"] == "Linux" and matches(data["arch"], r"[a-zA-Z0-9_]{1,32}"))

    def number(key: str, v: Any, limit: int) -> None:
        if v is None:
            missing.append(key + ":unavailable")
        else:
            check(type(v) is int and 0 <= v <= limit)

    def version(key: str, v: Any) -> None:
        if v is None:
            missing.append(key + ":no_metadata")
        else:
            check(matches(v, r"[0-9]{1,5}(?:\.[0-9]{1,6}){0,4}(?:\+cu\d{2,4})?"))

    if scope["system"]:
        number("cpu", data["cpu"], 1048576)
        number("memory_mib", data["memory_mib"], 2**40)
    if scope["gpu"]:
        details = scope.get("gpu_details", False)
        validate_tools(data, details, missing)
        for key in (
            "driver_cuda",
            "toolkit",
            *(("kernel_driver", "nvcc", "nvcc_release") if details else ()),
        ):
            check(data[key] is None or matches(data[key], VERSION))
            version(key, data[key])
        cards = data["gpus"]
        if cards is None:
            missing.append("gpus:query_unavailable")
        else:
            check(isinstance(cards, list) and 0 <= len(cards) <= 32)
            seen = set()
            for i, card in enumerate(cards):
                check(
                    isinstance(card, dict)
                    and set(card)
                    == {"uuid", "model", "total_mib", "free_mib", "utilization", "driver"}
                )
                check(matches(card["uuid"], UUID) and card["uuid"].lower() not in seen)
                seen.add(card["uuid"].lower())
                check(card["driver"] is None or matches(card["driver"], VERSION))
                check(matches(card["model"], r"[A-Za-z0-9][A-Za-z0-9 ._()+-]{0,79}"))
                version(f"gpu{i}.driver", card["driver"])
                for field in ("total_mib", "free_mib", "utilization"):
                    number(f"gpu{i}.{field}", card[field], 100 if field == "utilization" else 2**32)
                if card["total_mib"] is not None and card["free_mib"] is not None:
                    check(card["free_mib"] <= card["total_mib"])
    envs = data["environments"]
    check(isinstance(envs, list) and len(envs) == scope["env_count"])
    for i, env in enumerate(envs):
        check(
            isinstance(env, dict)
            and set(env) == {"kind", "python", "torch", "torch_cuda", "cuda_runtime"}
        )
        check(env["kind"] in (None, "conda", "venv"))
        if env["kind"] is None:
            missing.append(f"env{i}:unavailable")
        for key in ("python", "torch", "torch_cuda", "cuda_runtime"):
            version(f"env{i}.{key}", env[key])
    return missing
