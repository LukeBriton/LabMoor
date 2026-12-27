"""Operator-only scalar import starts with a local review, never with a service call."""

from __future__ import annotations

import io
import json
import os
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

import pytest

from labmoor import cli
from labmoor.controller import (
    client,
    lightning_csv,
    operations,
    tensorboard_events,
    trainer_history,
)
from labmoor.private import Record, digest
from labmoor.research import scalars
from labmoor.snapshot import policy

CHANGED = (3, "TENSORBOARD_CHANGED")
VERIFY = (5, "TENSORBOARD_VERIFY")
INVALID = (2, "INVALID_REQUEST")
ARGUMENTS = (2, "INVALID_ARGUMENTS")
HIDDEN = "step/split_validation/precision"
MAPPING = ["--map", "3:test:accuracy", "--map", "1:train:loss"]


def event(clock: float = 1735689600.0) -> bytes:
    meta, data = scalars.file(
        [
            dict(step=0, split="train", loss=0.3125, lr=0.03125),
            dict(step=1, split="validation", accuracy=0.625, precision=0.8125),
            dict(step=128, split="train", loss=0.25, lr=0.015625),
        ],
        clock,
    )
    assert meta["events"] == 3 and meta["scalars"] == 6 and HIDDEN.encode() in data
    return data


@pytest.fixture
def source(tmp_path: Path) -> Path:
    path = tmp_path / "events.out.tfevents.PRIVATE_node & 训练🧪"
    path.write_bytes(event())
    return path


def call(
    *args: object,
    home: Path | None = None,
    operation: str = "tensorboard-convert",
    problem: tuple[int, str] | None = None,
) -> Record:
    argv = ["controller"]
    if home is not None:
        argv.extend(["--home", str(home)])
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        status = cli.main([*argv, operation, *map(str, args), "--json"])
    raw = out.getvalue()
    assert not err.getvalue()
    assert all(x not in raw for x in ("PRIVATE", HIDDEN, "precision", "0.8125"))
    reply: Record = json.loads(raw)
    if problem is None:
        assert status == 0 and reply.pop("ok") is True
    else:
        code, message = problem
        assert status == code and set(reply) == {"ok", "error"}
        assert reply["ok"] is False and reply["error"]["code"] == message
    return reply


def test_catalog_preview_and_verified_copy_need_no_controller(source: Path) -> None:
    home = source.parent / "PRIVATE_unused"
    target = source.parent / "PRIVATE 副本 & 复验"
    chosen = ["--file", source]
    with (
        patch.object(client, "call", side_effect=AssertionError),
        patch("socket.socket", side_effect=AssertionError),
        patch("subprocess.Popen", side_effect=AssertionError),
        patch.object(trainer_history, "convert", side_effect=AssertionError),
        patch.object(lightning_csv, "convert", side_effect=AssertionError),
    ):
        features = call(operation="capabilities")["capabilities"]
        assert {"trainer-history-1", "lightning-csv-1", "tensorboard-scalars-1"} <= set(
            features["operator_features"]
        )
        assert "tensorboard-convert" not in operations.WRITES
        assert "tensorboard" not in str(features["mcp"])
        before = policy.identity(source.lstat())
        with patch.object(tensorboard_events, "convert", side_effect=AssertionError):
            result = call(*chosen, "--catalog", home=home)
        assert set(result) == {"catalog"}
        catalog = result["catalog"]
        assert catalog["format"] == "tensorboard-catalog-1"
        assert [tag["name"] for tag in catalog["tags"]] == [
            "step/split_train/loss",
            "step/split_train/lr",
            "step/split_validation/accuracy",
            None,
        ]
        assert catalog["tags"][-1] == dict(
            tag=4, sha256=policy.hash_bytes(HIDDEN.encode()), name=None, count=1, first=3, last=3
        )
        assert catalog["source"]["sha256"] == policy.hash_bytes(event())
        preview = call(*chosen, home=home)["preview"]
        assert preview["format"] == "tensorboard-scalars-1"
        assert preview["source"] == catalog["source"]
        assert preview["ignored"]["unmapped"] == 1 and preview["output"]["rows"] == 3
        for body in (catalog, preview):
            assert body["digest"] == digest({k: v for k, v in body.items() if k != "digest"})
        assert list(source.parent.iterdir()) == [source]
        for rejected in (
            catalog["digest"],
            *(preview[k]["sha256"] for k in ("source", "output", "provenance")),
        ):
            call(*chosen, "--accept", rejected, "--out", target, problem=CHANGED)
        assert not target.exists()
        accepted = [*chosen, "--accept", preview["digest"]]
        assert call(*accepted, "--out", target, home=home) == dict(preview=preview, written=True)
        call(*accepted, "--out", target, problem=(3, "OUTPUT_EXISTS"))
        assert {p.name for p in target.iterdir()} == {"provenance.json", "measurements.jsonl"}
        files = [target, *target.iterdir()]
        identities = [policy.identity(p.lstat()) for p in files]
        with (
            patch.object(policy, "publish", side_effect=AssertionError),
            patch.object(Path, "mkdir", side_effect=AssertionError),
        ):
            assert call(*accepted, "--verify", target, home=home) == dict(
                preview=preview, verified=True
            )
        assert [policy.identity(p.lstat()) for p in files] == identities
        assert policy.identity(source.lstat()) == before and source.read_bytes() == event()
        assert not home.exists()
        for part in ("output", "provenance"):
            meta = preview[part]
            data = (target / meta["file"]).read_bytes()
            assert len(data) == meta["size"] and policy.hash_bytes(data) == meta["sha256"]
            assert HIDDEN.encode() not in data and b"PRIVATE" not in data
        if os.name != "nt":
            assert all(not p.stat().st_mode & 0o077 for p in files)


@pytest.mark.parametrize(
    "flags",
    [
        ["--map", "1:val:loss"],
        ["--restart-at", "3"],
        ["--omit-zero-lr"],
        ["--out", "PRIVATE"],
        ["--verify", "PRIVATE"],
        ["--accept", "0" * 64],
        ["--out", "PRIVATE", "--accept", "0" * 64],
        ["--verify", "PRIVATE", "--accept", "0" * 64],
    ],
)
def test_catalog_is_exclusive_before_any_path_access(flags: list[str]) -> None:
    with patch.object(policy, "tree", side_effect=AssertionError):
        call("--file", "PRIVATE", "--catalog", *flags, problem=INVALID)


@pytest.mark.parametrize(
    "flags",
    [
        ["--catalog", "--catalog"],
        ["--catalog=false"],
        ["--cat"],
        ["--file", "PRIVATE"],
        ["--map"],
        ["--restart-at", "PRIVATE"],
        ["--omit-zero-lr", "--omit-zero-lr"],
        ["--accept", "a", "--accept", "b"],
        ["--out", "PRIVATE", "--verify", "PRIVATE"],
    ],
)
def test_ambiguous_options_do_not_echo_inputs(flags: list[str]) -> None:
    with patch.object(policy, "tree", side_effect=AssertionError):
        call("--file", "PRIVATE", *flags, problem=ARGUMENTS)


def test_no_catalog_or_fallback_in_other_formats(source: Path) -> None:
    for operation in ("trainer-convert", "lightning-convert"):
        call("--file", source, "--catalog", operation=operation, problem=ARGUMENTS)
    for flag in ("--accept", "--verify", "--out"):
        call("--file", source, flag, "PRIVATE", problem=INVALID)
    args = ["--file", source]
    call(*args, "--map", "PRIVATE", problem=(2, "TENSORBOARD_MAPPING"))
    call(
        *args, "--map", "1:train:loss", "--map", "3:train:loss", problem=(2, "TENSORBOARD_MAPPING")
    )
    call(*args, "--restart-at", "1", problem=(2, "TENSORBOARD_RESTART"))
    data = event()
    source.write_bytes(data[:-1] + bytes([data[-1] ^ 1]))
    for options in ([], ["--catalog"]):
        call(*args, *options, problem=(2, "TENSORBOARD_CRC"))


def test_mapping_and_restart_frames_replace_the_defaults_and_require_new_review(
    source: Path,
) -> None:
    args = ["--file", source]
    target = source.parent / "PRIVATE 转换"
    preview = call(*args)["preview"]
    selected = [*args, *MAPPING, "--restart-at", "3", "--restart-at", "4"]
    change = call(*selected)["preview"]
    assert change["restart_at"] == [3, 4]
    assert [m["tag"] for m in change["mapping"]["tags"]] == [1, 3]
    for options in (MAPPING, ["--restart-at", "3"], ["--omit-zero-lr"]):
        call(*args, *options, "--accept", preview["digest"], "--out", target, problem=CHANGED)
    assert not target.exists()
    accept = [*selected, "--accept", change["digest"]]
    assert call(*accept, "--out", target)["written"]
    assert call(*accept, "--verify", target)["verified"]
    rows = [json.loads(row) for row in (target / "measurements.jsonl").read_bytes().splitlines()]
    assert rows == [
        dict(segment=0, step=0, split="train", loss=0.3125),
        dict(segment=1, step=1, split="test", accuracy=0.625),
        dict(segment=2, step=128, split="train", loss=0.25),
    ]


def test_eval_requires_an_explicit_split_without_revealing_the_tag(source: Path) -> None:
    tag = b"step/split_eval/accuracy"
    _, data = scalars.file([dict(step=9, split="eval", accuracy=0.8125)], 1735689600.0)
    assert tag in data
    source.write_bytes(data)
    args = ["--file", source]
    catalog = call(*args, "--catalog")["catalog"]
    assert catalog["tags"] == [
        dict(tag=1, sha256=policy.hash_bytes(tag), name=None, first=2, last=2, count=1)
    ]
    call(*args, problem=(2, "TENSORBOARD_EMPTY"))
    chosen = [*args, "--map", "1:test:accuracy"]
    preview = call(*chosen)["preview"]
    assert preview["mapping"]["tags"] == [
        dict(tag=1, sha256=policy.hash_bytes(tag), split="test", metric="accuracy")
    ]
    target = source.parent / "PRIVATE manual"
    assert call(*chosen, "--out", target, "--accept", preview["digest"])["written"]
    assert json.loads((target / "measurements.jsonl").read_bytes()) == dict(
        segment=0, split="test", step=9, accuracy=0.8125
    )
    assert tag not in (target / "provenance.json").read_bytes()


def test_source_clock_and_replacement_during_write_are_bound(source: Path) -> None:
    target = source.parent / "PRIVATE save"
    args = ["--file", source]
    original = call(*args)["preview"]
    source.write_bytes(event(1735689601.0))
    changed = call(*args)["preview"]
    assert changed["output"] == original["output"] and changed["digest"] != original["digest"]
    call(*args, "--accept", original["digest"], "--out", target, problem=CHANGED)
    convert = tensorboard_events.convert

    def replace(
        data: bytes, starts: list[int], *, mappings: list[str] | None, omit_zero_lr: bool
    ) -> tuple[Record, dict[str, bytes]]:
        source.write_bytes(event())
        return convert(data, starts, mappings=mappings, omit_zero_lr=omit_zero_lr)

    with patch.object(tensorboard_events, "convert", side_effect=replace):
        call(*args, "--out", target, "--accept", changed["digest"], problem=(3, "INPUT_CHANGED"))
    assert not target.exists()


@pytest.mark.parametrize("name", ["measurements.jsonl", "provenance.json", "PRIVATE-extra"])
def test_verify_rejects_changes_without_repair(source: Path, name: str) -> None:
    target = source.parent / "PRIVATE check"
    args = ["--file", source, "--accept", call("--file", source)["preview"]["digest"]]
    assert call(*args, "--out", target)["written"]
    path = target / name
    edited = b"x" + (path.read_bytes()[1:] if path.exists() else b"")
    path.write_bytes(edited)
    call(*args, "--verify", target, problem=VERIFY)
    assert path.read_bytes() == edited


@pytest.mark.parametrize("flags", [[], ["--catalog"]])
def test_catalog_and_convert_use_same_local_limits_and_path_checks(
    source: Path, flags: list[str]
) -> None:
    source.write_bytes(b"x" * (4 * 1024**2 + 1))
    call("--file", source, *flags, problem=(2, "TENSORBOARD_LIMIT"))
    (source.parent / "controller.local.json").write_bytes(b"PRIVATE")
    call("--file", source, *flags, problem=(3, "UNSAFE_PATH"))
