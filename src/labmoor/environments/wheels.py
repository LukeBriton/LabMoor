"""A narrow, offline wheel profile. Never invoke an installer or extract a ZIP tree."""

import base64
import csv
import hashlib
import io
import stat
import zipfile
import zlib
from email.parser import BytesParser
from pathlib import Path

from ..private import Problem, Record, require
from ..snapshot.policy import stable
from .spec import MAX_TOTAL, MAX_WHEEL

Files = dict[str, bytes]


def parse(raw: bytes, lock: Record) -> Files:
    """Only a single pure top-level module and its three metadata files."""
    name, version = lock["name"], lock["version"]
    info = f"{name}-{version}.dist-info/"
    expected = {name + ".py", info + "METADATA", info + "WHEEL", info + "RECORD"}
    try:
        with zipfile.ZipFile(io.BytesIO(raw)) as z:
            rows = z.infolist()
            require(len(rows) == 4 and set(z.namelist()) == expected, "WHEEL_LAYOUT")
            for row in rows:
                require(
                    row.orig_filename == row.filename
                    and not row.flag_bits & 1
                    and row.compress_type in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED)
                    and stat.S_IFMT(row.external_attr >> 16) in (0, stat.S_IFREG),
                    "WHEEL_LAYOUT",
                )
            require(sum(r.file_size for r in rows) <= MAX_WHEEL, "ARTIFACT_LIMIT")
            files = {entry: z.read(entry) for entry in expected}
        record = info + "RECORD"
        expected_rows = {
            k: (
                "sha256="
                + base64.urlsafe_b64encode(hashlib.sha256(v).digest()).decode().rstrip("="),
                str(len(v)),
            )
            for k, v in files.items()
        }
        expected_rows[record] = ("", "")
        for key, value, length in csv.reader(
            io.StringIO(files[record].decode("utf8")), strict=True
        ):
            require(expected_rows.pop(key, None) == (value, length), "WHEEL_RECORD")
        require(not expected_rows, "WHEEL_RECORD")
        for suffix in ("METADATA", "WHEEL"):
            metadata = files[info + suffix]
            require(len(metadata) <= 65536 and b"\0" not in metadata, "WHEEL_METADATA")
            m = BytesParser().parsebytes(metadata, headersonly=True)
            require(not m.defects, "WHEEL_METADATA")
            if suffix == "WHEEL":
                require(
                    m.get_all("Wheel-Version") == ["1.0"]
                    and m.get_all("Root-Is-Purelib") == ["true"]
                    and m.get_all("Tag") == ["py3-none-any"],
                    "INCOMPATIBLE_WHEEL",
                )
            else:
                require(
                    m.get_all("Name") == [name]
                    and m.get_all("Version") == [version]
                    and len(m.get_all("Metadata-Version", [])) == 1,
                    "WHEEL_METADATA",
                )
                require(
                    all(
                        k not in m
                        for k in (
                            "Requires",
                            "Requires-Dist",
                            "Requires-Python",
                            "Requires-External",
                            "Provides-Extra",
                            "Dynamic",
                        )
                    ),
                    "UNSUPPORTED_DEPENDENCIES",
                )
        return files
    except (
        ValueError,
        EOFError,
        RuntimeError,
        zipfile.BadZipFile,
        zlib.error,
        csv.Error,
        OSError,
        NotImplementedError,
        OverflowError,
    ) as exc:
        raise Problem("INVALID_WHEEL") from exc


def approved(root: Path, w: Record) -> Files:
    require(w["file"] == f"{w['name']}-{w['version']}-py3-none-any.whl", "INCOMPATIBLE_WHEEL")
    raw = stable(root / w["file"], MAX_WHEEL)
    require(len(raw) == w["bytes"], "ARTIFACT_SIZE")
    require(hashlib.sha256(raw).hexdigest() == w["sha256"], "ARTIFACT_HASH")
    return parse(raw, w)


def resolve(d: Record) -> tuple[Files, list[Record]]:
    locks = {w["name"]: w for w in d["wheels"]}
    files: Files = {}
    issues: list[Record] = []
    for name in sorted(d["packages"]):
        try:
            require(name in locks, "MISSING_LOCK")
            parts = approved(Path(d["environment"]["wheelhouse"]), locks[name])
            require(
                sum(map(len, files.values())) + sum(map(len, parts.values())) <= MAX_TOTAL,
                "ARTIFACT_LIMIT",
            )
            files.update(parts)
        except (OSError, Problem) as exc:
            code = (
                exc.code
                if isinstance(exc, Problem)
                else (
                    "MISSING_WHEEL" if isinstance(exc, FileNotFoundError) else "CACHE_INACCESSIBLE"
                )
            )
            issues.append(dict(code=code, package=name))
    return files, issues
