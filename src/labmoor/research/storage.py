"""Bounded root visibility for a scope-matched survey. Never disclose physical identifiers."""

from __future__ import annotations

from ..execution import codec
from ..private import Problem, Record, require
from . import bindings, physical

_ERRORS = ("ENOENT", "ENOTDIR", "EACCES", "EPERM", "ELOOP", "ACL_UNKNOWN", "MOUNT_UNKNOWN")


def issue(value: object) -> str:
    """Remote tools can supply syntactically valid but private error strings."""
    return (
        str(value)
        if value
        in _ERRORS
        + (
            "ACL_REVIEW_REQUIRED",
            "ALIAS_CHANGED",
            "ALIAS_UNBOUND",
            "AMBIGUOUS_PYTHON",
            "FILE_CHANGED",
            "INVALID_FILE",
            "INVALID_INTERPRETER",
            "INVALID_PATH",
            "LINK_LIMIT",
            "METADATA_LIMIT",
            "NO_EXEC",
            "NOT_DIRECTORY",
            "NOT_EXECUTABLE",
            "PATH_CHANGED",
            "PYTHON_ABI_MISMATCH",
            "SHARED_WRITABLE",
            "UNSAFE_FILE",
            "UNTRUSTED_OWNER",
        )
        else "UNAVAILABLE"
    )


def summary(target: Record, report: Record) -> Record:
    try:
        row = report["storage"]
        if row["ok"] is False:
            error = row["error"]
            return dict(error=error if error in _ERRORS else "STORAGE_UNAVAILABLE")
        require(row["ok"] is True, "INVALID_OBSERVATION")
        uid = report["node"]["uid"]
        codec.integer(uid, 1, 2**32 - 2)
        data = row["result"]
        bindings.storage(target, target["root"], data)
        chain = data["path"]["chain"]
        root = chain[-1]
        mount = root["mount"]
        group = bool(root["identity"][4] & 0o020)
        other = bool(root["identity"][4] & 0o002)
        require(
            not data["path"]["aliases"] and data["owner"] is (root["identity"][2] == uid),
            "INVALID_OBSERVATION",
        )
        return dict(
            error=None,
            filesystem=mount["fs"] if mount["fs"] in physical.LOCAL else None,
            free_bytes=data["free_bytes"],
            owner=data["owner"],
            writable=data["writable"],
            readonly=mount["readonly"],
            noexec=mount["noexec"],
            group_write=group,
            other_write=other,
            sticky=root["sticky"],
            shared_ancestors=sum(item["writable"] for item in chain[:-1]),
            unrestricted=sum(
                bool(item["identity"][4] & 0o002) and not item["sticky"] for item in chain
            ),
            acl_levels=sum(any(item["acl"].values()) for item in chain),
            other_owners=sum(item["identity"][2] not in (0, uid) for item in chain),
        )
    except (Problem, TypeError, AttributeError, ValueError, KeyError, IndexError):
        return dict(error="INVALID_OBSERVATION")
