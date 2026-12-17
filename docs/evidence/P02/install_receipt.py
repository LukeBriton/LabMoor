"""Local Gate C receipt checks. No transport or filesystem access."""

import json
import stat
from typing import Any

DIGEST = "8380607b71680ca31bb9e78b7923054c2336dfec85f1ec49ad789fc0e7103bad"
STAGES = (
    "input",
    "identity",
    "gate_b",
    "absence",
    "mkdir",
    "open",
    "write",
    "sync",
    "readback",
    "recheck",
    "complete",
)
CREATED = ["root", "archive"]
SYNCED = ["archive", "root", "home"]


def require(ok: bool) -> None:
    if not ok:
        raise ValueError("Unconfirmed Gate C receipt")


def validate(raw: bytes, uid: int, device: int, prior: list[list[int]]) -> dict[str, Any]:
    """Compare one canonical report with the private Gate A and B identities."""
    require(2 <= len(raw) <= 8192 and raw.isascii() and raw.endswith(b"\n"))
    result = json.loads(raw)
    require(type(result) is dict)
    canonical = json.dumps(result, sort_keys=True, separators=(",", ":"), allow_nan=False)
    require(canonical.encode() + b"\n" == raw)
    required = {"ok", "stage", "created", "synced"}
    optional = {
        "input_bytes",
        "root",
        "archive",
        "written",
        "read_bytes",
        "sha256",
        "links",
        "gate_b_unchanged",
    }
    require(required <= result.keys() <= required | optional | {"error"})
    require(type(result["ok"]) is bool and result["stage"] in STAGES)
    stage = STAGES.index(result["stage"])
    created, synced = result["created"], result["synced"]
    require(created in ([], CREATED[:1], CREATED))
    require(synced in [SYNCED[:n] for n in range(4)])
    if stage > STAGES.index("input"):
        require(type(result.get("input_bytes")) is int and result["input_bytes"] == 34740)
    else:
        require("input_bytes" not in result)
    inodes = {entry[1] for entry in prior}
    for index, (name, mode, step) in enumerate(
        (("root", stat.S_IFDIR | 0o700, "mkdir"), ("archive", stat.S_IFREG | 0o600, "open"))
    ):
        if stage < STAGES.index(step):
            require(name not in created)
        if stage > STAGES.index(step):
            require(name in result)
        if name in result:
            record = result[name]
            require(len(created) > index and type(record) is list and len(record) == 4)
            require(all(type(value) is int for value in record))
            require(record[0] == device and record[1] > 0 and record[1] not in inodes)
            require(record[2:] == [uid, mode])
            inodes.add(record[1])
    if "written" in result:
        count = result["written"]
        require(stage >= STAGES.index("write") and type(count) is int and 0 <= count <= 34612)
    if stage < STAGES.index("sync"):
        require(not synced)
    else:
        require(result.get("written") == 34612)
    if stage > STAGES.index("sync"):
        require(synced == SYNCED)
    if stage < STAGES.index("recheck"):
        require(result.keys().isdisjoint({"read_bytes", "sha256", "links", "gate_b_unchanged"}))
    else:
        require(type(result.get("read_bytes")) is int and result["read_bytes"] == 34612)
        require(result.get("sha256") == DIGEST)
        if "gate_b_unchanged" in result:
            require(result["gate_b_unchanged"] is True)
        if "links" in result:
            require("gate_b_unchanged" in result)
            require(type(result["links"]) is int and result["links"] == 1)
    if result["ok"]:
        require(result.keys() == required | optional and result["stage"] == "complete")
    else:
        require(result["stage"] != "complete")
        error = result.get("error")
        require(
            type(error) is str and len(error) <= 48 and error.isalpha() and error.endswith("Error")
        )
    return result
