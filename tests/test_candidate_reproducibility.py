"""Check the source archive handed to the private candidate manifest."""

from __future__ import annotations

import gzip
import io
import runpy
import tarfile
from pathlib import Path, PurePosixPath

import pytest

BUILDER = runpy.run_path(str(Path(__file__).resolve().parents[1] / "tools" / "build-candidate.py"))
REPACK = BUILDER["reproducible_sdist"]
VERSION = "0.1.0.dev8"
ROOT = f"labmoor-{VERSION}"
STAMP = 1_798_349_569
LONG_NAME = "资料 & 测试/" + "source" * 15 + ".txt"


def backend(
    path: Path,
    entries: list[tuple[str, bytes | None]],
    clock: int,
    *,
    kind: bytes | None = None,
) -> None:
    """Simulate a backend carrying local metadata, including PAX overrides."""
    with (
        path.open("xb") as stream,
        gzip.GzipFile(filename=path.stem, fileobj=stream, mode="wb", mtime=clock) as compressed,
        tarfile.open(fileobj=compressed, mode="w", format=tarfile.PAX_FORMAT) as target,
    ):
        for name, data in entries:
            info = tarfile.TarInfo(name)
            info.type = kind or (tarfile.DIRTYPE if data is None else tarfile.REGTYPE)
            info.mode = 0o750 if data is None or name.endswith(".py") else 0o644
            info.size = len(data or b"")
            info.mtime = clock + 0.25
            info.uid, info.gid = clock % 1000, clock % 777
            info.uname = info.gname = f"local-builder-{clock}"
            info.pax_headers = {"atime": str(clock), "comment": "private-backend-label"}
            target.addfile(info, io.BytesIO(data) if data is not None else None)


def payload(source: Path) -> list[tuple[str, bytes | None]]:
    files = {name: name.encode() for name in BUILDER["REQUIRED_SDIST"]}
    files[LONG_NAME] = b"\x00\r\n\xff"
    directories = {ROOT}
    for name, data in files.items():
        path = source / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        directories.update(f"{ROOT}/{p}" for p in PurePosixPath(name).parents if p.parts)
    files.update({"PKG-INFO": b"metadata", "setup.cfg": b""})
    entries: list[tuple[str, bytes | None]] = [(name, None) for name in sorted(directories)]
    return entries + [(f"{ROOT}/{name}", data) for name, data in sorted(files.items())]


def test_sdist_matches_across_clocks_owners_paths_and_backend_order(tmp_path):
    source = tmp_path / "source"
    entries = payload(source)
    left = tmp_path / "目录 A"
    right = tmp_path / "B & C"
    left.mkdir()
    right.mkdir()
    first, second = left / "one.tar.gz", right / "two.tar.gz"
    backend(first, entries, STAMP + 1)
    backend(second, entries[::-1], STAMP + 65)
    assert first.read_bytes() != second.read_bytes()

    for raw in (first, second):
        path = raw.parent / "normalized.tar.gz"
        count = REPACK(source, raw, path, VERSION, STAMP)
        assert count == sum(data is not None for _, data in entries)
        with pytest.raises(FileExistsError):
            REPACK(source, raw, path, VERSION, STAMP)
    packed = (left / "normalized.tar.gz").read_bytes()
    assert packed == (right / "normalized.tar.gz").read_bytes()
    assert packed[3] == 0 and int.from_bytes(packed[4:8], "little") == STAMP
    unpacked = gzip.decompress(packed)
    assert b"private-backend-label" not in unpacked and b"local-builder-" not in unpacked
    with tarfile.open(fileobj=io.BytesIO(unpacked), mode="r:") as result:
        expected = dict(entries)
        assert result.getnames() == sorted(expected, key=lambda name: PurePosixPath(name).parts)
        for member in result:
            data = expected[member.name]
            assert member.mtime == STAMP and set(member.pax_headers) <= {"path"}
            assert member.uid == member.gid == 0 and member.uname == member.gname == ""
            if data is None:
                assert member.isdir() and member.mode == 0o750
            else:
                assert member.isfile() and result.extractfile(member).read() == data
                assert member.mode == (0o750 if member.name.endswith(".py") else 0o644)


@pytest.mark.parametrize(
    ("entries", "error"),
    [
        ([("other", None)], "sdist root"),
        ([(f"{ROOT}/../dir", None)], "member name"),
        ([(f"{ROOT}/.ssh/file", b"")], "member name"),
        ([(f"{ROOT}/auth.json", b"")], "member name"),
        ([(f"{ROOT}/C:\\dir", b"")], "member name"),
        ([(f"{ROOT}/PKG-INFO", b"#pair=" + b"1" * 64)], "private content"),
        ([(f"{ROOT}/PKG-INFO", b""), (f"{ROOT}/pkg-info", b"")], "sdist inventory"),
        ([(f"{ROOT}/docs", None), (f"{ROOT}/DOCS", None)], "sdist inventory"),
        ([(f"{ROOT}/README.md", b"changed")], "sdist parity"),
        ([(f"{ROOT}/PKG-INFO", b"")], "sdist incomplete"),
    ],
)
def test_reject_unverified_members_before_rewrite(tmp_path, entries, error):
    original, target = tmp_path / "source.tar.gz", tmp_path / "out.tar.gz"
    backend(original, entries, STAMP)
    with pytest.raises(SystemExit, match=error):
        REPACK(tmp_path, original, target, VERSION, STAMP)
    assert not target.exists()


@pytest.mark.parametrize("kind", [tarfile.SYMTYPE, tarfile.LNKTYPE, tarfile.FIFOTYPE])
def test_reject_special_member_before_rewrite(tmp_path, kind):
    original, target = tmp_path / "source.tar.gz", tmp_path / "out.tar.gz"
    backend(original, [(f"{ROOT}/PKG-INFO", b"")], STAMP, kind=kind)
    with pytest.raises(SystemExit, match="sdist special file"):
        REPACK(tmp_path, original, target, VERSION, STAMP)
    assert not target.exists()


def test_reject_oversized_generated_file_before_rewrite(tmp_path):
    original, target = tmp_path / "source.tar.gz", tmp_path / "out.tar.gz"
    backend(original, [(f"{ROOT}/PKG-INFO", bytes(8 * 1024**2 + 1))], STAMP)
    with pytest.raises(SystemExit, match="sdist inventory"):
        REPACK(tmp_path, original, target, VERSION, STAMP)
    assert not target.exists()


def test_recheck_generated_file_bytes_after_rewrite(tmp_path, monkeypatch):
    original = tmp_path / "source.tar.gz"
    backend(original, payload(tmp_path), STAMP)
    write = tarfile.TarFile.addfile

    def change_metadata(self, member, fileobj=None):
        if member.name == f"{ROOT}/PKG-INFO":
            fileobj = io.BytesIO(b"modified")
        write(self, member, fileobj)

    monkeypatch.setattr(tarfile.TarFile, "addfile", change_metadata)
    with pytest.raises(SystemExit, match="sdist rewrite"):
        REPACK(tmp_path, original, tmp_path / "out.tar.gz", VERSION, STAMP)
