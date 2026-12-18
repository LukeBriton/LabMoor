"""Controller-side evidence checks. No transport or remote execution."""

import hashlib
import json
import re

from labmoor import observations, state
from labmoor.private import decode, digest, encode, require

MIB = 1024**2


def line(raw):
    require(raw.isascii() and raw.endswith(b"\n") and raw.count(b"\n") == 1)
    return decode(raw)


def initial(raw, scope, arch):
    require(len(raw) <= 65536 and set(scope) == {"system", "gpu", "envs"})
    require(len(scope["envs"]) == 1 and scope["system"] is False and scope["gpu"] is False)
    value = line(raw)
    observations.validate(value, state.scope_info(scope))
    require(json.dumps(value, allow_nan=False).encode("ascii") + b"\n" == raw)
    require(value["arch"] == arch and value["environments"][0]["kind"] == "conda")
    return value


def limited(value, maximum):
    require(type(value) is int and 0 <= value <= maximum)


def hashed(value):
    require(isinstance(value, str) and re.fullmatch(r"[0-9a-f]{64}", value))


def fingerprint(raw, packet, first, utc):
    require(len(raw) <= 8192)
    reply = line(raw)
    require(raw == encode(reply) + b"\n")
    require(set(reply) == {"facts", "request", "observed", "cpu_us", "peak_kib", "fingerprint"})
    require(reply["request"] == hashlib.sha256(packet).hexdigest())
    require(type(reply["observed"]) is int and abs(utc - reply["observed"]) <= 60)
    limited(reply["cpu_us"], 10_000_000)
    limited(reply["peak_kib"], 256 * 1024)
    f = reply["facts"]
    require(
        set(f)
        == set(
            "system prefix executable modules libpython hardlinked_files metadata_bytes "
            "content_bytes files_digest records_digest counts selected duplicates conflicts".split()
        )
    )
    require(f["system"] == decode(packet)["system"])
    require(reply["fingerprint"] == digest(["p04-field-v1", f]))
    for k in ("system", "prefix", "files_digest", "records_digest"):
        hashed(f[k])
    require(set(f["modules"]) <= {"torch", "numpy", "packaging"})
    for h in f["modules"].values():
        hashed(h)
    exe = f["executable"]
    require(set(exe) == {"sha256", "hops", "hardlinked"} and type(exe["hardlinked"]) is bool)
    hashed(exe["sha256"])
    limited(exe["hops"], 2)
    require(f["libpython"] in ("regular", "link-not-followed", "absent"))
    limited(f["metadata_bytes"], 16 * MIB)
    limited(f["content_bytes"], (128 + 16 + 12) * MIB)
    require(0 < f["metadata_bytes"] <= f["content_bytes"])
    limited(f["hardlinked_files"], 4100)
    limited(f["duplicates"], 4096)
    limited(f["conflicts"], 2048)
    require(set(f["counts"]) == set(f["selected"]) == {"conda", "dist"})
    for source, group in f["selected"].items():
        limited(f["counts"][source], 2048)
        require(len(group) <= f["counts"][source])
        require(
            set(group)
            <= set(
                "python pytorch torch torchvision pytorch_cuda numpy "
                "scipy transformers packaging pip".split()
            )
        )
        for version in group.values():
            require(version is None or re.fullmatch(r"[A-Za-z0-9_.+!-]{1,128}", version))
    python = f["selected"]["conda"]["python"]
    require(re.fullmatch(r"3\.[0-9]{1,2}\.[0-9]{1,3}", python))
    prior = first["environments"][0]
    if prior["python"] is not None:
        require(prior["python"] == python.rsplit(".", 1)[0], "PYTHON_DRIFT")
    if prior["torch"] is not None:
        require(f["selected"]["dist"].get("torch") == prior["torch"], "TORCH_DRIFT")
    require(not f["duplicates"] and not f["conflicts"], "METADATA_CONFLICT")
    return reply
