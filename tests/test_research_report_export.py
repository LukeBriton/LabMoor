"""Operator-only historical conversion. No authority or paths cross the browser boundary."""

import base64
import hashlib
import os
from unittest.mock import patch

import pytest
from test_research_cli import call
from test_research_control import peer as peer
from test_research_historical_report import later
from test_research_report_series import _args, _snapshot
from test_research_reporting import result
from test_research_tensorboard import fixture_path, report
from test_research_verification import offline_state

from labmoor import transport
from labmoor.controller import series_files
from labmoor.private import Problem, digest, encode
from labmoor.research import report_export as bridge
from labmoor.research import report_series, reporting
from labmoor.workbench.service import Service

SHA = "a" * 64
LOCATOR = dict(report=SHA, experiment=1)
DESIGN = dict(
    LOCATOR, axis="step", columns=[dict(field="loss", split="train")], allow_limited=False
)
BLOCK = dict(DESIGN, part="index", offset=0, digest=SHA)


def fetch(handle, query, expected, part):
    meta = expected[part]
    content = bytearray()
    at = 0
    while at is not None:
        assert at == len(content)
        response = handle(bridge.READ, dict(query, part=part, digest=expected["digest"], offset=at))
        assert len(encode(response)) <= 120 * 1024
        raw = base64.b64decode(response.pop("data"), validate=True)
        assert len(raw) == min(48 * 1024, meta["bytes"] - at) > 0
        content.extend(raw)
        following = len(content) if len(content) < meta["bytes"] else None
        assert response == dict(
            format=report_series.FORMAT,
            part=part,
            offset=at,
            bytes=meta["bytes"],
            sha256=meta["sha256"],
            digest=expected["digest"],
            next=following,
        )
        at = following
    assert hashlib.sha256(content).hexdigest() == meta["sha256"]
    return bytes(content)


def test_same_cli_gui_bytes_after_supplementary_read(peer, capsys, tmp_path):
    home = peer.home
    item = result(peer, 0.75)
    key, original = report(peer, [item])
    later(peer, item["run"], "stdout")
    root = tmp_path / "新 & 私有"
    root.mkdir(mode=0o700)
    destination = root / "序列"
    before = offline_state(home)
    handle = Service(home).handle
    locator = dict(report=key, experiment=1)
    query = dict(DESIGN, **locator, axis="epoch")
    command = [bridge.CATALOG, "--report", key, "--experiment", 1]
    with patch.object(transport, "_run", side_effect=AssertionError):
        catalog = call(capsys, home, *command)["series"]
        assert catalog == handle(bridge.CATALOG, locator) and catalog["axes"] == ["epoch"]
        command.extend(["--axis", "epoch", "--column", "loss=train"])
        preview = call(capsys, home, *command)["series"]
        assert preview == handle(bridge.PREVIEW, query)
        assert preview["summary"]["rows"] == 2 and not destination.exists()
        command.extend(["--expect", preview["digest"]])
        refused = call(capsys, home, *command, "--output", home / "bad", status=3)
        assert refused["error"]["code"] == "UNSAFE_PATH" and not (home / "bad").exists()
        assert call(capsys, home, *command, "--output", destination)["written"]
        assert call(capsys, home, *command, "--check", destination)["verified"]
        assert {p.name for p in destination.iterdir()} == {
            report_series.OUTPUT,
            report_series.INDEX,
        }
        for part in ("output", "index"):
            actual = (destination / preview[part]["file"]).read_bytes()
            assert fetch(handle, query, preview, part) == actual
            for private in (
                b"private-invocation",
                b"metrics.json",
                b"untrusted",
                str(home).encode(),
            ):
                assert private not in actual
        assert offline_state(home) == before
        table = fixture_path(original / reporting.CSV_NAME)
        raw = table.read_bytes()
        table.write_bytes(raw[:-1] + b"x")
        block = dict(query, part="index", offset=0, digest=preview["digest"])
        with pytest.raises(Problem, match="REPORT_FILE_CHANGED"):
            handle(bridge.READ, block)
        assert (
            call(capsys, home, *command, "--check", destination, status=3)["error"]["code"]
            == "REPORT_FILE_CHANGED"
        )
        assert table.read_bytes() == raw[:-1] + b"x"


def test_each_chunk_rechecks_the_original_and_never_trusts_the_part_name(tmp_path):
    saved = _snapshot(dict(history=[dict(step=i, loss=i / 1000) for i in range(700)]))
    query = _args(saved[0], loss="train")
    handle = Service(tmp_path).handle
    with patch.object(reporting, "restore", return_value=saved) as restore:
        preview = handle(bridge.PREVIEW, query)
        assert preview["index"]["bytes"] > bridge.CHUNK * 2
        expected, files = report_series.convert(*saved, query)
        assert preview == expected
        raw = fetch(handle, query, preview, "index")
        assert raw == files[report_series.INDEX]
        assert restore.call_count == 1 + (len(raw) + bridge.CHUNK - 1) // bridge.CHUNK
        block = dict(query, digest=expected["digest"], part="index", offset=0)
        for bad in (
            dict(digest=digest(expected)),
            dict(columns=[dict(field="loss", split="test")]),
        ):
            with pytest.raises(Problem, match=bridge.CHANGED):
                handle(bridge.READ, dict(block, **bad))
        with pytest.raises(Problem, match=bridge.INVALID):
            handle(bridge.READ, dict(block, offset=bridge.CHUNK * 30))
        restore.side_effect = Problem("REPORT_HISTORY_UNAVAILABLE", 3)
        with pytest.raises(Problem, match="REPORT_HISTORY_UNAVAILABLE"):
            handle(bridge.READ, dict(block, offset=bridge.CHUNK))
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize(
    "action,args",
    [
        (bridge.CATALOG, dict(LOCATOR, output="path")),
        (bridge.PREVIEW, dict(DESIGN, check="path")),
        (bridge.PREVIEW, dict(DESIGN, allow_limited=0)),
        *[
            (bridge.READ, dict(BLOCK, **replacement))
            for replacement in (
                dict(part="../index"),
                dict(part="measurements.jsonl"),
                dict(part=[]),
                dict(offset=1),
                dict(offset=-bridge.CHUNK),
                dict(offset=True),
                dict(offset=1.0),
                dict(offset=2**40),
                dict(digest=SHA.upper()),
                dict(digest=1),
                dict(digest=SHA + " "),
                dict(path="arbitrary"),
                dict(report="other"),
                dict(experiment=True),
            )
        ],
    ],
)
def test_bad_frames_rejected_before_history(tmp_path, action, args):
    with patch.object(reporting, "restore", side_effect=AssertionError):
        with pytest.raises(Problem, match=bridge.INVALID):
            Service(tmp_path).handle(action, args)
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize(
    "action,args", [(bridge.CATALOG, LOCATOR), (bridge.PREVIEW, DESIGN), (bridge.READ, BLOCK)]
)
def test_custom_authorizer_is_not_an_operator(tmp_path, action, args):
    with patch.object(reporting, "restore", side_effect=AssertionError):
        with pytest.raises(Problem, match="OPERATOR_REQUIRED"):
            Service(tmp_path, lambda _: None).handle(action, args)


@pytest.mark.parametrize(
    "extra",
    [
        ["--axis", "step"],
        ["--allow-limited"],
        ["--column", "loss=train"],
        ["--expect", SHA],
        ["--check", "private"],
        ["--axis", "step", "--column", "loss=train", "--output", "private"],
        ["--axis", "step", "--column", "loss=train", "--expect", SHA],
        [
            "--axis",
            "step",
            "--column",
            "loss=train",
            "--expect",
            SHA,
            "--expect",
            SHA,
            "--check",
            "private",
        ],
        ["--axis", "step", "--column", "loss=train", "--allow-limited", "--allow-limited"],
        ["--axis", "step", "--column", "loss=val=train"],
        [
            "--axis",
            "step",
            "--column",
            "loss=train",
            "--check",
            "A",
            "--output",
            "B",
            "--expect",
            SHA,
        ],
    ],
)
def test_cli_rejects_partial_or_ambiguous_selection_before_lookup(tmp_path, capsys, extra):
    with patch.object(reporting, "restore", side_effect=AssertionError):
        refused = call(
            capsys, tmp_path, bridge.CATALOG, "--report", SHA, "--experiment", 1, *extra, status=2
        )
        assert refused["error"]["code"] in {"INVALID_REQUEST", "INVALID_ARGUMENTS"}
    assert not list(tmp_path.iterdir())


def test_replaced_snapshot_and_corrupt_pair_never_published_or_repaired(tmp_path, capsys):
    saved = _snapshot(dict(history=[dict(step=0, loss=0.5)]))
    query = _args(saved[0], loss="train")
    preview, files = report_series.convert(*saved, query)
    command = [
        bridge.CATALOG,
        "--report",
        query["report"],
        "--experiment",
        1,
        "--axis",
        "step",
        "--column",
        "loss=train",
        "--expect",
        preview["digest"],
    ]
    target = tmp_path / "retained"
    parent = tmp_path / "unused"
    with patch.object(reporting, "restore", side_effect=[saved, Problem("REPORT_FILE_CHANGED", 3)]):
        with patch.object(series_files, "publish", side_effect=AssertionError):
            assert (
                "REPORT_FILE_CHANGED"
                == call(capsys, parent, *command, "--output", target, status=3)["error"]["code"]
            )
    assert not parent.exists() and not target.exists()
    target.mkdir(mode=0o700)
    with patch.object(reporting, "restore", return_value=saved):
        refused = call(capsys, parent, *command, "--output", target, status=3)
        assert refused["error"]["code"] == "OUTPUT_EXISTS" and not list(target.iterdir())
        for name, data in files.items():
            out = target / name
            out.write_bytes(data)
            out.chmod(0o600)
        assert call(capsys, parent, *command, "--check", target)["verified"]
        extra = tmp_path / "out"
        os.link(target / report_series.OUTPUT, extra)
        assert (
            call(capsys, parent, *command, "--check", target, status=3)["error"]["code"]
            == bridge.CHANGED
        )
        extra.unlink()
        index = target / report_series.INDEX
        altered = b"!" + index.read_bytes()[1:]
        index.write_bytes(altered)
        assert (
            call(capsys, parent, *command, "--check", target, status=3)["error"]["code"]
            == bridge.CHANGED
        )
        assert index.read_bytes() == altered and not parent.exists()
