"""Small controller surface for one selected output and one bounded binary range."""

from pathlib import Path

from ..execution import codec
from ..private import Problem, Record, decode, digest, encode, require
from ..snapshot import policy
from . import object_reader as reader
from . import physical, survey
from . import protocol as wire


def command() -> str:
    sources = [
        Path(path).read_text(encoding="utf-8") for path in (physical.__file__, reader.__file__)
    ]
    return survey.fixed("\n".join(sources) + "\nobject_main()\n")


def request(
    install: Record, entry: Record, item: Record, offset: int, source: str | None
) -> Record:
    result = dict(
        version=reader.VERSION,
        nonce=codec.identifier(),
        target=install["target"],
        proof=digest(install["proof"]),
        ref=wire.reference(entry["submission"]),
        events=digest(entry["status"]["events"]),
        object=item,
        offset=offset,
        length=min(reader.RANGE, item["bytes"] - offset),
        source=source,
    )
    try:
        reader.validate(result)
    except (physical.Refused, TypeError, ValueError, KeyError) as exc:
        raise Problem("OBJECT_REQUEST_INVALID", 3) from exc
    return result


def response(req: Record, raw: bytes) -> tuple[Record, bytes]:
    end = raw.find(b"\n", 0, reader.HEADER)
    require(0 < end < reader.HEADER, "OBJECT_FRAME", 5)
    meta = decode(raw[:end], "OBJECT_FRAME")
    require(encode(meta) == raw[:end], "OBJECT_FRAME", 5)
    if set(meta) == {"refused"} and end + 1 == len(raw):
        code = meta["refused"]
        if isinstance(code, str) and code in {
            "REQUEST_INVALID",
            "TARGET_INVALID",
            "OBJECT_INVALID",
            "RANGE_INVALID",
            "PATH_CHANGED",
            "OUTPUT_UNSAFE",
            "SOURCE_CHANGED",
            "METADATA_INVALID",
            "RUNNER_CHANGED",
            "DEPLOYMENT_CHANGED",
            "RECEIPT_INVALID",
            "RECEIPT_CHANGED",
            "OUTPUT_UNKNOWN",
            "SHORT_READ",
            "NODE_CHANGED",
            "STORAGE_CHANGED",
            "ACCOUNT_MISMATCH",
        }:
            raise Problem("OBJECT_" + code, 5)
        raise Problem("OBJECT_UNAVAILABLE", 5)
    codec.fields(meta, "version request source sha256")
    codec.sha(meta["source"])
    codec.sha(meta["sha256"])
    require(meta["version"] == reader.VERSION and meta["request"] == digest(req), "OBJECT_FRAME", 5)
    require(req["source"] in (None, meta["source"]), "OBJECT_SOURCE_CHANGED", 5)
    require(len(raw) == end + 1 + req["length"], "OBJECT_LENGTH", 5)
    body = raw[end + 1 :]
    require(policy.hash_bytes(body) == meta["sha256"], "OBJECT_CHECKSUM", 5)
    return meta, body
