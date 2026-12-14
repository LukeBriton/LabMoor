"""Validate the entire wire record before storing any observation."""

import re
from typing import Any

from .private import Record, require


def check(ok: object) -> None:
    require(ok, "INVALID_OBSERVATION", 5)


def matches(value: Any, pattern: str) -> bool:
    return isinstance(value, str) and len(value) <= 96 and re.fullmatch(pattern, value) is not None


def validate(data: Record, scope: Record) -> list[str]:
    expected = {"version", "os", "arch", "environments"}
    missing = []
    if scope["system"]:
        expected.update(("cpu", "memory_mib"))
    if scope["gpu"]:
        expected.update(("gpus", "driver_cuda", "toolkit"))
    check(set(data) == expected and type(data["version"]) is int and data["version"] == 1)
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
        for key in ("driver_cuda", "toolkit"):
            version(key, data[key])
        cards = data["gpus"]
        if cards is None:
            missing.append("gpus:query_unavailable")
        else:
            check(isinstance(cards, list) and 1 <= len(cards) <= 32)
            seen = set()
            for i, card in enumerate(cards):
                check(
                    isinstance(card, dict)
                    and set(card)
                    == {"uuid", "model", "total_mib", "free_mib", "utilization", "driver"}
                )
                check(matches(card["uuid"], r"GPU-[0-9a-fA-F-]{8,48}") and card["uuid"] not in seen)
                seen.add(card["uuid"])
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
