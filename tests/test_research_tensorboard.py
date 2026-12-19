"""Deterministic local scalar export from regenerated reports, without framework imports."""

import hashlib
import json
import os
import struct
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

import pytest
from test_research_cli import call
from test_research_control import Local
from test_research_control import peer as peer
from test_research_reporting import result

from labmoor import transport
from labmoor.private import Problem, encode
from labmoor.research import eventfiles, records, reporting, scalars
from labmoor.workbench.service import Service


def report(peer, items):
    review = reporting.prepare(peer.home, items)
    saved = reporting.prepare(peer.home, items, review["confirm"])
    return saved["sha256"], peer.home / saved["directory"]


def fixture_path(path):
    """Allow independent fixture reads and writes past MAX_PATH on Windows."""
    if os.name != "nt":
        return path
    assert path.is_absolute() and len(path.drive) == 2
    return Path("\\\\?\\" + str(path))


def frames(data):
    records = []
    while data:
        (size,) = struct.unpack("<Q", data[:8])
        body = data[12 : 12 + size]
        assert data[: 16 + size] == scalars.frame(body)
        records.append(body)
        data = data[16 + size :]
    return records


def test_known_crc_and_simple_value_wire_encoding():
    assert scalars.crc32c(b"") == 0 and scalars.crc32c(b"123456789") == 0xE3069283
    rows = [dict(step=1, loss=0.25, other=44), dict(step=128, loss=-0.5)]
    meta, raw = scalars.file(rows, 0.0)
    start, first, second = frames(raw)
    prefix = b"\x09" + b"\0" * 8
    assert start == prefix + b"\x1a\x0dbrain.Event:2"
    tag = b"\x2a\x12\x0a\x10\x0a\x09step/loss\x15"
    assert first == prefix + b"\x10\x01" + tag + struct.pack("<f", 0.25)
    assert second == prefix + b"\x10\x80\x01" + tag + struct.pack("<f", -0.5)
    assert meta["tags"] == ["step/loss"] and meta["scalars"] == meta["events"] == 2
    assert scalars.file(rows, 0.0) == (meta, raw)


@pytest.mark.parametrize(
    ("rows", "reason"),
    [
        ([], "NO_HISTORY"),
        ([{"loss": 0.1}], "AXIS_UNAVAILABLE"),
        ([dict(step=i, loss=0.1) for i in (1, 1)], "AXIS_UNAVAILABLE"),
        ([dict(step=i, loss=0.1) for i in (1, 0)], "AXIS_UNAVAILABLE"),
        ([dict(step=1, loss=0.1), dict(epoch=2, loss=0.1)], "AXIS_UNAVAILABLE"),
        ([dict(epoch=1.2, loss=0.1)], "AXIS_UNAVAILABLE"),
        ([dict(epoch=-1, loss=0.1)], "AXIS_UNAVAILABLE"),
        ([dict(iteration=True, loss=0.1)], "AXIS_UNAVAILABLE"),
        ([dict(step=0, seed=12, unknown=3, loss="+formula")], "NO_SCALARS"),
    ],
)
def test_no_invented_steps_and_no_output_for_empty_series(rows, reason):
    meta, data = scalars.file(rows, 1234.5)
    assert not data and meta["skipped"] == reason
    assert not meta["tags"] and not meta["scalars"] and not meta["events"]


def test_axis_choice_segments_and_numeric_boundaries():
    rows = [
        dict(stage="train", step=1, epoch=1, loss=0.75, private="hidden", split="unused"),
        dict(stage="validation", step=1, epoch=2, loss=0.5, accuracy=0.75),
    ]
    meta, raw = scalars.file(rows, 1000)
    assert meta["axis"] == "epoch"
    assert meta["tags"] == [
        "epoch/stage_train/loss",
        "epoch/stage_validation/accuracy",
        "epoch/stage_validation/loss",
    ]
    assert b"hidden" not in raw and b"unused" not in raw
    with pytest.raises(Problem, match="SCALAR_UNDERFLOW"):
        scalars.file([dict(step=1, loss=1e-100)], 1000)
    with pytest.raises(Problem, match="REPORT_LIMIT"):
        scalars.file([dict(step=1)] * 1025, 1000)


def test_cli_and_workbench_preview_same_saved_report_without_ssh(peer, capsys):
    items = [result(peer, 0.75), result(peer, 0.5)]
    key, base = report(peer, items)
    app = Service(peer.home)
    args = ["tensorboard", "--report", key]
    before = list(peer.commands)
    with patch.object(transport, "_run", side_effect=AssertionError):
        ui = app.handle("tensorboard", dict(report=key, confirm=None))
        assert ui == call(capsys, peer.home, *args)["tensorboard"]
        assert ui["files"] == 2 and ui["precision"] == "float32"
        assert ui["wall_time"] == "finished_at" and ui["experiments"][0]["axis"] == "epoch"
        assert ui["experiments"][1]["warnings"] == ["ACCURACY_MISMATCH"]
        assert not (base / "tensorboard").exists() and not ui["saved"]
        with pytest.raises(Problem, match="REPORT_CHANGED"):
            app.handle("tensorboard", dict(report=key, confirm="0" * 64))
        assert not (base / "tensorboard").exists()
        out = call(capsys, peer.home, *args, "--confirm", ui["confirm"])["tensorboard"]
        assert out["saved"] and out["files"] == 2
        assert app.handle("tensorboard", dict(report=key, confirm=ui["confirm"])) == out
        target = peer.home / out["directory"]
        assert target == base / "tensorboard"
        target = fixture_path(target)
        manifest = (target / "index.json").read_bytes()
        assert hashlib.sha256(manifest).hexdigest() == ui["index_sha256"]
        assert json.loads(manifest)["report_sha256"] == key
        for index, record in enumerate(ui["experiments"], 1):
            path = target / record["file"]
            assert path.parent.name == f"experiment-{index:02d}"
            assert path.name.startswith("events.out.tfevents.") and path.name.endswith(".labmoor")
            data = path.read_bytes()
            assert len(data) == record["bytes"] and len(frames(data)) == 3
            assert hashlib.sha256(data).hexdigest() == record["sha256"]
            for protected in [
                "private-invocation",
                peer.host.address,
                peer.host.user,
                "metrics.json",
            ]:
                assert protected.encode() not in manifest + data
    assert peer.commands == before


@pytest.mark.skipif(os.name != "nt", reason="Windows directory and file path limits")
def test_deep_unicode_controller_preserves_event_paths_and_hashes(tmp_path):
    # Keep the report readable by its ordinary name, but exceed both output limits.
    workspace = tmp_path / ("深" * max(1, 138 - len(str(tmp_path))))
    workspace.mkdir()
    fixture = Local(workspace)
    with patch.object(transport, "_run", side_effect=fixture.receive):
        fixture.setup()
        key, base = report(fixture, [result(fixture, 0.75)])
    with patch.object(transport, "_run", side_effect=AssertionError):
        review = eventfiles.prepare(fixture.home, key)
        record = review["experiments"][0]
        seconds = int(datetime.fromisoformat(record["finished_at"]).timestamp())
        name = f"experiment-01/events.out.tfevents.{seconds}.labmoor"
        assert record["file"] == name
        root = base / "tensorboard"
        assert len(str((root / name).parent)) >= 248 and len(str(root / name)) >= 260
        assert not fixture_path(root).exists()
        out = eventfiles.prepare(fixture.home, key, review["confirm"])
        assert out == dict(review, saved=True, directory=f"research/reports/{key}/tensorboard")
        manifest = fixture_path(root / "index.json").read_bytes()
        assert hashlib.sha256(manifest).hexdigest() == review["index_sha256"]
        event = fixture_path(root / name)
        assert hashlib.sha256(event.read_bytes()).hexdigest() == record["sha256"]
        assert eventfiles.prepare(fixture.home, key, review["confirm"]) == out
        event.write_bytes(b"retain")
        with pytest.raises(Problem, match="EVENT_CONFLICT"):
            eventfiles.prepare(fixture.home, key, review["confirm"])
        assert event.read_bytes() == b"retain"


@pytest.mark.skipif(os.name != "nt", reason="Windows drive and directory identities")
def test_deep_publication_requires_same_local_parent(tmp_path):
    # Each non-BMP character occupies two UTF-16 units in the Win32 path.
    parent = tmp_path / ("🧪" * max(1, (200 - len(str(tmp_path))) // 2))
    parent.mkdir()
    root = parent / "tensorboard"
    files = {"experiment-01/events.out.tfevents.1700000000.labmoor": b"fixture"}
    with patch("ctypes.WinDLL") as kernel:
        kernel.return_value.GetDriveTypeW.return_value = 4  # DRIVE_REMOTE
        with pytest.raises(Problem, match="NONLOCAL_PATH"):
            eventfiles.publish(root, files, b"{}")
    with patch.object(os.path, "samestat", return_value=False):
        with pytest.raises(Problem, match="UNSAFE_PATH"):
            eventfiles.publish(root, files, b"{}")
    assert not root.exists()


@pytest.mark.parametrize("home", [r"\\host.invalid\share\root", r"\\?\C:\root", r"\\.\C:\root"])
def test_unc_and_device_inputs_rejected_before_report_access(home):
    with patch.object(reporting, "restore", side_effect=AssertionError):
        with pytest.raises(Problem, match="NONLOCAL_PATH"):
            eventfiles.prepare(Path(home), "0" * 64)


def test_missing_or_nonmonotonic_series_remain_explicitly_skipped(peer):
    bad = result(peer, 0.75, data=b"step,loss\n5,0.1\n3,0.2\n")
    bad["metric"] = "series.csv"
    key, base = report(peer, [bad])
    check = eventfiles.prepare(peer.home, key)
    assert not check["files"] and check["experiments"][0]["skipped"] == "AXIS_UNAVAILABLE"
    with pytest.raises(Problem, match="NO_SCALARS"):
        eventfiles.prepare(peer.home, key, check["confirm"])
    assert not (base / "tensorboard").exists()
    good = result(peer, 0.75)
    pair, base = report(peer, [bad, good])
    plan = eventfiles.prepare(peer.home, pair)
    out = eventfiles.prepare(peer.home, pair, plan["confirm"])
    assert out["files"] == 1 and out["experiments"][0]["file"] is None
    base = fixture_path(base)
    assert not (base / "tensorboard" / "experiment-01").exists()
    assert (base / "tensorboard" / "experiment-02").is_dir()


@pytest.mark.parametrize(
    "fault", ["csv", "document", "source", "changed", "foreign", "index", "symlink"]
)
def test_derivation_conflicts_never_replace_private_files(peer, fault, tmp_path):
    key, base = report(peer, [result(peer, 0.75)])
    review = eventfiles.prepare(peer.home, key)
    dest = fixture_path(base / "tensorboard")
    if fault == "csv":
        path = base / "measurements.csv"
    elif fault == "document":
        path = base / "report.json"
    elif fault == "source":
        with records.transaction(peer.home) as db:
            db.execute("UPDATE research_segments SET body=?", (b"changed",))
        path = base / "preserve"
    elif fault == "symlink":
        if os.name == "nt":
            pytest.skip("unprivileged symlink")
        target = tmp_path / "outside"
        target.mkdir()
        dest.symlink_to(target, target_is_directory=True)
        path = target / "keep"
    else:
        name = {
            "foreign": "events.out.tfevents.0.other",
            "index": "index.json",
            "changed": review["experiments"][0]["file"],
        }[fault]
        path = dest / name
        path.parent.mkdir(parents=True)
    path.write_bytes(b"retain")
    with pytest.raises(Problem):
        eventfiles.prepare(peer.home, key, review["confirm"])
    assert path.read_bytes() == b"retain"
    if fault == "symlink":
        assert list(path.parent.iterdir()) == [path]
    elif fault not in ("changed", "foreign", "index"):
        assert not dest.exists()


def test_cannot_import_self_declared_document_or_choose_paths(peer):
    key, base = report(peer, [result(peer, 0.75)])
    doc = json.loads((base / "report.json").read_bytes())
    doc["experiments"][0]["metrics"]["values"]["accuracy"] = 1.0
    changed = encode(doc) + b"\n"
    altered = hashlib.sha256(changed).hexdigest()
    new = base.parent / altered
    new.mkdir()
    (new / "report.json").write_bytes(changed)
    (new / "measurements.csv").write_bytes((base / "measurements.csv").read_bytes())
    with pytest.raises(Problem, match="REPORT_CHANGED"):
        eventfiles.prepare(peer.home, altered)
    assert not (new / "tensorboard").exists()
    for fields in [
        dict(report=key, confirm=None, output="/tmp"),
        dict(report="../" + key, confirm=None),
        dict(report=key, confirm=""),
        dict(report={}, confirm=None),
    ]:
        with pytest.raises(Problem):
            Service(peer.home).handle("tensorboard", fields)
