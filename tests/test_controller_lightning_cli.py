"""Offline Lightning CLI, local review boundaries and private two-file publication."""

from __future__ import annotations

import io
import json
import os
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

import pytest

from labmoor import cli
from labmoor.controller import client, lightning_csv, operations, trainer_history
from labmoor.private import Record, digest
from labmoor.snapshot import policy

DATA = (
    b'step,epoch,train_loss,val/acc,lr,"PRIVATE_HEADER,notes"\r\n'
    b'7001,1,0.123456,,,"PRIVATE_CELL,msg"\r\n'
    b"7001,,0.1234560,0.778899,1e-5,\r\n"
    b"7002,2,0.654321,0.825,,other"
)
MAPPING = ["--map", "4:test:f1", "--map", "3:train:loss"]
CHANGED = (3, "LIGHTNING_CHANGED")
VERIFY = (5, "LIGHTNING_VERIFY")


def call(
    *args: object,
    problem: tuple[int, str] | None = None,
    operation: str = "lightning-convert",
    home: Path | None = None,
) -> Record:
    argv = ["controller"]
    if home is not None:
        argv.extend(["--home", str(home)])
    stdout, stderr = io.StringIO(), io.StringIO()
    with redirect_stdout(stdout), redirect_stderr(stderr):
        status = cli.main([*argv, operation, *map(str, args), "--json"])
    text = stdout.getvalue()
    assert stderr.getvalue() == ""
    assert all(word not in text for word in ("PRIVATE", "0.123456", "0.778899"))
    result: Record = json.loads(text)
    if problem is None:
        assert status == 0 and result.pop("ok") is True
    else:
        assert result["ok"] is False and (status, result["error"]["code"]) == problem
        assert set(result) == {"ok", "error"}
    return result


@pytest.fixture
def source(tmp_path: Path) -> Path:
    path = tmp_path / "PRIVATE 日志 & 训练 🧪.csv"
    path.write_bytes(DATA)
    return path


def test_public_cli_only_uses_selected_local_files(source: Path) -> None:
    home = source.parent / "PRIVATE_unused"
    output = source.parent / "PRIVATE 转换 1"
    chosen = ["--file", source]
    with (
        patch.object(client, "call", side_effect=AssertionError),
        patch("socket.socket", side_effect=AssertionError),
        patch("subprocess.Popen", side_effect=AssertionError),
        patch.object(trainer_history, "convert", side_effect=AssertionError),
    ):
        capabilities = call(operation="capabilities")["capabilities"]
        assert {"trainer-history-1", "lightning-csv-1"} <= set(capabilities["operator_features"])
        assert "lightning-convert" not in operations.WRITES
        assert "lightning" not in str(capabilities["mcp"])
        preview = call(*chosen)["preview"]
        assert list(source.parent.iterdir()) == [source]
        assert preview["format"] == "lightning-csv-1"
        assert preview["digest"] == digest({k: v for k, v in preview.items() if k != "digest"})
        assert preview["source"] == dict(
            size=len(DATA), sha256=policy.hash_bytes(DATA), records=3, columns=6
        )
        assert preview["merged"] == preview["duplicates"] == 1
        assert preview["output"]["rows"] == 4
        assert preview["mapping"]["omit_zero_lr"] is False
        accepted = [*chosen, "--accept", preview["digest"]]
        assert call(*accepted, "--out", output, home=home) == dict(preview=preview, written=True)
        assert {p.name for p in output.iterdir()} == {"provenance.json", "measurements.jsonl"}
        lines = json.loads((output / "provenance.json").read_bytes())["lines"]
        assert lines[0]["fields"] == {"loss": [2, 3], "lr": [3], "epoch": [2]}
        assert lines[1]["fields"] == {"accuracy": [3]}
        paths = [source, output, *output.iterdir()]
        before = [policy.identity(path.lstat()) for path in paths]
        with (
            patch.object(Path, "mkdir", side_effect=AssertionError),
            patch.object(policy, "publish", side_effect=AssertionError),
            patch.object(policy, "durable", side_effect=AssertionError),
            patch("tempfile.NamedTemporaryFile", side_effect=AssertionError),
        ):
            assert call(*accepted, "--verify", output) == dict(preview=preview, verified=True)
        assert before == [policy.identity(path.lstat()) for path in paths]
    assert not home.exists() and source.read_bytes() == DATA
    if os.name != "nt":
        assert all(not (path.stat().st_mode & 0o077) for path in paths[1:])


def test_repeated_mapping_replaces_defaults_and_binds_physical_restart_lines(source: Path) -> None:
    source.write_bytes(
        DATA.replace(b"7001,,", b"5,,").replace(b"7002,2", b"0,0").replace(b"1e-5", b"0")
    )
    output = source.parent / "PRIVATE_saved"
    chosen = ["--file", source, "--restart-at", 3, "--restart-at", 4]
    call(*chosen, problem=(2, "SERIES_NUMBER"))
    default = call(*chosen, "--omit-zero-lr")["preview"]
    assert default["ignored"]["zero_lr"] == 1
    call("--file", source, *MAPPING, problem=(2, "SERIES_ORDER"))
    preview = call(*chosen, *MAPPING)["preview"]
    assert preview["restart_at"] == [3, 4]
    assert preview["mapping"]["columns"] == [
        dict(column=3, split="train", metric="loss"),
        dict(column=4, split="test", metric="f1"),
    ]
    assert preview["ignored"]["zero_lr"] == 0
    call(*chosen, *MAPPING, "--out", output, "--accept", default["digest"], problem=CHANGED)
    assert not output.exists()
    chosen.extend([*MAPPING, "--accept", preview["digest"]])
    assert call(*chosen, "--out", output)["written"]
    assert call(*chosen, "--verify", output)["verified"]
    rows = [json.loads(row) for row in (output / "measurements.jsonl").read_bytes().splitlines()]
    assert [(r["segment"], r["step"], r["split"]) for r in rows] == [
        (0, 7001, "train"),
        (1, 5, "train"),
        (1, 5, "test"),
        (2, 0, "train"),
        (2, 0, "test"),
    ]
    assert rows[2]["f1"] == 0.778899 and "epoch" not in rows[2]


@pytest.mark.parametrize(
    "flags",
    [
        ["--file", "PRIVATE_other"],
        ["--accept", "a", "--accept", "b"],
        ["--verify", "a", "--out", "b"],
        ["--out", "a", "--out", "b"],
        ["--verify", "a", "--verify", "b"],
        ["--omit-zero-lr", "--omit-zero-lr"],
        ["--omit-zero-lr=false"],
        ["--ma", "4:val:accuracy"],
        ["--map"],
        ["--restart-at", "PRIVATE_number"],
        ["--request", "PRIVATE_request"],
    ],
)
def test_argument_errors_are_private_and_precede_io(flags: list[str]) -> None:
    with patch.object(policy, "tree", side_effect=AssertionError):
        call("--file", "PRIVATE_first", *flags, problem=(2, "INVALID_ARGUMENTS"))


@pytest.mark.parametrize("flag", ["--accept", "--verify", "--out"])
def test_each_single_mode_flag_requires_its_partner(flag: str) -> None:
    with patch.object(policy, "tree", side_effect=AssertionError):
        call("--file", "PRIVATE_first", flag, "PRIVATE_value", problem=(2, "INVALID_REQUEST"))


def test_mapping_not_enabled_for_trainer_and_no_fallback_on_invalid_input(source: Path) -> None:
    call("--file", source, *MAPPING, operation="trainer-convert", problem=(2, "INVALID_ARGUMENTS"))
    for mapping in ("3:val:loss", "1:val:loss", "6:test:f1", "PRIVATE_BAD"):
        call("--file", source, *MAPPING, "--map", mapping, problem=(2, "LIGHTNING_MAPPING"))
    source.write_bytes(DATA.replace(b"0.1234560", b"0.123456000000000001"))
    call("--file", source, problem=(2, "LIGHTNING_CONFLICT"))
    source.write_bytes(DATA.replace(b"0.123456", b"PRIVATE_invalid"))
    call("--file", source, problem=(2, "SERIES_NUMBER"))


def test_review_binds_original_even_when_measurements_match(source: Path) -> None:
    output = source.parent / "PRIVATE_saved"
    chosen = ["--file", source]
    preview = call(*chosen)["preview"]
    save = [*chosen, "--out", output, "--accept"]
    for key in ("source", "output", "provenance"):
        call(*save, preview[key]["sha256"], problem=CHANGED)
    for flags in (MAPPING, ["--omit-zero-lr"], ["--restart-at", 4]):
        call(*save, preview["digest"], *flags, problem=CHANGED)
    assert not output.exists()
    assert call(*save, preview["digest"])["written"]
    call(*save, preview["digest"], problem=(3, "OUTPUT_EXISTS"))
    source.write_bytes(DATA.replace(b"PRIVATE_CELL", b"PRIVATE_EDIT"))
    check = [*chosen, "--verify", output, "--accept"]
    call(*check, preview["digest"], problem=CHANGED)
    edited = call(*chosen)["preview"]
    assert edited["output"] == preview["output"] and edited["digest"] != preview["digest"]
    call(*check, edited["digest"], problem=VERIFY)


@pytest.mark.parametrize("name", ["measurements.jsonl", "provenance.json", "PRIVATE_extra"])
def test_verify_does_not_repair_or_trust_files(source: Path, name: str) -> None:
    output = source.parent / "PRIVATE_saved"
    chosen = ["--file", source, "--accept", call("--file", source)["preview"]["digest"]]
    call(*chosen, "--out", output)
    changed = output / name
    data = b"PRIVATE" + (changed.read_bytes()[7:] if changed.exists() else b"")
    changed.write_bytes(data)
    call(*chosen, "--verify", output, problem=VERIFY)
    assert changed.read_bytes() == data


@pytest.mark.parametrize("edit_source", [True, False])
def test_verify_detects_changes_while_reading_measurements(source: Path, edit_source: bool) -> None:
    output = source.parent / "PRIVATE_saved"
    chosen = ["--file", source, "--accept", call("--file", source)["preview"]["digest"]]
    call(*chosen, "--out", output)
    changed = source if edit_source else output / "provenance.json"
    read = policy.stable

    def concurrent_edit(path: Path, limit: int) -> bytes:
        if path.name == "measurements.jsonl":
            changed.write_bytes(changed.read_bytes() + b" ")
        return read(path, limit)

    problem = (3, "INPUT_CHANGED") if edit_source else VERIFY
    with patch.object(policy, "stable", side_effect=concurrent_edit):
        call(*chosen, "--verify", output, problem=problem)


def test_source_change_during_conversion_blocks_writes(source: Path) -> None:
    output = source.parent / "PRIVATE_saved"
    accepted = call("--file", source)["preview"]["digest"]
    convert = lightning_csv.convert

    def change(
        data: bytes, starts: list[int], *, mappings: list[str] | None, omit_zero_lr: bool
    ) -> tuple[Record, dict[str, bytes]]:
        source.write_bytes(DATA + b"\n")
        return convert(data, starts, mappings=mappings, omit_zero_lr=omit_zero_lr)

    with patch.object(lightning_csv, "convert", side_effect=change):
        call("--file", source, "--out", output, "--accept", accepted, problem=(3, "INPUT_CHANGED"))
    assert not output.exists()


@pytest.mark.parametrize("failed", ["provenance.json", "measurements.jsonl"])
def test_publication_checks_index_before_rows_and_never_reuses_partial_output(
    source: Path, failed: str
) -> None:
    output = source.parent / "PRIVATE_saved"
    save = [
        "--file",
        source,
        "--out",
        output,
        "--accept",
        call("--file", source)["preview"]["digest"],
    ]
    publish = policy.publish

    def interrupt(path: Path, data: bytes) -> None:
        if path.name == failed:
            if failed == "measurements.jsonl":
                raise OSError("PRIVATE_failure")
            data = data[:-1]
        publish(path, data)

    with patch.object(policy, "publish", side_effect=interrupt):
        code = "LOCAL_IO" if failed == "measurements.jsonl" else "LIGHTNING_WRITE"
        call(*save, problem=(5, code))
    assert [path.name for path in output.iterdir()] == ["provenance.json"]
    call(*save, problem=(3, "OUTPUT_EXISTS"))


def test_source_paths_limits_and_controller_markers_are_checked_before_reading(
    source: Path,
) -> None:
    with patch.object(policy, "tree", side_effect=AssertionError):
        call("--file", "//invalid.invalid/share/PRIVATE.csv", problem=(2, "NONLOCAL_PATH"))
        call("--file", source / ".." / "PRIVATE.csv", problem=(3, "UNSAFE_PATH"))
    accepted = call("--file", source)["preview"]["digest"]
    protected = source.parent / "PRIVATE_root"
    protected.mkdir(mode=0o700)
    (protected / "controller.json").write_bytes(b"{}")
    nested = protected / "PRIVATE.csv"
    nested.write_bytes(DATA)
    save = ["--file", source, "--out", protected / "result", "--accept", accepted]
    call(*save, problem=(3, "UNSAFE_PATH"))
    assert not (protected / "result").exists()
    with patch.object(policy, "stable", side_effect=AssertionError):
        call("--file", nested, problem=(3, "UNSAFE_PATH"))
        oversized = source.parent / "PRIVATE_large.csv"
        with oversized.open("wb") as stream:
            stream.truncate(lightning_csv.MAX_SOURCE + 1)
        call("--file", oversized, problem=(2, "LIGHTNING_LIMIT"))
        source.with_suffix(".link").hardlink_to(source)
        call("--file", source, problem=(3, "UNSAFE_PATH"))
