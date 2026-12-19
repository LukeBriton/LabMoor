"""Reports verify the original controller, export only closed fields and work offline."""

import csv
import hashlib
import io
import json
from unittest.mock import patch

import pytest
from test_research_cli import call
from test_research_control import peer as peer
from test_research_reading import begin, finish
from test_research_verification import offline_state

from labmoor import transport
from labmoor.private import Problem
from labmoor.research import control, records, reporting
from labmoor.workbench.service import Service


def result(peer, value, *, data=None, names=None):
    peer.events = []
    peer.live = True
    peer.input["argv"] = ["--label", "private-invocation", str(value)]
    outputs = ["metrics.json"]
    peer.payloads["metrics.json"] = json.dumps(
        dict(
            split="test",
            samples=4,
            accuracy=value,
            confusion=[[2, 0], [1, 1]],
            other="/home/untrusted/raw-data",
            history=[
                {"epoch": 1, "stage": "train", "loss": 1.25, "extra": "=formula()"},
                {"epoch": 2, "stage": "unknown", "loss": 0.5, "samples": "1", "step": "+cmd"},
            ],
        )
    ).encode()
    if data:
        peer.payloads["series.csv"] = data
        outputs.append("series.csv")
    peer.input["outputs"] = outputs
    run = begin(peer)
    finish(peer, run, outputs=outputs)
    if names is None or names:
        control.recover(peer.home, run, "read", peer.recovery(run), names=names or outputs)
    return dict(run=run, metric=None)


def test_installation_private_report_review_and_export(peer, capsys):
    item = result(peer, 0.75)
    home = peer.home
    app = Service(home)
    before = offline_state(home)
    original = list(peer.commands)
    with patch.object(transport, "_run", side_effect=AssertionError):
        ui = app.handle("report", dict(items=[item], confirm=None))
        args = ["report", "--run", item["run"]]
        check = call(capsys, home, *args)["report"]
        assert check == ui and check["rows"] == 3 and not check["saved"]
        assert offline_state(home) == before
        assert not (home / "research" / "reports").exists()
        with pytest.raises(Problem, match="REPORT_CHANGED"):
            app.handle("report", dict(items=[item], confirm="0" * 64))
        out = call(capsys, home, *args, "--confirm", ui["confirm"])["report"]
        assert out["saved"] and out["directory"] == "research/reports/" + ui["sha256"]
        directory = home / out["directory"]
        document = (directory / "report.json").read_bytes()
        table = (directory / "measurements.csv").read_bytes()
        assert hashlib.sha256(document).hexdigest() == ui["sha256"]
        assert hashlib.sha256(table).hexdigest() == ui["csv_sha256"]
        assert len(document) + len(table) == ui["bytes"]
        report = json.loads(document)
        assert report["csv"]["sha256"] == ui["csv_sha256"]
        assert report["schema"] == reporting.SCHEMA and report["comparison"] is None
        row = report["experiments"][0]
        assert row["run"] == item["run"] and row["execution"] == "SUCCEEDED"
        assert row["startup_verified"] and row["request"]["cpu"] == 1
        assert row["metrics"]["matrix"]["hits"] == 3 and not row["metrics"]["warnings"]
        source = row["files"][row["metrics"]["file_index"] - 1]
        assert source["verified"] and source["sha256"] == row["metrics"]["sha256"]
        remote = next(f for f in row["files"] if f["kind"] == "checkpoint")
        assert not remote["verified"] and remote["sha256"] is None and not remote["local_bytes"]
        for private in (
            "private-invocation",
            "raw-data",
            "run.py",
            "metrics.json",
            "epoch.pt",
            "formula",
            "+cmd",
            "argv",
            "fixture",
            peer.host.address,
            peer.host.user,
        ):
            assert private.encode() not in document + table
        samples = list(csv.DictReader(io.StringIO(table.decode("ascii"))))
        assert [s["section"] for s in samples] == ["history", "history", "summary"]
        assert [s["stage"] for s in samples] == ["train", "", ""]
        assert samples[1]["samples"] == "" and samples[2]["accuracy"] == "0.75"
        same = offline_state(home)
        again = Service(home).handle("report", dict(items=[item], confirm=check["confirm"]))
        assert again == out and offline_state(home) == same
    assert peer.commands == original


def test_terminal_receipt_without_verified_sources_never_falls_back_to_stdout(peer):
    peer.raw = b'{"step":3456,"loss":1.2}\n'
    item = result(peer, 0.75, names=["stdout"])
    before = reporting.prepare(peer.home, [item])
    assert before["rows"] == 0 and not before["experiments"][0]["source"]
    raw, _, csv_data = reporting.capture(peer.home, [item])
    assert not raw["experiments"][0]["metrics"] and b"3456" not in csv_data
    control.recover(
        peer.home, item["run"], "read", peer.recovery(item["run"]), names=["metrics.json"]
    )
    with pytest.raises(Problem, match="REPORT_CHANGED"):
        reporting.prepare(peer.home, [item], before["confirm"])
    assert not (peer.home / "research" / "reports").exists()


def test_multiple_metric_files_require_a_specific_review(peer, capsys):
    item = result(peer, 0.75, data=b"epoch,loss,note\n1,2,=formula()\n2,0.125,@private\n")
    with pytest.raises(Problem, match="CHOOSE_METRIC"):
        reporting.prepare(peer.home, [item])
    chosen = dict(item, metric="series.csv")
    view = call(capsys, peer.home, "report", "--run", item["run"], "--metric", "series.csv")[
        "report"
    ]
    assert (
        view["rows"] == 2
        and view["experiments"][0]["source"]
        == hashlib.sha256(peer.payloads["series.csv"]).hexdigest()
    )
    doc, _, csv_data = reporting.capture(peer.home, [chosen])
    values = doc["experiments"][0]["metrics"]
    assert values["origin"] == "last_row" and values["values"] == dict(epoch=2, loss=0.125)
    assert b"formula" not in csv_data and b"@private" not in csv_data
    assert b"summary" not in csv_data
    with pytest.raises(Problem, match="REPORT_CHANGED"):
        reporting.prepare(peer.home, [dict(item, metric="metrics.json")], view["confirm"])


def test_two_experiments_in_same_order_share_comparison_checks(peer):
    a, b = result(peer, 0.75), result(peer, 0.5)
    app = Service(peer.home)
    review = app.handle("report", dict(items=[a, b], confirm=None))
    assert review["experiments"][1]["warnings"] == ["ACCURACY_MISMATCH"]
    result_doc, _, _ = reporting.capture(peer.home, [a, b])
    summary = result_doc["comparison"]
    assert app.handle("compare", dict(items=[a, b]))["comparison"] == summary
    assert summary["warnings"] == ["REPORT_CONFLICT"]
    assert all(item["deltas"] is None for item in summary["rows"])
    with pytest.raises(Problem, match="REPORT_CHANGED"):
        app.handle("report", dict(items=[b, a], confirm=review["confirm"]))
    assert not (peer.home / "research" / "reports").exists()


def test_inputs_cannot_choose_write_locations_or_active_records(peer):
    item = dict(run=begin(peer), metric=None)
    app = Service(peer.home)
    with pytest.raises(Problem, match="REPORT_REQUIRES_TERMINAL"):
        reporting.prepare(peer.home, [item])
    for bad in (
        [],
        [item] * 2,
        [item] * 5,
        [dict(item, path="../")],
        [dict(item, metric={})],
        [dict(item, run="no")],
    ):
        with pytest.raises(Problem):
            app.handle("report", dict(items=bad, confirm=None))
    with pytest.raises(Problem):
        app.handle("report", dict(items=[item], confirm=None, directory="../"))
    assert not (peer.home / "research" / "reports").exists()


@pytest.mark.parametrize("bad", ["snapshot", "payload", "runner", "grant", "evidence"])
def test_block_changed_local_evidence_on_confirm(peer, bad):
    home = peer.home
    item = result(peer, 0.75)
    check = reporting.prepare(home, [item])
    with records.transaction(home) as db:
        plan, entry = records.load(db, item["run"])
        if bad == "snapshot":
            (home / "research" / "snapshots" / plan["snapshot"]).write_bytes(b"changed")
        elif bad == "payload":
            db.execute("UPDATE research_segments SET body=?", (b"bad",))
        elif bad == "runner":
            next((home / "research" / "archives").glob("*.pyz")).write_bytes(b"corrupt")
        elif bad == "grant":
            db.execute("DELETE FROM research_grants WHERE id=?", (entry["approval"]["grant"],))
        else:
            db.execute("UPDATE research_runs SET digest=?", ("0" * 64,))
    with pytest.raises(Problem):
        reporting.prepare(home, [item], check["confirm"])
    assert not (home / "research" / "reports").exists()


@pytest.mark.parametrize("kind", ["report.json", "measurements.csv"])
def test_no_overwrite_existing_different_file(peer, kind):
    item = result(peer, 0.75)
    check = reporting.prepare(peer.home, [item])
    folder = peer.home / "research" / "reports" / check["sha256"]
    folder.mkdir(parents=True)
    stub = folder / kind
    stub.write_bytes(b"retain")
    with pytest.raises(Problem, match="REPORT_FILE_CHANGED"):
        reporting.prepare(peer.home, [item], check["confirm"])
    assert list(folder.iterdir()) == [stub] and stub.read_bytes() == b"retain"


def test_no_truncation_without_flag_or_overflow(peer):
    data = b"epoch,loss\n" + b"".join(f"{i},0.1\n".encode() for i in range(1200))
    item = result(peer, 0.75, data=data)
    chosen = dict(item, metric="series.csv")
    check = reporting.prepare(peer.home, [chosen])
    assert check["experiments"][0]["limited"] and check["rows"] == 1024
    report, _, csv_data = reporting.capture(peer.home, [chosen])
    assert report["experiments"][0]["metrics"]["limited"]
    rows = list(csv.DictReader(io.StringIO(csv_data.decode("ascii"))))
    assert rows[0]["epoch"] == "176" and rows[-1]["epoch"] == "1199"
    with patch.object(reporting, "MAX_REPORT", 1):
        with pytest.raises(Problem, match="REPORT_LIMIT"):
            reporting.prepare(peer.home, [chosen])
