"""Read-only paired review against synthetic SQLite ledgers and real CSV/JSONL inputs."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from gc import collect
from threading import Event
from weakref import ref

import pytest
from test_controller_alignment_view import BASE, MAX_STEP, NEW, add
from test_controller_decisions import approval, draft, project, write
from test_controller_decisions import root as root
from test_controller_decisions import service as service
from test_controller_report_grants import frozen, issue
from test_controller_series import append, create, sha, target
from test_controller_watch_store import options

from labmoor.controller import (
    cohort,
    cohort_view,
    operations,
    series,
    series_codec,
    series_store,
    series_worker,
    store,
)
from labmoor.private import Problem, digest, encode

VIEW = "series-cohort"


def member(key, unit, segment=0):
    return dict(id=key, segment=segment, unit=unit)


def design(first, second, **changes):
    groups = [dict(label="参考 A", members=first), dict(label="候选 B", members=second)]
    return dict(axis="seed", metric="f1", split="val", step=2, groups=groups) | changes


def pairs(service):
    a, b = add(service, BASE), add(service, NEW, "jsonl")
    c, d = add(service, BASE + b"\r\n"), add(service, NEW.rstrip(), "jsonl")
    return design([member(a, 9, 1), member(b, 1)], [member(c, 1), member(d, 9)])


def read(service, spec, **extra):
    return operations.handle(service, VIEW, dict(design=spec, **extra))


def review(service, spec):
    return read(service, spec)["preview"]["digest"]


def test_exact_preview_and_result_survive_restart_without_writes(root):
    with store.authority(root) as service:
        spec = pairs(service)
        originals = [BASE, NEW, BASE + b"\r\n", NEW.rstrip()]
        counts = [(2, 2, 0, 2), (3, 2, 0, 6), (3, 2, 0, 5), (3, 2, 0, 6)]
        members = [m for g in spec["groups"] for m in g["members"]]
        sources = []
        for entry, raw, (rows, n, first, last) in zip(members, originals, counts, strict=True):
            item = operations.handle(service, "series-info", dict(series=entry["id"]))["series"]
            sources.append(
                dict(
                    id=entry["id"],
                    label="本机验证 12",
                    format="jsonl" if raw.startswith(b"{") else "csv",
                    sha256=sha(raw),
                    receipt=item["receipt"],
                    segment=entry["segment"],
                    rows=rows,
                    n=n,
                    first_step=first,
                    last_step=last,
                )
            )
        preview = dict(
            format="local-cohort-1", design=deepcopy(spec), units=[1, 9], sources=sources
        )
        preview["digest"] = digest(preview)
        before = service.db.total_changes, set(root.home.iterdir())
        unconfirmed = read(service, spec)
        assert unconfirmed == dict(preview=preview)
        unconfirmed["preview"]["design"]["groups"].reverse()
        assert spec == preview["design"]
        response = read(service, spec, reviewed=preview["digest"])
        result = response["result"]
        assert response == dict(preview=preview, result=result)
        assert (result["verdict"], result["common"], result["excluded"]) == ("RANKED", [1, 9], [])
        assert [g["rank"] for g in result["groups"]] == [1, 2]
        assert [c["value"] for c in result["cells"]] == [0.625, 0.75, 0.5, 0.625]
        for cell, index in zip(result["cells"], (1, 0, 2, 3), strict=True):
            assert cell["id"] == members[index]["id"]
            raw = originals[index]
            offset, length = cell["offset"], cell["length"]
            assert raw[offset : offset + length] == raw.splitlines(True)[cell["line"] - 1]
        core = {k: v for k, v in result.items() if k != "evidence"}
        assert result["evidence"] == digest(dict(preview=preview, result=core))
        assert before == (service.db.total_changes, set(root.home.iterdir()))
    with store.authority(root) as service:
        assert read(service, spec, reviewed=preview["digest"]) == response


def test_sparse_sources_keep_exact_step_and_missing_value_provenance(service):
    zero = add(service, b"step,split,f1\n2,val,0")
    gap = add(service, b"step,split,f1\n1,val,0.2\n3,val,0.4")
    other = add(service, b"step,split,f1\n2,test,0.9")
    no_metric = add(service, b"step,split,loss\n2,val,0")
    spec = design(
        [member(zero, 1), member(gap, 2), member(other, 3)],
        [member(no_metric, 1), member(add(service, BASE), 2, 63)],
        axis="fold",
    )
    data = read(service, spec, reviewed=review(service, spec))
    assert [
        (s["rows"], s["n"], s["first_step"], s["last_step"]) for s in data["preview"]["sources"]
    ] == [(1, 1, 2, 2), (2, 2, 1, 3), (0, 0, None, None), (1, 0, 2, 2), (0, 0, None, None)]
    result = data["result"]
    assert result["verdict"] == "INSUFFICIENT" and result["excluded"] == [1, 2, 3]
    assert [(c["status"], c["value"], c["line"]) for c in result["cells"]] == [
        ("OK", 0.0, 2),
        ("NO_STEP", None, None),
        ("NO_SPLIT", None, None),
        ("NO_VALUE", None, 2),
        ("NO_SPLIT", None, None),
        ("NO_MEMBER", None, None),
    ]


@pytest.mark.parametrize("role", ["read", "prepare", "execute", "submit", "report", "watch"])
def test_no_feature_or_stage_visible_to_grants(service, role):
    key = project(service)
    if role == "report":
        grant = issue(service, frozen(service, key))
    elif role == "watch":
        grant = write(service, "grant", **options(service, key))["grant"]
    else:
        extra = {}
        if role == "submit":
            extra = approval(draft(service, key))
            write(service, "approve", **extra)
        grant = write(service, "grant", role=role, project=key, seconds=600, **extra)["grant"]
    actor = grant["id"]
    assert "local-cohort-1" in operations.handle(service, "health", {})["features"]
    assert "features" not in operations.handle(service, "health", {}, actor)
    spec = pairs(service)
    for request in ({}, dict(design=spec), dict(design=spec, reviewed=review(service, spec))):
        with pytest.raises(Problem, match="PERMISSION_DENIED"):
            operations.handle(service, VIEW, request, actor)
        with pytest.raises(Problem, match="PERMISSION_DENIED"):
            cohort_view.read(service, actor, request)


def test_malformed_envelope_and_assignments_rejected_before_lookup(service, monkeypatch):
    spec = pairs(service)

    def forbidden(*args):
        pytest.fail("invalid input reached a source lookup")

    monkeypatch.setattr(series_store, "snapshot", forbidden)
    broken = [{}, {"design": []}, dict(design=spec, path="file"), dict(design=spec, request="x")]
    broken += [dict(design=spec, reviewed=v) for v in (None, [], True, 1, "0" * 63, "A" * 64)]
    for request in broken:
        with pytest.raises(Problem, match="INVALID_REQUEST"):
            operations.handle(service, VIEW, request)
    for level, field, value in [
        (0, "axis", []),
        (0, "step", False),
        (0, "groups", {}),
        (1, "members", [True]),
        (1, "label", "候选 b"),
        (1, "path", "file"),
        (2, "id", {}),
        (2, "unit", True),
        (2, "segment", 1.0),
        (2, "label", "file"),
        (2, "id", spec["groups"][1]["members"][0]["id"]),
    ]:
        bad = deepcopy(spec)
        group = bad["groups"][0]
        (bad, group, group["members"][0])[level][field] = value
        with pytest.raises(Problem, match="INVALID_REQUEST"):
            read(service, bad)


def test_review_binds_declarations_order_and_assignment_before_computing(service, monkeypatch):
    spec = pairs(service)

    def forbidden(*args):
        pytest.fail("unconfirmed design reached statistics")

    monkeypatch.setattr(cohort, "compute", forbidden)
    token = review(service, spec)
    reorder, reverse, label, segment, unit, swap = [deepcopy(spec) for _ in range(6)]
    reorder["groups"].reverse()
    reverse["groups"][1]["members"].reverse()
    label["groups"][0]["label"] = "新方案"
    segment["groups"][0]["members"][0]["segment"] = 0
    unit["groups"][0]["members"][0]["unit"] = 3
    a, b = (g["members"][0] for g in swap["groups"])
    a["id"], b["id"] = b["id"], a["id"]
    for changed in (
        reorder,
        reverse,
        label,
        segment,
        unit,
        swap,
        dict(spec, metric="loss"),
        dict(spec, step=0),
        dict(spec, split="test"),
        dict(spec, axis="fold"),
    ):
        with pytest.raises(Problem, match="COHORT_REVIEW_REQUIRED"):
            read(service, changed, reviewed=token)


def test_absent_and_unready_files_cannot_become_empty_cells(service):
    ready = member(add(service, BASE), 0)
    with pytest.raises(Problem, match="UNKNOWN_SERIES"):
        read(service, design([ready], [member("0" * 32, 0)]))
    item = create(service, NEW, "jsonl")
    spec = design([ready], [member(item["id"], 0)])
    for action in (None, "series-pause", "series-cancel"):
        if action is not None:
            item = write(service, action, **target(item))["series"]
        with pytest.raises(Problem, match="SERIES_NOT_READY"):
            read(service, spec)
    queued = append(service, create(service, NEW, "jsonl"), NEW)
    with pytest.raises(Problem, match="SERIES_NOT_READY"):
        read(service, design([ready], [member(queued["id"], 0)]), reviewed="0" * 64)
    service.stopping.set()
    with pytest.raises(Problem, match="SERVICE_STOPPING"):
        read(service, spec)


@pytest.mark.parametrize(
    "damage",
    [
        "UPDATE measurement_steps SET content=X'00' WHERE operation='APPEND' AND series=?",
        "DELETE FROM measurement_steps WHERE operation='CREATE' AND series=?",
        "UPDATE events SET actor='operator' WHERE state='READY' AND subject=?",
        "UPDATE events SET stamp='changed' WHERE state='RECEIVING' AND subject=?",
        "UPDATE measurements SET label='/' WHERE id=?",
        "UPDATE measurements SET created='bad' WHERE id=?",
        "UPDATE measurements SET receipt='bad' WHERE id=?",
        """UPDATE measurements SET overview=CAST('{"n":1e999}' AS BLOB) WHERE id=?""",
    ],
)
def test_last_source_damage_precedes_review_mismatch(service, damage):
    spec = pairs(service)
    token = review(service, spec)
    last = spec["groups"][-1]["members"][-1]["id"]
    with service.transaction(write=True) as db:
        assert db.execute(damage, (last,)).rowcount == 1
    for args in ({}, dict(reviewed=token), dict(reviewed="0" * 64)):
        with pytest.raises(Problem, match="SERIES_CHANGED") as failed:
            read(service, spec, **args)
        assert failed.value.status == 5


def test_full_replay_rejects_consistent_receipt_for_wrong_unselected_segment(service):
    first = add(service, NEW, "jsonl")
    append(service, create(service, BASE), BASE)
    item, raw = series_worker.take(service)
    summary = series_codec.summarize(series_codec.parse(raw, "csv"))
    unselected = next(group for group in summary["groups"] if group["segment"] == 1)
    unselected["metrics"]["loss"]["min"] = True  # True == 1.0, but different encoded types.
    series_worker.publish(service, item, raw, summary)
    with service.transaction() as db:
        assert series_store.snapshot(db, item["id"])[2] == summary
    spec = design([member(first, 0)], [member(item["id"], 0)])
    with pytest.raises(Problem, match="SERIES_CHANGED"):
        read(service, spec)


def test_raw_bytes_rechecked_even_if_numeric_summary_unchanged(service, monkeypatch):
    spec = pairs(service)
    token = review(service, spec)
    capture = series_store.snapshot

    def altered(*args):
        item, raw, summary = capture(*args)
        if raw == NEW:
            # Permuting JSON field order preserves the summary, row count and byte length.
            raw = raw.replace(b'"step":2,"split":"val"', b'"split":"val","step":2')
        return item, raw, summary

    monkeypatch.setattr(series_store, "snapshot", altered)
    with pytest.raises(Problem, match="SERIES_CHANGED"):
        read(service, spec, reviewed=token)


def test_one_snapshot_and_shared_lock_but_writers_can_run_during_replay(service, monkeypatch):
    spec = pairs(service)
    token = review(service, spec)
    expected = read(service, spec, reviewed=token)
    entered, release = Event(), Event()
    parse = series_codec.parse
    capture = series_store.snapshot
    captured = []

    def track(db, key):
        assert db.in_transaction and service.analysis_lock.locked()
        captured.append(key)
        return capture(db, key)

    def block(*args):
        assert service.analysis_lock.locked() and not service.db.in_transaction
        entered.set()
        assert release.wait(10)
        return parse(*args)

    monkeypatch.setattr(series_store, "snapshot", track)
    monkeypatch.setattr(series_codec, "parse", block)
    boundaries = []
    service.db.set_trace_callback(
        lambda sql: boundaries.append(sql) if sql in ("BEGIN", "COMMIT") else None
    )
    with ThreadPoolExecutor(max_workers=2) as pool:
        pending = pool.submit(read, service, spec, reviewed=token)
        try:
            assert entered.wait(5)
            assert captured == [s["id"] for s in expected["preview"]["sources"]]
            assert boundaries == ["BEGIN", "COMMIT"]
            assert pool.submit(write, service, "pause").result(timeout=5)["mode"] == "PAUSED"
            with service.transaction(write=True) as db:
                db.execute("UPDATE measurements SET receipt='bad' WHERE id=?", (captured[-1],))
            spec["groups"].reverse()
        finally:
            release.set()
            service.db.set_trace_callback(None)
        assert pending.result(timeout=5) == expected
    with pytest.raises(Problem, match="SERIES_CHANGED"):
        read(service, expected["preview"]["design"], reviewed=token)


def test_exact_interior_step_in_full_length_file_without_curve_sampling(service):
    raw = b"step,split,f1\n" + b"".join(
        f"{i},val,0.{i:04}\n".encode() for i in range(series.MAX_ROWS)
    )
    a = add(service, raw)
    b = add(service, b"step,split,f1\n4103,val,0.41")
    spec = design([member(a, 0)], [member(b, 0)], step=4103)
    data = read(service, spec, reviewed=review(service, spec))
    assert data["preview"]["sources"][0]["n"] == series.MAX_ROWS
    cell = data["result"]["cells"][0]
    assert cell["line"] == 4105 and cell["value"] == 0.4103
    assert raw[cell["offset"] : cell["offset"] + cell["length"]] == b"4103,val,0.4103\n"


def test_extreme_differences_raise_after_review_instead_of_reporting_infinity(service):
    values = ("0", "1.7e308", "1.70e308", "0.0")
    ids = [add(service, f"step,split,loss\n2,val,{v}".encode()) for v in values]
    spec = design(
        [member(ids[0], 1), member(ids[1], 2)],
        [member(ids[2], 1), member(ids[3], 2)],
        metric="loss",
    )
    token = review(service, spec)
    with pytest.raises(Problem, match="COHORT_RANGE"):
        read(service, spec, reviewed=token)


def test_maximum_design_releases_each_parse_before_loading_the_next(service, monkeypatch):
    groups = []
    for i in range(6):
        members = []
        for j in range(4):
            raw = f"step,segment,split,loss\n0,63,test,1\n{MAX_STEP},63,test,{i}.{j}".encode()
            key = add(service, raw)
            members.append(member(key, 999999 - ((4 * i + j) % 12), 63))
        groups.append(dict(label="组" * 47 + str(i), members=members))
    spec = dict(axis="fold", metric="loss", split="test", step=MAX_STEP, groups=groups)
    parse = series_codec.parse
    seen = []

    class Unselected(dict):
        pass

    def assert_released():
        if seen:
            if seen[-1]() is not None:
                collect()
            assert seen[-1]() is None

    def track(*args):
        assert_released()
        points = parse(*args)
        points[0] = Unselected(points[0])
        seen.append(ref(points[0]))
        return points

    monkeypatch.setattr(series_codec, "parse", track)
    data = read(service, spec, reviewed=review(service, spec))
    assert len(seen) == 48
    assert_released()
    assert len(encode(data)) <= 120 * 1024
    assert len(data["preview"]["sources"]) == 24
    assert data["preview"]["units"] == list(range(999988, 1000000))
    cells = data["result"]["cells"]
    assert len(cells) == 72 and sum(c["status"] == "OK" for c in cells) == 24
    assert data["result"]["direction"] == "minimize"
    monkeypatch.setattr(series, "MAX_TOTAL", series.budget(service.db)["used"] - 1)
    with pytest.raises(Problem, match="SERIES_CHANGED"):
        read(service, spec)
