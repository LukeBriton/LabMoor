from dataclasses import replace
from types import SimpleNamespace

import pytest

from labmoor import _winroutes as win
from labmoor.private import Problem
from labmoor.route_audit import Audit

BASE = win.Entry(4, 42, 3, "192.0.2.5/32", "192.0.2.1", 10, 2, 0, 4, 500, 400)
TARGET = "192.0.2.5"


def snap(*rows):
    return win.Snapshot("2026-12-16T00:00:00+00:00", rows)


def test_metric_interface_lifetime_and_add_remove():
    older = replace(BASE, age_s=5, valid_s=499, preferred_s=399)
    assert not win.compare(snap(BASE), snap(older))
    metric = replace(older, metric=15)
    default = replace(BASE, prefix="0.0.0.0/0")
    link = replace(BASE, family=6, prefix="fe80::/64", hop="::")
    changes = win.compare(snap(BASE, default), snap(metric, link))
    counts = win.summary(changes, TARGET)["categories"]
    for key in (
        "added",
        "removed",
        "changed",
        "default",
        "metric-only",
        "ipv6",
        "link-local",
        "target-host",
    ):
        assert counts[key] == 1
    assert TARGET not in str(counts) + repr(changes)
    changed = replace(BASE, interface=7, hop="192.0.2.3", protocol=99)
    [item] = win.compare(snap(BASE), snap(changed))
    assert {"interface", "next-hop", "origin-or-protocol"} <= set(item.labels(TARGET))


def test_ambiguous_and_multipath():
    with pytest.raises(Problem, match="AMBIGUOUS_OS_ROUTE"):
        win.compare(snap(BASE, BASE), snap())
    changes = win.compare(snap(BASE, replace(BASE, index=9)), snap(replace(BASE, index=10)))
    assert win.summary(changes, TARGET)["categories"]["removed"] == 2
    assert all(not (c.before and c.after) for c in changes)
    with pytest.raises(Problem, match="OS_ROUTE_DIFF_LIMIT"):
        win.compare(snap(), snap(*(replace(BASE, index=i) for i in range(257))))


def test_background_variability_is_not_silently_ignored(monkeypatch):
    samples = iter([snap(), snap(BASE), snap(BASE), snap(), snap()])
    monkeypatch.setattr(win, "snapshot", lambda: next(samples))
    monkeypatch.setattr("time.sleep", lambda _: None)
    audit = Audit()
    runtime = SimpleNamespace(retain_differences=False)
    audit.start(runtime)
    for stage in ("baseline", "prestart", "running", "cleaned", "stable"):
        audit.windows(stage, TARGET)
    audit.finish(runtime)
    assert audit.summary()["windows_review_required"]
    assert [r["count"] for r in audit.summary()["windows"]] == [0, 1, 0, 1, 0]
    assert TARGET not in str(audit.summary())
    with pytest.raises(Problem, match="AUDIT_ALREADY_USED"):
        audit.start(runtime)


@pytest.mark.parametrize("family", [2, 23])
def test_native_layout_and_validation(family):
    row = win._Row()
    row.prefix[0] = row.hop[0] = family
    row.prefix[7] = 32 if family == 2 else 128
    row.prefix[1 if family == 2 else 2] = 0x0100007F
    row.age = 7
    row.index = 11
    entry = win.parse(row)
    assert entry.index == 11 and entry.age_s == 7 and entry.family == (4 if family == 2 else 6)
    row.prefix[7] = 129
    with pytest.raises(Problem, match="INVALID_OS_ROUTE"):
        win.parse(row)
