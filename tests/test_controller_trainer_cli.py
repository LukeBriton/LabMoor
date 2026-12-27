"""A reviewed local copy remains independent of controller roots and service access."""

import argparse
import json
import os
import sys
from pathlib import Path
from unittest.mock import patch

import pytest

from labmoor.controller import client, series_cli, trainer_cli, trainer_history
from labmoor.private import Problem, encode
from labmoor.snapshot import policy

SAMPLE = Path(__file__).parents[1] / "examples" / "trainer.synthetic.json"
DATA = b'{"memo":"PRIVATE","log_history":[{"step":8,"loss":0.1234},{"step":9,"eval_f1":0.71}]}'


def local(*args):
    parser = argparse.ArgumentParser(allow_abbrev=False)
    trainer_cli.setup(parser)
    return trainer_cli.run(parser.parse_args(list(map(str, args))))


def convert(source, *args):
    return local("--file", source, *args)


def publish(source, target, digest, *args):
    return convert(source, *args, "--out", target, "--accept", digest)


def import_preview(home, path):
    parser = argparse.ArgumentParser()
    series_cli.register(parser.add_subparsers(dest="operation", required=True))
    ns = parser.parse_args(
        ["series-import", "--file", str(path), "--format", "jsonl", "--label", "训练 1"]
    )
    return series_cli.execute(home, ns)["preview"]


def test_sample_to_legacy_import_preview_without_controller_or_network(tmp_path):
    source = tmp_path / "训练 & (1) 🧪.json"
    source.write_bytes(SAMPLE.read_bytes())
    output = tmp_path / "指标 A & B"
    home = tmp_path / "absent"
    with (
        patch.object(client, "call", side_effect=AssertionError),
        patch("socket.socket", side_effect=AssertionError),
        patch("subprocess.Popen", side_effect=AssertionError),
    ):
        review = convert(source)["preview"]
        assert list(tmp_path.iterdir()) == [source]
        assert review["source"] == dict(
            size=662,
            records=7,
            sha256="6e6d6f0bb3a4b9b49a95326f794ca6338330ffe90748e6ff8af0a8fd15a9c2f7",
        )
        assert review["output"] == dict(
            file="measurements.jsonl",
            size=467,
            sha256="d9cd2b36f4940a58e07c33dce6702a195a562dd87094a8ad8555876d6f5f1398",
            rows=6,
        )
        assert review["ignored"]["fractional_epochs"] == 4
        assert review["ignored"]["records"] == 1
        assert review["ignored"]["fields"] == 3
        result = publish(source, output, review["digest"])
        assert result == dict(preview=review, written=True)
        assert {p.name for p in output.iterdir()} == {"measurements.jsonl", "provenance.json"}
        assert source.read_bytes() == SAMPLE.read_bytes()
        for key in ("output", "provenance"):
            meta = review[key]
            body = (output / meta["file"]).read_bytes()
            assert len(body) == meta["size"] and policy.hash_bytes(body) == meta["sha256"]
        legacy = import_preview(home, output / "measurements.jsonl")
        assert legacy["size"] == 467 and legacy["sha256"] == review["output"]["sha256"]
        assert legacy["summary"]["groups"][1]["metrics"]["f1"]["n"] == 3
        assert not home.exists()
        assert encode(source.name)[1:-1] not in encode(result)
        assert encode(output.name)[1:-1] not in encode(result)
        if sys.platform != "win32":
            for path in (output, *output.iterdir()):
                assert not path.stat().st_mode & 0o077


def test_review_pins_ignored_data_output_and_restart_boundaries(tmp_path):
    source, target = tmp_path / "hidden.json", tmp_path / "new"
    source.write_bytes(DATA)
    preview = convert(source)["preview"]
    assert b"PRIVATE" not in encode(preview) and b"0.1234" not in encode(preview)
    for approval in (
        preview["source"]["sha256"],
        preview["output"]["sha256"],
        preview["provenance"]["sha256"],
        preview["digest"].upper(),
        "",
    ):
        with pytest.raises(Problem, match="TRAINER_CHANGED"):
            publish(source, target, approval)
    with pytest.raises(Problem, match="TRAINER_CHANGED"):
        publish(source, target, preview["digest"], "--restart-at", 2)
    for changed in (DATA.replace(b"0.1234", b"0.1235"), DATA.replace(b"PRIVATE", b"IGNORED")):
        source.write_bytes(changed)
        with pytest.raises(Problem, match="TRAINER_CHANGED"):
            publish(source, target, preview["digest"])
        assert not target.exists()
    revised = convert(source)["preview"]
    assert revised["output"] == preview["output"]
    assert revised["provenance"] != preview["provenance"]
    assert revised["digest"] != preview["digest"]
    publish(source, target, revised["digest"])
    index = json.loads((target / "provenance.json").read_bytes())
    assert index["source"] == revised["source"]


def test_source_changed_during_conversion_blocks_publication(tmp_path):
    source = tmp_path / "private.json"
    source.write_bytes(DATA)
    review = convert(source)["preview"]
    target = tmp_path / "fresh"
    original = trainer_history.convert

    def edit(data, starts):
        source.write_bytes(DATA + b" ")
        return original(data, starts)

    with (
        patch.object(trainer_history, "convert", side_effect=edit),
        pytest.raises(Problem, match="INPUT_CHANGED"),
    ):
        publish(source, target, review["digest"])
    assert not target.exists()


def test_explicit_restarts_and_both_write_flags_required(tmp_path):
    source = tmp_path / "chosen.json"
    source.write_bytes(encode(dict(log_history=[dict(step=3, loss=0.2)] * 3)))
    target = tmp_path / "target"
    starts = ["--restart-at", 2, "--restart-at", 3]
    with pytest.raises(Problem, match="SERIES_ORDER"):
        convert(source)
    preview = convert(source, *starts)["preview"]
    assert preview["restart_at"] == [2, 3]
    for args in (["--out", target], ["--accept", preview["digest"]]):
        with pytest.raises(Problem, match="INVALID_REQUEST"):
            convert(source, *starts, *args)
        assert not target.exists()
    publish(source, target, preview["digest"], *starts)
    rows = (target / "measurements.jsonl").read_bytes().splitlines()
    assert [json.loads(row)["segment"] for row in rows] == [0, 1, 2]


@pytest.mark.parametrize("flag", ["--file", "--accept", "--out"])
def test_repeated_single_selection_flags_are_rejected(flag, capsys):
    with pytest.raises(SystemExit):
        local("--file", "PRIVATE", "--accept", "PRIVATE", "--out", "PRIVATE", flag, "OTHER")
    error = capsys.readouterr().err
    assert "PRIVATE" not in error and "OTHER" not in error


def test_never_reuse_output_including_empty_directory_or_original_source(tmp_path):
    source = tmp_path / "selected.json"
    source.write_bytes(DATA)
    digest = convert(source)["preview"]["digest"]
    empty = tmp_path / "new"
    empty.mkdir()
    done = tmp_path / "published"
    publish(source, done, digest)
    (done / "measurements.jsonl").write_bytes(b"retained")
    for path in (empty, source, done):
        with pytest.raises(Problem, match="OUTPUT_EXISTS"):
            publish(source, path, digest)
    assert list(empty.iterdir()) == []
    assert source.read_bytes() == DATA
    assert (done / "measurements.jsonl").read_bytes() == b"retained"


def test_interruption_leaves_index_only_and_diagnostics_do_not_leak(tmp_path):
    source, folder = tmp_path / "SECRET_NAME", tmp_path / "target"
    source.write_bytes(DATA)
    digest = convert(source)["preview"]["digest"]
    original = policy.publish

    def fail_second(path, data):
        if path.name == trainer_history.OUTPUT:
            raise OSError("SECRET_NAME")
        original(path, data)

    with patch.object(policy, "publish", side_effect=fail_second), pytest.raises(Problem) as exc:
        publish(source, folder, digest)
    assert str(exc.value) == "LOCAL_IO" and exc.value.status == 5
    assert exc.value.__context__ is None and exc.value.__cause__ is None
    assert [p.name for p in folder.iterdir()] == [trainer_history.INDEX]
    with pytest.raises(Problem, match="OUTPUT_EXISTS"):
        publish(source, folder, digest)


def test_write_verification_precedes_success(tmp_path):
    source, folder = tmp_path / "selected.json", tmp_path / "target"
    source.write_bytes(DATA)
    digest = convert(source)["preview"]["digest"]

    def corrupt(path, data):
        path.write_bytes(data[:-1])

    with (
        patch.object(policy, "publish", side_effect=corrupt),
        pytest.raises(Problem, match="TRAINER_WRITE"),
    ):
        publish(source, folder, digest)
    assert not (folder / "measurements.jsonl").exists()


@pytest.mark.parametrize(
    "marker", ["controller.local.json", "controller.json", "execution/ledger.sqlite3"]
)
def test_marker_blocks_both_input_and_output_inside_control_roots(tmp_path, marker):
    root = tmp_path / "root"
    (root / marker).parent.mkdir(parents=True)
    (root / marker).write_bytes(b"")
    chosen = root / "nested"
    chosen.mkdir()
    source = chosen / "chosen.json"
    source.write_bytes(DATA)
    with pytest.raises(Problem, match="UNSAFE_PATH"):
        convert(source)
    digest = convert(SAMPLE)["preview"]["digest"]
    with pytest.raises(Problem, match="UNSAFE_PATH"):
        publish(SAMPLE, chosen / "out", digest)
    assert not (chosen / "out").exists()


def test_reject_hardlinks_parent_traversal_and_nonlocal_paths_before_reads(tmp_path):
    source = tmp_path / "chosen.json"
    source.write_bytes(DATA)
    (tmp_path / "alias").hardlink_to(source)
    with pytest.raises(Problem, match="UNSAFE_PATH"):
        convert(source)
    with patch.object(policy, "tree", side_effect=AssertionError):
        with pytest.raises(Problem, match="UNSAFE_PATH"):
            convert(tmp_path / "fake" / ".." / "chosen.json")
        for remote in ("//invalid.invalid/share/private", r"\\.\pipe\private"):
            with pytest.raises(Problem, match="NONLOCAL_PATH"):
                convert(remote)


def test_reject_linked_parent_for_both_input_and_output(tmp_path):
    real = tmp_path / "private"
    real.mkdir(mode=0o700)
    source = real / "chosen.json"
    source.write_bytes(DATA)
    link = tmp_path / "alias"
    try:
        link.symlink_to(real, target_is_directory=True)
    except OSError:
        pytest.skip("directory symlinks unavailable to this test account")
    with pytest.raises(Problem, match="UNSAFE_PATH"):
        convert(link / "chosen.json")
    digest = convert(source)["preview"]["digest"]
    with pytest.raises(Problem, match="UNSAFE_PATH"):
        publish(source, link / "new", digest)
    assert not (real / "new").exists()


@pytest.mark.skipif(os.name != "nt", reason="Windows path aliases")
def test_windows_aliases_blocked_before_filesystem_checks(tmp_path):
    for name in ("NUL", "Com1.txt", "x.json:hidden", "a.", "a ", "CONOUT$", "LPT².txt"):
        with (
            patch.object(policy, "tree", side_effect=AssertionError),
            pytest.raises(Problem, match="UNSAFE_PATH"),
        ):
            convert(tmp_path / name)
