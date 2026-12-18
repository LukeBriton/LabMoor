"""Validate a bounded path diagnosis before allowing the original P01 request."""

import hashlib
import re

from labmoor.private import decode, encode, require

STOPS = {
    "HOME_MISMATCH",
    "MISSING_ANCESTOR",
    "MISSING_HOME",
    "MISSING_PREFIX",
    "MISSING_METADATA",
    "MISSING_HISTORY",
    "SYMLINK",
    "NOT_DIRECTORY",
    "HISTORY_NOT_REGULAR",
    "LOOKUP_DENIED",
    "PATH_DENIED",
    "SEARCH_DENIED",
    "READ_DENIED",
    "UNSUPPORTED_OWNER_OR_MODE",
    "MOUNT_UNKNOWN",
    "MOUNT_BOUNDARY",
    "MOUNT_CHANGED",
    "IDENTITY_CHANGED",
    "RECHECK_FAILED",
    "OS_ERROR",
}


def stage(index):
    if index < 0:
        return "ancestor"
    if index == 0:
        return "home"
    if index <= 3:
        return "prefix"
    return "metadata" if index == 4 else "history"


def validate(raw, packet, home_depth, utc):
    require(len(raw) <= 4096 and 1 <= home_depth <= 12)
    row = decode(raw)
    require(encode(row) + b"\n" == raw)
    require(
        set(row)
        == set("stage index reason error checks prefix request observed cpu_us peak_kib".split())
    )
    require(row["request"] == hashlib.sha256(packet).hexdigest())
    for key in ("observed", "error", "index", "cpu_us", "peak_kib"):
        require(type(row[key]) is int)
    require(abs(utc - row["observed"]) <= 60 and 0 <= row["error"] <= 4095)
    require(0 <= row["cpu_us"] <= 10_000_000 and 0 <= row["peak_kib"] <= 256 * 1024)
    checks = row["checks"]
    require(isinstance(checks, list) and len(checks) <= home_depth + 5)
    for i, check in enumerate(checks, start=1 - home_depth):
        require(set(check) == {"index", "stage", "path", "read", "search"})
        require(type(check["index"]) is int and check["index"] == i and check["stage"] == stage(i))
        for key in ("path", "read", "search"):
            require(check[key] is None or type(check[key]) is bool)
        if i == 5:
            require(check["read"] is None and check["search"] is None)
    require(row["stage"] == stage(row["index"]))
    if row["reason"] == "NORMAL":
        require(row["index"] == 5 and len(checks) == home_depth + 5 and row["error"] == 0)
        require(all(c["path"] is True for c in checks))
        require(all(c["read"] is True and c["search"] is True for c in checks[:-1]))
        require(isinstance(row["prefix"], str) and re.fullmatch("[a-f0-9]{64}", row["prefix"]))
    else:
        require(row["reason"] in STOPS and row["prefix"] is None)
        if checks:
            require(row["index"] in [c["index"] for c in checks])
        else:
            require(row["index"] == 0 and row["reason"] in {"HOME_MISMATCH", "OS_ERROR"})
    return row
