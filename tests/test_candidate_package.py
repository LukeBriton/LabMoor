"""The offline kit retains exact bytes across clocks and local release directories."""

import hashlib
import os
import re
import runpy
import zipfile
from pathlib import Path

import pytest

TOOLS = Path(__file__).resolve().parents[1] / "tools"
KIT = runpy.run_path(str(TOOLS / "build-candidate.py"))["offline_kit"]


def test_deterministic_unpacked_install_guide_and_internal_hashes(tmp_path):
    first, second = tmp_path / "一次", tmp_path / "二 &"
    for target in (first, second):
        target.mkdir()
    template = (TOOLS / "candidate-start.html").read_text("utf-8")
    for name in ("COMMIT_TEXT", "VERSION_TEXT", "BUILD_TEXT", "WHEEL_TEXT"):
        assert template.count(name) == 1
    assert "<script" not in template and "http://" not in template and "https://" not in template
    names = re.findall('href="([^"]+)"', template)
    assert len(set(names)) == 6 and all(Path(name).name == name for name in names)
    inputs = [TOOLS.parent / "docs" / name for name in names]
    sample = TOOLS.parent / "examples" / "metrics.synthetic.csv"
    assert sample.name in template
    inputs.append(sample)
    stub = tmp_path / "START-HERE.html"
    stub.write_text(template, encoding="utf-8")
    inputs.append(stub)
    original = KIT(first, "0.1.0.dev8", "1786400000", inputs)
    os.utime(stub, (1750000000, 1750000000))
    repeated = KIT(second, "0.1.0.dev8", "1786400000", inputs)
    assert original.read_bytes() == repeated.read_bytes()
    with zipfile.ZipFile(original) as archive:
        assert set(archive.namelist()) == {*names, sample.name, "START-HERE.html", "SHA256SUMS"}
        hashes = dict(
            line.split("  ")[::-1] for line in archive.read("SHA256SUMS").decode().splitlines()
        )
        for path in inputs:
            assert archive.read(path.name) == path.read_bytes()
            assert hashlib.sha256(path.read_bytes()).hexdigest() == hashes[path.name]
    with pytest.raises(FileExistsError):
        KIT(first, "0.1.0.dev8", "1786400000", inputs)


def test_reject_ambiguous_or_unexpected_support_files_before_publication(tmp_path):
    left, right = tmp_path / "A", tmp_path / "B"
    left.mkdir()
    right.mkdir()
    a = left / "one.txt"
    a.write_bytes(b"test")
    for name in ("ONE.txt", "SHA256SUMS", "controller.key", "binding.local.json"):
        b = right / name
        b.write_bytes(b"synthetic")
        with pytest.raises(SystemExit):
            KIT(tmp_path, "0.1.0.dev8", "1786400000", [a, b])
        assert not list(tmp_path.glob("*.zip"))


def test_installed_walkthrough_inputs_and_missing_f1():
    from labmoor.controller import series_codec

    data = (TOOLS.parent / "examples" / "metrics.synthetic.csv").read_bytes()
    points = series_codec.parse(data, "csv")
    assert len(points) == 19
    assert len(series_codec.summarize(points)["groups"]) == 5
    assert series_codec.curve(points, 0, "val", "f1")["missing"] == 1
    assert series_codec.curve(points, 0, "val", "f1")["n"] == 5
    assert series_codec.curve(points, 1, "train", "loss")["samples"][0]["step"] == 0
