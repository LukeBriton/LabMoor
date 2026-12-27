"""The offline kit retains exact bytes across clocks and local release directories."""

import hashlib
import os
import re
import runpy
import zipfile
from pathlib import Path

import pytest

TOOLS = Path(__file__).resolve().parents[1] / "tools"
BUILD = runpy.run_path(str(TOOLS / "build-candidate.py"))
KIT = BUILD["offline_kit"]


def chapters(template):
    links = re.findall('href="([^"]+)"', template)
    assert set(links) == {f"Manual.html#chapter-{i}" for i in range(27, 40)}
    assert len(links) == 13
    return [next((TOOLS.parent / "docs").glob(f"{n}-*.md")).name for n in range(27, 40)]


def test_offline_links_preserve_examples_and_never_point_outside_kit():
    template = (TOOLS / "candidate-start.html").read_text("utf-8")
    guides = chapters(template)
    paths = (*("docs/" + name for name in guides), "examples/trainer.synthetic.json")
    examples = re.compile(r"```.*?```", re.S)
    for name in guides:
        doc = (TOOLS.parent / "docs" / name).read_bytes()
        flat = BUILD["offline_links"](doc, paths).decode("utf-8")
        assert examples.findall(flat) == examples.findall(doc.decode("utf-8"))
        for link in re.findall(r"\]\(([^()\s]+)\)", examples.sub("", flat)):
            assert link.partition("#")[0] in {*guides, "trainer.synthetic.json"}
        if name == "37-trainer-history.md":
            assert "(trainer.synthetic.json)" in flat and "docs/adr/0072-" in flat


def test_deterministic_unpacked_install_guide_and_internal_hashes(tmp_path):
    first, second = tmp_path / "一次", tmp_path / "二 &"
    for target in (first, second):
        target.mkdir()
    template = (TOOLS / "candidate-start.html").read_text("utf-8")
    for name in ("COMMIT_TEXT", "VERSION_TEXT", "BUILD_TEXT", "WHEEL_TEXT"):
        assert template.count(name) == 1
    assert "<script" not in template and "http://" not in template and "https://" not in template
    names = chapters(template)
    inputs = [TOOLS.parent / "docs" / name for name in names]
    samples = ["metrics.synthetic.csv", "metrics.candidate.synthetic.csv", "trainer.synthetic.json"]
    for name in samples:
        assert name in template
        inputs.append(TOOLS.parent / "examples" / name)
    manual = tmp_path / "Manual.html"
    render = runpy.run_path(str(TOOLS / "offline-manual.py"))["render"]
    manual.write_bytes(render(inputs[: len(names)], inputs[len(names) :]))
    inputs.append(manual)
    stub = tmp_path / "START-HERE.html"
    stub.write_text(template, encoding="utf-8")
    inputs.append(stub)
    original = KIT(first, "0.1.0.dev8", "1786400000", inputs)
    os.utime(stub, (1750000000, 1750000000))
    repeated = KIT(second, "0.1.0.dev8", "1786400000", inputs)
    assert original.read_bytes() == repeated.read_bytes()
    with zipfile.ZipFile(original) as archive:
        assert set(archive.namelist()) == {
            *names,
            *samples,
            "START-HERE.html",
            "Manual.html",
            "SHA256SUMS",
        }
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


def test_installed_trainer_history_guide_preserves_line_mapping():
    import json

    from labmoor.controller import trainer_history

    data = (TOOLS.parent / "examples" / "trainer.synthetic.json").read_bytes()
    preview, files = trainer_history.convert(data, [])
    assert preview["source"]["sha256"] == (
        "6e6d6f0bb3a4b9b49a95326f794ca6338330ffe90748e6ff8af0a8fd15a9c2f7"
    )
    assert preview["output"]["sha256"] == (
        "d9cd2b36f4940a58e07c33dce6702a195a562dd87094a8ad8555876d6f5f1398"
    )
    rows = files[trainer_history.OUTPUT].splitlines(keepends=True)
    proof = json.loads(files[trainer_history.INDEX])
    assert len(rows) == len(proof["lines"]) == 6
    assert proof["lines"][3]["record"] == 4
    assert proof["lines"][3]["sha256"] == hashlib.sha256(rows[3]).hexdigest()


def test_walkthrough_step_alignment_and_file_receipts(tmp_path):
    from test_controller_alignment_view import add, export, query, reviewed, see

    from labmoor.controller import store

    guide = (TOOLS.parent / "docs" / "32-local-measurements.md").read_text("utf-8")
    with store.authority(store.initialize(tmp_path / "按步比较")) as active:
        ids = []
        for name, size in [
            ("metrics.synthetic.csv", 808),
            ("metrics.candidate.synthetic.csv", 626),
        ]:
            raw = (TOOLS.parent / "examples" / name).read_bytes()
            assert len(raw) == size and hashlib.sha256(raw).hexdigest() in guide
            ids.append(add(active, raw))
        args = reviewed(active, query(*ids))
        page = see(active, args)
        info = page["comparison"]
        assert [info[k] for k in ("total", "n", "baseline_only", "candidate_only", "neither")] == [
            7,
            3,
            2,
            1,
            1,
        ]
        assert info["low"]["step"] == 20 and info["high"]["step"] == info["last"]["step"] == 60
        assert [round(row["delta"], 2) for row in page["items"] if row["delta"] is not None] == [
            0.03,
            -0.03,
            0.06,
        ]
        assert page["items"][3]["candidate"] is None
        located = see(active, args, from_step=45)["items"][0]
        assert located["step"] == 50 and located["candidate"]["line"] == 11
        assert located["candidate"]["value"] is None
        result = export(active, dict(args, evidence=info["evidence"]))
        assert result["json"]["sha256"] == info["evidence"]
        assert (
            len((active.root.home / result["directory"] / "aligned.csv").read_bytes().splitlines())
            == 8
        )
