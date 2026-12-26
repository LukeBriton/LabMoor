"""New comparisons bind the audited registrations. Old comparisons keep their bytes."""

from copy import deepcopy
from unittest.mock import patch

import pytest
from test_research_control import authorize
from test_research_control import peer as peer
from test_research_historical_report import later, save
from test_research_multicore import next_peer
from test_research_multicore import old as old
from test_research_reporting import result
from test_research_tensorboard import report
from test_research_worker import SAMPLE

from labmoor import transport
from labmoor.private import Problem, digest, encode
from labmoor.research import comparison, eventfiles, project_scope, records, reporting, workspace
from labmoor.research import protocol as wire


def moved(peer):
    other = peer.home.parent / "新来源"
    other.mkdir()
    (other / "run.py").write_bytes(SAMPLE)
    workspace.register(peer.home, "example", other, ["run.py"])


def binding(experiments, scopes):
    pairs = [[row["plan"], scope] for row, scope in zip(experiments, scopes, strict=True)]
    return digest(["report-comparison-v1", pairs])


def test_comparison_binds_historical_scopes_without_serializing_them(peer):
    home = peer.home
    items = [result(peer, 0.75), result(peer, 0.75)]
    moved(peer)
    with patch.object(transport, "_run", side_effect=AssertionError):
        expected = comparison.select(home, items)
        scopes = [item["project_scope"] for item in expected["experiments"]]
        assert scopes[0] and scopes[0] == scopes[1]
        doc, raw, table = reporting.capture(home, items)
        assert doc["schema"] == "labmoor-research-report-v3"
        assert doc["comparison"] == expected["comparison"] and not doc["comparison"]["warnings"]
        assert doc["comparison_sha256"] == binding(doc["experiments"], scopes)
        assert "runner_version" not in doc and "runner_sha256" not in doc
        assert all(row["runner_version"] == wire.VERSION for row in doc["experiments"])
        reverse = reporting.capture(home, items[::-1])[0]
        assert reverse["comparison_sha256"] != doc["comparison_sha256"]
        for word in ("project_scope", scopes[0], "新来源", "example", "private-invocation"):
            assert word.encode() not in raw + table
        key, _ = report(peer, items)
        assert reporting.restore(home, key) == (doc, table)
        assert eventfiles.prepare(home, key)["files"] == 2


@pytest.mark.parametrize("audit", ["missing", "different"])
def test_changing_scope_invalidates_approval_restore_and_event_output(peer, audit):
    home = peer.home
    items = [result(peer, 0.75), result(peer, 0.75)]
    previous = reporting.prepare(home, items)
    key, root = report(peer, items)
    old = reporting.restore(home, key)[0]
    preview = eventfiles.prepare(home, key)
    with records.transaction(home) as db:
        where = " WHERE operation='research-projects' AND subject='example'"
        if audit == "missing":
            db.execute("DELETE FROM audit" + where)
        else:
            db.execute("UPDATE audit SET outcome=?" + where, (digest("replaced"),))
    with patch.object(transport, "_run", side_effect=AssertionError):
        current, _, _ = reporting.capture(home, items)
        assert current["comparison_sha256"] != old["comparison_sha256"]
        if audit == "missing":
            assert current["comparison_sha256"] == binding(current["experiments"], [None, None])
            assert current["comparison"]["warnings"] == ["REGISTRATION_UNKNOWN"]
            assert all(row["deltas"] is None for row in current["comparison"]["rows"])
        else:
            # Even if both runs still align, the evidence underlying the comparison changed.
            assert current["comparison"] == old["comparison"]
        with pytest.raises(Problem, match="REPORT_CHANGED"):
            reporting.prepare(home, items, previous["confirm"])
        with pytest.raises(Problem, match="REPORT_CHANGED"):
            reporting.restore(home, key)
        with pytest.raises(Problem, match="REPORT_CHANGED"):
            eventfiles.prepare(home, key, preview["confirm"])
        assert not (root / "tensorboard").exists()
        new_key, _ = report(peer, items)
        assert new_key != key and reporting.restore(home, new_key)[0] == current


def former_format(doc, *, mixed):
    """Express the fixed two-identical-results fixture as dev6 would have saved it."""
    previous = deepcopy(doc)
    del previous["comparison_sha256"]
    previous["schema"] = "labmoor-research-report-v2" if mixed else "labmoor-research-report-v1"
    if not mixed:
        for name in ("runner_version", "runner_sha256"):
            first, second = [row.pop(name) for row in previous["experiments"]]
            assert first == second
            previous[name] = first
    previous["comparison"]["warnings"] = []
    for row in previous["comparison"]["rows"]:
        if row["score"]:
            assert row["same"] and row["units_known"]
            row["deltas"] = [0.0, 0.0]
    return previous


@pytest.mark.parametrize("mixed", [False, True])
def test_registration_change_distinguishes_v3_from_immutable_v1_and_v2(old, mixed):
    home = old.home
    first = result(old, 0.75)
    moved(old)
    second = next_peer(old) if mixed else old
    if mixed:
        second.install_grant = authorize(
            home, old.host, ["install", "hello"], wire.h("install", second.plan)
        )
    with patch.object(transport, "_run", side_effect=second.receive):
        if mixed:
            second.setup()
        items = [first, result(second, 0.75)]
        key, _ = report(old, items)
        current, table = reporting.restore(home, key)
        assert current["schema"] == "labmoor-research-report-v3"
        assert [r["runner_version"] for r in current["experiments"]] == [
            "research-3.1",
            "research-3.2" if mixed else "research-3.1",
        ]
        check = current["comparison"]
        assert check == comparison.select(home, items)["comparison"]
        assert check["snapshots_match"] and check["warnings"] == ["DIFFERENT_REGISTRATION"]
        assert all(row["deltas"] is None for row in check["rows"])
        previous = former_format(current, mixed=mixed)
        prior = save(home, previous, table)
        original = eventfiles.prepare(home, prior)
        later(second, items[1]["run"], "stdout")

    with patch.object(transport, "_run", side_effect=AssertionError):
        assert reporting.restore(home, key) == (current, table)
        with patch.object(project_scope, "historical", side_effect=AssertionError):
            assert reporting.restore(home, prior) == (previous, table)
            assert eventfiles.prepare(home, prior) == original
        # V3 must never silently fall back to the earlier score-difference rules.
        altered = dict(current, comparison=previous["comparison"])
        for invalid in (
            altered,
            dict(current, comparison_sha256=digest("substitute")),
            dict(current, schema=previous["schema"]),
            dict(previous, schema=current["schema"]),
        ):
            with pytest.raises(Problem, match="REPORT_CHANGED"):
                reporting.restore(home, save(home, invalid, table))


def test_no_comparison_retains_legacy_bytes_and_skips_registration_queries(peer):
    first = result(peer, 0.75)
    second = result(peer, 0.75, names=[])
    with patch.object(project_scope, "historical", side_effect=AssertionError):
        for items in ([first], [first, second]):
            doc, raw, table = reporting.capture(peer.home, items)
            assert doc["schema"] == "labmoor-research-report-v1" and doc["comparison"] is None
            assert "comparison_sha256" not in doc and raw == encode(doc) + b"\n"
            key, _ = report(peer, items)
            assert reporting.restore(peer.home, key) == (doc, table)
