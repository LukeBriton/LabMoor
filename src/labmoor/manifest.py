"""Validate the deliberately small, provisional local manifest (no execution)."""

import re
import tomllib
from pathlib import Path
from typing import Any


class ManifestError(ValueError):
    """Invalid local manifest."""


def _exact_keys(data: dict[str, Any], expected: set[str], section: str) -> None:
    if set(data) != expected:
        raise ManifestError(f"{section}: expected keys {', '.join(sorted(expected))}")


def load_manifest(path: Path) -> dict[str, Any]:
    """Read only; never launch, contact a host, or create files."""
    try:
        with path.open("rb") as handle:
            data = tomllib.load(handle)
    except (OSError, UnicodeError, tomllib.TOMLDecodeError) as exc:
        # Do not echo arbitrary manifest text or absolute private paths.
        raise ManifestError("cannot read or parse manifest") from exc

    _exact_keys(data, {"schema_version", "project", "name", "command", "resources"}, "manifest")
    if type(data["schema_version"]) is not int or data["schema_version"] != 1:
        raise ManifestError("unsupported schema_version (expected integer 1)")
    for field in ("project", "name"):
        value = data[field]
        if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}", value):
            raise ManifestError(f"{field}: expected a simple identifier (1–64 characters)")
    command = data["command"]
    if (
        not isinstance(command, list)
        or not command
        or not all(isinstance(arg, str) and "\x00" not in arg for arg in command)
        or not command[0].strip()
    ):
        raise ManifestError("command: expected nonempty argv array")
    resources = data["resources"]
    if not isinstance(resources, dict):
        raise ManifestError("resources: expected table")
    _exact_keys(resources, {"gpu_count", "min_free_vram_mib"}, "resources")
    for field in ("gpu_count", "min_free_vram_mib"):
        value = resources[field]
        if type(value) is not int or value < 0:
            raise ManifestError(f"resources.{field}: expected nonnegative integer")
    if resources["gpu_count"] == 0 and resources["min_free_vram_mib"] != 0:
        raise ManifestError("CPU-only manifest must request zero VRAM")
    return data
