"""Strict controller checks for the physical observation. No P01 cache or SSH access."""

import json
import re

from physical_read import MIB, NAMES, digest, encode, parse, require


def hashed(value):
    require(isinstance(value, str) and re.fullmatch("[a-f0-9]{64}", value))


def bounded(n, lo, hi):
    require(type(n) is int and lo <= n <= hi)


def facts(row):
    require(
        isinstance(row, dict)
        and set(row)
        == set(
            "executable modules libpython hardlinked_files metadata_bytes content_bytes "
            "files_digest records_digest counts selected".split()
        )
    )
    hashed(row["files_digest"])
    hashed(row["records_digest"])
    exe = row["executable"]
    require(isinstance(exe, dict) and set(exe) == {"sha256", "hops", "hardlinked"})
    hashed(exe["sha256"])
    bounded(exe["hops"], 0, 2)
    require(type(exe["hardlinked"]) is bool)
    require(row["libpython"] in ("regular", "link-not-followed", "absent"))
    mods = row["modules"]
    require(isinstance(mods, dict) and set(mods) <= {"torch", "numpy", "packaging"})
    for h in mods.values():
        hashed(h)
    counts, selected = row["counts"], row["selected"]
    require(
        isinstance(counts, dict)
        and isinstance(selected, dict)
        and set(counts) == set(selected) == {"conda", "dist"}
    )
    for source, group in selected.items():
        require(isinstance(group, dict) and set(group) <= NAMES)
        bounded(counts[source], len(group), 2047 if source == "conda" else 2048)
        for version in group.values():
            require(isinstance(version, str) and re.fullmatch(r"[A-Za-z0-9_.+!-]{1,128}", version))
    a, b = selected["conda"], selected["dist"]
    require(re.fullmatch(r"3\.[0-9]{1,2}\.[0-9]{1,3}", a["python"]))
    require(all(a[k] == b[k] for k in a.keys() & b.keys()))
    n = sum(counts.values())
    bounded(row["hardlinked_files"], int(exe["hardlinked"]), n + len(mods) + int(exe["hardlinked"]))
    bounded(row["metadata_bytes"], n, min(16, 2 * n) * MIB)
    bounded(
        row["content_bytes"] - row["metadata_bytes"], 1 + len(mods), (128 + 4 * len(mods)) * MIB
    )


def validate(raw, packet, utc, first=None, prior=None):
    req = parse(packet)
    require(0 < len(raw) <= 8192 and raw.isascii() and raw.endswith(b"\n"))
    row = json.loads(raw)
    require(isinstance(row, dict) and encode(row) + b"\n" == raw)
    require(
        set(row) == set("request observed cpu_us peak_kib boundary chain facts fingerprint".split())
    )
    require(row["request"] == digest(req) and type(row["boundary"]) is bool)
    hashed(row["chain"])
    bounded(row["observed"], utc - 60, utc + 60)
    bounded(row["peak_kib"], 1, 256 * 1024)
    bounded(row["cpu_us"], 1, 10_000_000)
    step = req["step"]
    require((first is None) == (step == "chain") and (prior is None) == (step != "compare"))
    if first is None:
        require(row["facts"] is None and row["fingerprint"] is None)
    else:
        require(
            row["chain"] == first["chain"] == req["chain"] and row["boundary"] == first["boundary"]
        )
        require(first["request"] == digest(dict(req, step="chain", chain="0" * 64)))
        require(0 <= row["observed"] - first["observed"] < 300)
        facts(row["facts"])
        require(row["fingerprint"] == digest(["p04-static-v1", row["chain"], row["facts"]]))
    if prior is not None:
        require(prior["request"] == digest(dict(req, step="observe")))
        require(row["observed"] >= prior["observed"])
        require(all(row[k] == prior[k] for k in ("chain", "boundary", "facts", "fingerprint")))
    return row
