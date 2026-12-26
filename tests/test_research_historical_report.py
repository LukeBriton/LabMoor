"""Original terminal reports survive additional reads without adopting newer content."""

from copy import copy
from datetime import UTC, datetime, timedelta
from unittest.mock import patch

import pytest
from test_research_cli import call
from test_research_control import authorize
from test_research_control import peer as peer
from test_research_multicore import next_peer
from test_research_multicore import old as old
from test_research_reading import begin, finish
from test_research_reporting import result
from test_research_tensorboard import fixture_path, report
from test_research_verification import offline_state

from labmoor import transport
from labmoor.execution import codec, ledger
from labmoor.private import Problem, decode, encode
from labmoor.research import control, eventfiles, evidence, historical_report, records, reporting
from labmoor.research import protocol as wire
from labmoor.snapshot import policy
from labmoor.workbench.service import Service


def later(peer, run, *names):
    """Distinguish a supplementary read from the previous UTC-second snapshot."""
    grant = peer.recovery(run)
    when = (datetime.now(UTC) + timedelta(seconds=8)).isoformat(timespec="seconds")
    with (
        patch.object(codec, "now", return_value=when),
        patch.object(ledger, "now", return_value=when),
        patch.object(evidence, "now", return_value=when),
    ):
        control.recover(peer.home, run, "read", grant, names=list(names))


def save(home, document, table):
    raw = encode(document) + b"\n"
    key = policy.hash_bytes(raw)
    reporting.publish(home, key, raw, table)
    return key


def test_original_export_survives_more_logs_and_live_approval_remains_stale(peer, capsys):
    home = peer.home
    item = result(peer, 0.75)
    pending = reporting.prepare(home, [item])
    key, folder = report(peer, [item])
    expected = reporting.restore(home, key)
    before = eventfiles.prepare(home, key)
    later(peer, item["run"], "stdout", "stderr")
    calls = list(peer.commands)
    baseline = offline_state(home)
    with patch.object(transport, "_run", side_effect=AssertionError):
        assert reporting.prepare(home, [item])["sha256"] != key
        with pytest.raises(Problem, match="REPORT_CHANGED"):
            reporting.prepare(home, [item], pending["confirm"])
        assert reporting.restore(home, key) == expected
        assert Service(home).handle("tensorboard", dict(report=key, confirm=None)) == before
        assert call(capsys, home, "tensorboard", "--report", key)["tensorboard"] == before
        assert offline_state(home) == baseline
        result_dir = eventfiles.prepare(home, key, before["confirm"])
        assert result_dir["saved"] and result_dir["files"] == 1
        assert result_dir["index_sha256"] == before["index_sha256"]
        event = before["experiments"][0]
        original = fixture_path(folder / "tensorboard" / event["file"]).read_bytes()
        assert policy.hash_bytes(original) == event["sha256"]
        assert eventfiles.prepare(home, key, before["confirm"]) == result_dir
    assert peer.commands == calls
    assert (folder / reporting.JSON_NAME).read_bytes() == encode(expected[0]) + b"\n"
    assert (folder / reporting.CSV_NAME).read_bytes() == expected[1]


def test_second_run_does_not_gain_later_accuracy_or_a_comparison(peer):
    home = peer.home
    a, b = result(peer, 0.75), result(peer, 0.5, names=[])
    key, base = report(peer, [a, b])
    expected = eventfiles.prepare(home, key)
    later(peer, b["run"], "metrics.json")
    current, _, _ = reporting.capture(home, [a, b])
    assert current["comparison"] and current["experiments"][1]["metrics"]
    historical, table = reporting.restore(home, key)
    assert historical["comparison"] is None and historical["experiments"][1]["metrics"] is None
    assert historical["csv"]["rows"] == 3 and table == (base / "measurements.csv").read_bytes()
    assert eventfiles.prepare(home, key) == expected
    assert expected["files"] == 1 and expected["experiments"][1]["skipped"] == "NO_HISTORY"


@pytest.mark.parametrize("chosen", [None, "series.csv"])
def test_original_metric_ordinal_survives_additional_sources(peer, chosen):
    names = [] if chosen is None else [chosen]
    item = result(peer, 0.75, data=b"epoch,loss\n1,2\n2,1.5\n", names=names)
    key, _ = report(peer, [item])
    before = eventfiles.prepare(peer.home, key)
    later(peer, item["run"], *(["metrics.json"] if chosen else ["metrics.json", "series.csv"]))
    with pytest.raises(Problem, match="CHOOSE_METRIC"):
        reporting.prepare(peer.home, [item])
    assert before == eventfiles.prepare(peer.home, key)
    original, _ = reporting.restore(peer.home, key)
    metric = original["experiments"][0]["metrics"]
    if chosen is None:
        assert not metric and not before["files"]
        with pytest.raises(Problem, match="NO_SCALARS"):
            eventfiles.prepare(peer.home, key, before["confirm"])
    else:
        assert metric["sha256"] == policy.hash_bytes(peer.payloads[chosen])
        assert before["files"] == 1


def test_verified_empty_is_distinct_from_unread(peer):
    peer.payloads["stdout"] = b""
    item = result(peer, 0.75)
    key, _ = report(peer, [item])
    later(peer, item["run"], "stdout")
    saved = reporting.restore(peer.home, key)[0]["experiments"][0]["files"][0]
    current = reporting.capture(peer.home, [item])[0]["experiments"][0]["files"][0]
    assert not saved["verified"] and current == dict(saved, local_bytes=0, verified=True)


@pytest.mark.parametrize("size", [0, 32, wire.CHUNK])
def test_previous_live_prefix_never_becomes_a_metric(peer, size):
    peer.raw = b'{"epoch":1,"loss":9.25}\n'.ljust(size)[:size]
    peer.payloads["metrics.json"] = b'{"history":[{"epoch":1,"loss":0.25}]}'
    run = begin(peer)
    control.recover(peer.home, run, "read", peer.recovery(run), names=["stdout"])
    length = len(peer.raw)
    peer.raw += b'{"epoch":2,"loss":6.25}\n'
    finish(peer, run)
    key, _ = report(peer, [dict(run=run, metric=None)])
    later(peer, run, "stdout", "metrics.json")
    history, table = reporting.restore(peer.home, key)
    original = history["experiments"][0]
    assert original["files"][0]["local_bytes"] == length
    assert not original["files"][0]["verified"] and not original["metrics"]
    assert b"loss" not in table and not eventfiles.prepare(peer.home, key)["files"]


def test_timestamp_boundary_between_receipt_and_audit(peer):
    item = result(peer, 0.75, names=[])
    run = item["run"]
    before = datetime.now(UTC).replace(microsecond=0)
    after = (before + timedelta(seconds=1)).isoformat()
    timestamp = before.isoformat()
    grant = peer.recovery(run)
    audit = ledger.audit

    def crossing(db, subject, op, outcome):
        with patch.object(ledger, "now", return_value=after if subject == run else timestamp):
            audit(db, subject, op, outcome)

    with (
        patch.object(ledger, "audit", side_effect=crossing),
        patch.object(codec, "now", return_value=after),
        patch.object(evidence, "now", return_value=timestamp),
    ):
        control.recover(peer.home, run, "read", grant, names=["metrics.json"])
    key, _ = report(peer, [item])
    before_view = eventfiles.prepare(peer.home, key)
    later(peer, run, "stdout")
    assert eventfiles.prepare(peer.home, key) == before_view


def test_compatible_runs_with_an_interleaved_status_update(peer):
    a = result(peer, 0.75)
    first = copy(peer)
    first.payloads = dict(peer.payloads)
    b = result(peer, 0.5)
    key, _ = report(peer, [a, b])
    before = reporting.restore(peer.home, key)
    later(peer, b["run"], "stdout")
    with patch.object(transport, "_run", side_effect=first.receive):
        control.recover(first.home, a["run"], "status", first.recovery(a["run"]))
        later(first, a["run"], "stdout")
    assert reporting.restore(peer.home, key) == before


def test_real_chunk_boundary_and_forged_interior_of_segment(peer):
    peer.payloads["stdout"] = b"a" * wire.CHUNK + b"tail"
    item = result(peer, 0.75, names=["metrics.json", "stdout"])
    key, _ = report(peer, [item])
    before, table = reporting.restore(peer.home, key)
    later(peer, item["run"], "stdout")
    assert reporting.restore(peer.home, key) == (before, table)
    prefix = before["experiments"][0]["files"][0]
    assert prefix["local_bytes"] == wire.CHUNK and not prefix["verified"]
    prefix["local_bytes"] -= 1
    altered = save(peer.home, before, table)
    with pytest.raises(Problem, match=historical_report.UNAVAILABLE):
        reporting.restore(peer.home, altered)


def test_v2_mixed_runner_report_keeps_the_original_sources(old):
    a = result(old, 0.75)
    newer = next_peer(old)
    newer.install_grant = authorize(
        old.home, old.host, ["install", "hello"], wire.h("install", newer.plan)
    )
    with patch.object(transport, "_run", side_effect=newer.receive):
        newer.setup()
        b = result(newer, 0.5, names=[])
        key, _ = report(old, [a, b])
        before = reporting.restore(old.home, key)
        later(newer, b["run"], "metrics.json")
    assert before[0]["schema"] == reporting.MIXED_SCHEMA
    assert [item["runner_version"] for item in before[0]["experiments"]] == [
        "research-3.1",
        "research-3.2",
    ]
    assert reporting.restore(old.home, key) == before


def test_rejects_a_combination_that_was_never_committed(peer):
    item = result(peer, 0.75, names=["metrics.json", "stdout", "stderr"])
    current, _, table = reporting.capture(peer.home, [item])
    # Both logs and the metric were delivered in a single, indivisible read.
    current["experiments"][0]["files"][0].update(verified=False, local_bytes=0)
    forged = save(peer.home, current, table)
    with pytest.raises(Problem, match=historical_report.UNAVAILABLE):
        eventfiles.prepare(peer.home, forged)


def test_original_rows_must_have_coexisted_in_the_ledger(peer):
    a = result(peer, 0.75)
    original = reporting.capture(peer.home, [a])[0]["experiments"][0]["files"]
    control.recover(peer.home, a["run"], "read", peer.recovery(a["run"]), names=["stdout"])
    b = result(peer, 0.5)
    document, _, table = reporting.capture(peer.home, [a, b])
    # Run B did not exist until after the only matching snapshot of Run A.
    document["experiments"][0]["files"] = original
    forged = save(peer.home, document, table)
    with pytest.raises(Problem, match=historical_report.UNAVAILABLE):
        eventfiles.prepare(peer.home, forged)


@pytest.mark.parametrize("fault", ["history", "source", "supplement", "csv", "json", "approval"])
def test_historical_restore_still_checks_all_current_evidence(peer, fault):
    home = peer.home
    item = result(peer, 0.75)
    key, folder = report(peer, [item])
    review = eventfiles.prepare(home, key)
    later(peer, item["run"], "stdout")
    with records.transaction(home) as db:
        plan, entry = records.load(db, item["run"])
        if fault == "history":
            db.execute(
                "DELETE FROM audit WHERE rowid=(SELECT rowid FROM audit WHERE subject=? "
                "AND operation='research-state' ORDER BY rowid DESC LIMIT 1 OFFSET 1)",
                (item["run"],),
            )
        elif fault == "source":
            (home / "research" / "snapshots" / plan["snapshot"]).write_bytes(b"changed")
        elif fault == "supplement":
            db.execute("UPDATE research_segments SET body=? WHERE name='stdout'", (b"bad",))
        elif fault == "csv":
            (folder / "measurements.csv").write_bytes(b"changed")
        elif fault == "json":
            data = decode((folder / "report.json").read_bytes())
            data["experiments"][0]["metrics"]["values"]["accuracy"] = 1.0
            key = save(home, data, (folder / "measurements.csv").read_bytes())
            folder = folder.parent / key
        else:
            db.execute("DELETE FROM research_grants WHERE id=?", (entry["approval"]["grant"],))
    with pytest.raises(Problem):
        reporting.restore(home, key)
    with pytest.raises(Problem):
        eventfiles.prepare(home, key, review["confirm"])
    assert not (folder / "tensorboard").exists()
