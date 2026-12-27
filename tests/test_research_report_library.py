"""The private report directory locates files. It never stands in for audit replay."""

from __future__ import annotations

import hashlib
import os
from unittest.mock import patch

import pytest
from test_research_cli import call
from test_research_control import authorize
from test_research_control import peer as peer
from test_research_historical_report import later, save
from test_research_multicore import next_peer
from test_research_multicore import old as old
from test_research_reporting import result
from test_research_tensorboard import report
from test_research_verification import offline_state

from labmoor import transport
from labmoor.private import Problem, encode
from labmoor.research import (
    historical_report,
    onboarding,
    protocol,
    report_library,
    reporting,
)
from labmoor.workbench.service import Service

LIST = "report-list"
SHOW = "report-show"
ROWS = "report-rows"
CURVE = "report-curve"
SHA = "a" * 64
FORMAT = "research-report-library-1"


def listing(home, **options):
    return report_library.inspect(home, LIST, options)


def test_empty_is_distinct_from_missing_without_initializing(tmp_path, capsys):
    home = tmp_path / "root & 报告 1"
    with pytest.raises(Problem, match="LEDGER_MISSING"):
        listing(home)
    assert not home.exists()
    onboarding.create(home)
    before = offline_state(home)
    expected = dict(format=FORMAT, items=[], total=0, skipped=0, next=None)
    assert call(capsys, home, LIST)["reports"] == expected == Service(home).handle(LIST, {})
    assert not (home / "research" / "reports").exists()
    assert offline_state(home) == before


@pytest.mark.parametrize(
    "op,args",
    [
        (LIST, {"before": SHA}),
        (LIST, {"after": None}),
        (LIST, {"after": SHA.upper()}),
        (LIST, {"after": SHA + "\n"}),
        (LIST, {"limit": False}),
        (LIST, {"limit": 13}),
        (SHOW, {}),
        (SHOW, {"report": SHA, "confirm": SHA}),
        (SHOW, {"report": "../home"}),
        (SHOW, {"report": []}),
        (SHOW, {"report": "0" * 63}),
        (ROWS, {"report": SHA, "experiment": True}),
        (ROWS, {"report": SHA, "experiment": 0}),
        (ROWS, {"report": SHA, "experiment": 5}),
        (ROWS, {"report": SHA, "experiment": 1.0}),
        (ROWS, {"report": SHA, "experiment": 1, "after": False}),
        (ROWS, {"report": SHA, "experiment": 1, "after": 1026}),
        (ROWS, {"report": SHA, "experiment": 1, "limit": 33}),
        (ROWS, {"report": SHA, "experiment": 2, "field": "f1"}),
        (CURVE, {"report": SHA, "experiment": 1, "field": "f1", "path": "private"}),
        (CURVE, {"report": SHA, "experiment": 1, "field": "a" * 65}),
        (CURVE, {"report": SHA, "experiment": 1, "field": []}),
        (CURVE, {"report": SHA, "experiment": 1}),
    ],
)
def test_reject_undeclared_requests_before_any_lookup(tmp_path, op, args):
    with patch.object(reporting, "restore", side_effect=AssertionError):
        with pytest.raises(Problem, match="INVALID_REQUEST"):
            Service(tmp_path).handle(op, args)
    assert not list(tmp_path.iterdir())


def test_repeated_digest_and_selectors_fail_locally(tmp_path, capsys):
    with patch.object(reporting, "restore", side_effect=AssertionError):
        for params in [
            [LIST, "--after", SHA, "--after", SHA],
            [SHOW, "--report", SHA, "--report", "0" * 64],
            [ROWS, "--report", SHA, "--experiment", 1, "--experiment", 2],
            [CURVE, "--report", SHA, "--experiment", 1, "--field", "loss", "--field", "accuracy"],
        ]:
            assert not call(capsys, tmp_path, *params, status=2)["ok"]


def test_unavailable_index_mixed_with_real_files_and_hash_pagination(peer, capsys, monkeypatch):
    home = peer.home
    item = result(peer, 0.75)
    key, path = report(peer, [item])
    root = path.parent
    for name in ("private-file", "A" * 64, "b" * 63):
        (root / name).mkdir()
    (root / ("0" * 64)).mkdir()
    (root / ("f" * 64)).write_bytes(b"private-file")
    state = offline_state(home)
    request = Service(home).handle
    with (
        patch.object(reporting, "restore", side_effect=AssertionError),
        patch.object(transport, "_run", side_effect=AssertionError),
    ):
        first = request(LIST, {"limit": 1})
        assert first["total"] == 3 and first["skipped"] == 3 and first["next"] == "0" * 64
        assert first["items"] == [
            dict(sha256="0" * 64, state="UNAVAILABLE", schema=None, rows=None, experiments=[])
        ]
        page = call(capsys, home, LIST, "--after", first["next"], "--limit", 1)["reports"]
        assert page["next"] == key and page["items"][0]["state"] == "FILES_ONLY"
        entry = page["items"][0]
        assert entry["experiments"][0]["run"] == item["run"]
        assert entry["rows"] == 3 and entry["schema"] == reporting.SCHEMA
        last = listing(home, after=key, limit=1)
        assert last["next"] is None and last["items"][0]["state"] == "UNAVAILABLE"
        assert not listing(home, after="f" * 64)["items"]
        for hidden in (b"private-file", b"metrics.json", b"accuracy", b"private-invocation"):
            assert hidden not in encode(listing(home))
    assert state == offline_state(home)
    monkeypatch.setattr(report_library, "INDEX_LIMIT", 6)
    assert listing(home)["total"] == 3
    monkeypatch.setattr(report_library, "INDEX_LIMIT", 5)
    with pytest.raises(Problem, match="REPORT_INDEX_LIMIT"):
        listing(home)
    assert request(SHOW, dict(report=key))["verified"]


def test_index_detects_changed_directory_in_one_request(peer, monkeypatch):
    key, path = report(peer, [result(peer, 0.75)])
    entry = report_library._entry
    original = path.parent.stat().st_mtime_ns

    def changed(folder, sha):
        value = entry(folder, sha)
        # Advance only this temporary directory's mtime, even on coarse file systems.
        os.utime(folder, ns=(original, original + 5_000_000_000))
        return value

    monkeypatch.setattr(report_library, "_entry", changed)
    with pytest.raises(Problem, match="REPORT_INDEX_UNAVAILABLE"):
        listing(peer.home)
    assert report_library.inspect(peer.home, SHOW, {"report": key})["verified"]


@pytest.mark.parametrize("target", ["document", "csv", "folder"])
def test_links_never_become_an_open_report(peer, target):
    key, path = report(peer, [result(peer, 0.75)])
    root = path.parent
    if target == "folder":
        try:
            (root / SHA).symlink_to(path, target_is_directory=True)
        except (OSError, NotImplementedError):
            pytest.skip("Directory symlinks unavailable")
        key = SHA
    else:
        src = path / (reporting.CSV_NAME if target == "csv" else reporting.JSON_NAME)
        (root / "private-link").hardlink_to(src)
    bad = next(r for r in listing(peer.home)["items"] if r["sha256"] == key)
    assert bad["state"] == "UNAVAILABLE" and not bad["experiments"]
    with pytest.raises(Problem, match="UNSAFE_PATH|REPORT_FILE_CHANGED"):
        report_library.inspect(peer.home, SHOW, {"report": key})


@pytest.mark.parametrize(
    "fault",
    [
        "size",
        "malformed",
        "nonterminal",
        "wrong-time",
        "bad-csv-name",
        "rows-boolean",
        "oversized",
        "wrong-key",
    ],
)
def test_damaged_header_cannot_leak_private_content_or_mislead_directory(peer, fault):
    item = result(peer, 0.75)
    original, _, table = reporting.capture(peer.home, [item])
    if fault == "nonterminal":
        original["experiments"][0]["execution"] = "HIDDEN_FIELD"
    if fault == "wrong-time":
        original["experiments"][0]["finished_at"] = "HIDDEN_FIELD"
    if fault == "bad-csv-name":
        original["csv"]["file"] = "../HIDDEN_FIELD"
    if fault == "rows-boolean":
        original["csv"]["rows"] = True
    if fault == "size":
        original["csv"]["bytes"] += 1
    if fault == "oversized":
        original["extra"] = "z" * report_library.DOCUMENT_LIMIT
    raw = encode(original) + b"\n"
    if fault == "malformed":
        raw = b'{"invalid":"HIDDEN_FIELD"'
    key = hashlib.sha256(raw).hexdigest() if fault != "wrong-key" else SHA
    reporting.publish(peer.home, key, raw, table)
    assert listing(peer.home)["items"] == [
        dict(sha256=key, state="UNAVAILABLE", schema=None, rows=None, experiments=[])
    ]


def test_no_latest_data_substitution_and_every_view_replays_its_sources(peer, capsys):
    home = peer.home
    first, second = result(peer, 0.75), result(peer, 0.25, names=[])
    key, folder = report(peer, [first, second])
    later(peer, second["run"], "metrics.json")
    current, _ = report(peer, [first, second])
    assert current != key
    before = offline_state(home)
    service = Service(home)
    attempts = list(peer.commands)
    with (
        patch.object(transport, "_run", side_effect=AssertionError),
        patch.object(reporting, "restore", wraps=reporting.restore) as replay,
    ):
        assert {r["sha256"] for r in listing(home)["items"]} == {key, current}
        assert replay.call_count == 0
        header = call(capsys, home, SHOW, "--report", key)["report"]
        assert header["legacy"] and header["verified"]
        assert header["experiments"][1]["metrics"] is None and not header["comparison"]
        assert header["csv"]["rows"] == 3 and header["format"] == FORMAT
        assert service.handle(SHOW, {"report": key}) == header
        current_view = service.handle(SHOW, {"report": current})
        assert not current_view["legacy"] and current_view["comparison"]
        assert current_view["csv"]["rows"] == 6
        missing = dict(report=key, experiment=2)
        assert service.handle(ROWS, missing)["total"] == 0
        with pytest.raises(Problem, match="REPORT_NO_DATA"):
            service.handle(CURVE, dict(missing, field="loss"))
        assert replay.call_count == 5
        detail = dict(report=key, experiment=1)
        curve = call(capsys, home, CURVE, "--report", key, "--experiment", 1, "--field", "loss")[
            "curve"
        ]
        assert curve["values"] == [1.25, 0.5] and curve["n"] == curve["total"] == 2
        page = service.handle(ROWS, dict(detail, limit=1))
        assert page["next"] == 1 and page["total"] == 3
        table = (folder / reporting.CSV_NAME).read_bytes()
        tail = call(capsys, home, ROWS, "--report", key, "--experiment", 1, "--after", 1)["rows"]
        assert not tail["next"] and [r["section"] for r in tail["items"]] == ["history", "summary"]
        for line, row in enumerate(page["items"] + tail["items"], 2):
            start = row["offset"]
            raw = table[start : start + row["length"]]
            assert row["line"] == line and raw == table.splitlines(keepends=True)[line - 1]
            assert raw.endswith(b"\r\n") and row["sha256"] == hashlib.sha256(raw).hexdigest()
        assert replay.call_count == 8
        for bad in (b"private-invocation", b"untrusted", b"metrics.json", b"formula"):
            assert bad not in encode([header, tail, page, current_view, curve])
        assert offline_state(home) == before and peer.commands == attempts
        altered = table.replace(b"1.25", b"1.26")
        assert table != altered
        (folder / reporting.CSV_NAME).write_bytes(altered)
        assert all(r["state"] == "FILES_ONLY" for r in listing(home)["items"])
        for op, args in (
            (SHOW, dict(report=key)),
            (ROWS, detail),
            (CURVE, dict(detail, field="loss")),
        ):
            with pytest.raises(Problem, match="REPORT_FILE_CHANGED"):
                service.handle(op, args)
        assert (folder / reporting.CSV_NAME).read_bytes() == altered


def test_mixed_runner_report_remains_bound_to_its_own_experiments(old):
    a = result(old, 0.75)
    newer = next_peer(old)
    newer.install_grant = authorize(
        old.home, old.host, ["install", "hello"], protocol.h("install", newer.plan)
    )
    with patch.object(transport, "_run", side_effect=newer.receive):
        newer.setup()
        b = result(newer, 0.5, names=[])
        key, _ = report(old, [a, b])
        later(newer, b["run"], "metrics.json")
    response = Service(old.home).handle(SHOW, dict(report=key))
    assert response["legacy"] and response["schema"] == reporting.MIXED_SCHEMA
    assert [r["runner_version"] for r in response["experiments"]] == [
        "research-3.1",
        "research-3.2",
    ]
    assert response["experiments"][1]["metrics"] is None


def test_unprovable_historical_prefix_never_becomes_a_result(peer):
    item = result(peer, 0.75, names=["metrics.json", "stdout", "stderr"])
    saved, _, table = reporting.capture(peer.home, [item])
    saved["experiments"][0]["files"][0].update(verified=False, local_bytes=0)
    key = save(peer.home, saved, table)
    assert listing(peer.home)["items"][0]["state"] == "FILES_ONLY"
    with pytest.raises(Problem, match=historical_report.UNAVAILABLE):
        Service(peer.home).handle(SHOW, {"report": key})


def test_projection_quota_applies_to_directory_and_verified_view(peer, monkeypatch):
    key, _ = report(peer, [result(peer, 0.75)])
    monkeypatch.setattr(report_library, "RESPONSE_LIMIT", 1)
    for action, args in ((LIST, {}), (SHOW, {"report": key})):
        with pytest.raises(Problem, match="REPORT_LIMIT"):
            report_library.inspect(peer.home, action, args)
