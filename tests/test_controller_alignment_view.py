"""Controller-level review, scope, publication and concurrency of local comparisons."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from threading import Event

import pytest
from test_controller_decisions import approval, draft, project, tree, write
from test_controller_decisions import root as root
from test_controller_decisions import service as service
from test_controller_report_grants import issue
from test_controller_reports import finished, save
from test_controller_series import append, create, finish, part, sha

from labmoor.controller import alignment, alignment_export, client, operations
from labmoor.private import Problem, decode, digest, encode

BASE = (
    b"step,segment,split,loss,f1\r\n"
    b"0,0,val,2,\r\n"
    b"1,0,train,3,0.4\r\n"
    b"2,0,val,1,0.5\r\n"
    b"5,0,val,1,0.75\r\n"
    b"0,1,val,2,0.25\r\n"
    b"2,1,val,1,0.75"
)
NEW = (
    b'{"step":0,"split":"val","loss":1}\n'
    b'{"step":2,"split":"val","f1":0.625}\n'
    b'{"step":6,"split":"val","f1":0.875}\n'
)
VIEW = "series-compare"
EXPORT = VIEW + "-export"
MAX_STEP = 2**53 - 1


def add(service, raw, fmt="csv"):
    item = create(service, raw, fmt)
    while item["received"] < len(raw):
        item = append(service, item, part(raw[item["received"] :]))
    return finish(service)["id"]


def query(a, b, **opts):
    return (
        dict(
            baseline=a,
            candidate=b,
            baseline_segment=0,
            candidate_segment=0,
            split="val",
            metric="f1",
        )
        | opts
    )


@pytest.fixture
def selection(service):
    return query(add(service, BASE), add(service, NEW, "jsonl"))


def see(service, args, **extra):
    return operations.handle(service, VIEW, {**args, **extra})


def reviewed(service, args):
    return dict(args, reviewed=see(service, args)["preview"]["digest"])


def evidence(service, args):
    request = reviewed(service, args)
    return dict(request, evidence=see(service, request)["comparison"]["evidence"])


def export(service, args):
    return operations.handle(service, EXPORT, args)


def test_preview_union_zero_seek_and_empty_pages(service, selection, root):
    before = service.db.total_changes
    data = see(service, selection)
    assert list(data) == ["preview"]
    preview = data["preview"]
    assert preview["digest"] == digest({k: v for k, v in preview.items() if k != "digest"})
    assert (preview["baseline"]["first_step"], preview["baseline"]["last_step"]) == (0, 5)
    assert preview["baseline"]["rows"] == 3 and preview["baseline"]["n"] == 2
    args = dict(selection, reviewed=preview["digest"])
    first = see(service, args, limit=1)
    assert first["next"] == 0
    metric = first["comparison"]
    assert (metric["total"], metric["n"], metric["neither"]) == (4, 1, 1)
    assert metric["baseline_only"] == metric["candidate_only"] == 1
    assert metric["last"] == metric["low"] == metric["high"]
    assert metric["low"]["delta"] == 0.125
    remainder = see(service, args, after=0)
    assert remainder["comparison"] == metric and remainder["next"] is None
    rows = first["items"] + remainder["items"]
    assert [r["step"] for r in rows] == [0, 2, 5, 6]
    assert rows[0]["baseline"]["value"] is rows[0]["candidate"]["value"] is None
    assert rows[2]["candidate"] is rows[3]["baseline"] is None
    for cursor, offset in [(0, 0), (1, 1), (2, 1), (5, 2), (7, 4), (MAX_STEP, 4)]:
        page = see(service, args, from_step=cursor)
        assert page["items"] == rows[offset:] and page["next"] is None
    end = see(service, args, after=6)
    assert end["next"] is None and end["items"] == []
    for row in rows:
        for column, raw in [("baseline", BASE), ("candidate", NEW)]:
            pos = row[column]
            if pos is not None:
                start = pos["offset"]
                assert raw[start : start + pos["length"]] == raw.splitlines(True)[pos["line"] - 1]
    assert service.db.total_changes == before
    assert not (root.home / "comparisons").exists()


def test_same_source_different_segments_and_direction_need_fresh_review(service):
    key = add(service, BASE)
    with pytest.raises(Problem, match="COMPARISON_SAME_SOURCE"):
        see(service, query(key, key))
    args = reviewed(service, query(key, key, candidate_segment=1))
    assert see(service, args)["comparison"]["last"]["delta"] == 0.25
    swapped = query(key, key, baseline_segment=1)
    with pytest.raises(Problem, match="COMPARISON_REVIEW_REQUIRED"):
        see(service, swapped, reviewed=args["reviewed"])
    assert see(service, reviewed(service, swapped))["comparison"]["last"]["delta"] == -0.25


def test_refuse_missing_data_partial_and_unconfirmed(service, selection, root):
    for extra in [dict(split="test"), dict(metric="epoch"), dict(candidate_segment=63)]:
        with pytest.raises(Problem, match="SERIES_NO_DATA"):
            see(service, selection, **extra)
    with pytest.raises(Problem, match="SERIES_NOT_READY"):
        see(service, selection, candidate=create(service)["id"])
    for extra in [
        dict(after=0),
        dict(limit=1),
        dict(from_step=0),
        dict(path="unused"),
        dict(project="0" * 32),
        dict(metric={}),
        dict(baseline_segment=0.0),
        dict(candidate_segment=True),
        dict(candidate_segment=64),
        dict(split="train,val"),
        dict(baseline="bad"),
    ]:
        with pytest.raises(Problem, match="INVALID_REQUEST"):
            see(service, selection, **extra)
    args = reviewed(service, selection)
    for extra in [
        dict(after=0, from_step=0),
        dict(after=3),
        dict(after=-1),
        dict(after=False),
        dict(from_step="1"),
        dict(from_step=2**53),
        dict(limit=0),
        dict(limit=101),
    ]:
        with pytest.raises(Problem, match="INVALID_REQUEST"):
            see(service, args, **extra)
    for invalid in [
        args,
        dict(selection, evidence="1" * 64),
        dict(args, evidence="1" * 64, limit=5),
    ]:
        with pytest.raises(Problem, match="INVALID_REQUEST"):
            export(service, invalid)
    with pytest.raises(Problem, match="COMPARISON_CHANGED"):
        export(service, dict(args, evidence="2" * 64))
    assert not (root.home / "comparisons").exists()


@pytest.mark.parametrize("role", ["read", "prepare", "execute", "submit", "report"])
def test_no_discovery_or_access_for_any_delegation(service, role, selection):
    if role == "report":
        actor = issue(service, save(service, finished(service)))["id"]
    else:
        pid = project(service)
        extra = {}
        if role == "submit":
            extra = approval(draft(service, pid))
            write(service, "approve", **extra)
        actor = write(service, "grant", project=pid, role=role, seconds=60, **extra)["grant"]["id"]
    assert "local-alignment-1" in operations.handle(service, "health", {})["features"]
    assert "features" not in operations.handle(service, "health", {}, actor)
    for name, args in [(VIEW, selection), (EXPORT, evidence(service, selection))]:
        with pytest.raises(Problem, match="PERMISSION_DENIED"):
            operations.handle(service, name, args, actor)


@pytest.mark.parametrize(
    "damage",
    [
        "UPDATE measurement_steps SET content=X'00' WHERE operation='APPEND'",
        "UPDATE events SET actor='worker' WHERE kind='SERIES' AND state='QUEUED'",
        "UPDATE measurements SET receipt='changed'",
        "UPDATE measurements SET overview=X'7b7d'",
    ],
)
def test_every_action_checks_provenance(service, root, selection, damage):
    args = evidence(service, selection)
    with service.transaction(write=True) as db:
        db.execute(damage)
    for name, request in [
        (VIEW, selection),
        (VIEW, dict(selection, reviewed=args["reviewed"])),
        (EXPORT, args),
    ]:
        with pytest.raises(Problem, match="SERIES_CHANGED"):
            operations.handle(service, name, request)
    assert not (root.home / "comparisons").exists()


def test_numeric_work_does_not_block_other_writers_and_export_rechecks(
    service, selection, root, monkeypatch
):
    request = evidence(service, selection)
    entered = Event()
    release = Event()
    compare = alignment.compare

    def blocked(*args):
        entered.set()
        assert release.wait(10)
        return compare(*args)

    monkeypatch.setattr(alignment, "compare", blocked)
    with ThreadPoolExecutor(max_workers=2) as pool:
        result = pool.submit(export, service, request)
        try:
            assert entered.wait(5)
            assert pool.submit(write, service, "pause").result(timeout=5)["mode"] == "PAUSED"
            with service.transaction(write=True) as db:
                db.execute("UPDATE measurements SET receipt='changed'")
        finally:
            release.set()
        with pytest.raises(Problem, match="SERIES_CHANGED"):
            result.result(timeout=5)
    assert not (root.home / "comparisons").exists()


def test_private_publication_repair_limits_and_no_overwrite(service, selection, root, monkeypatch):
    args = evidence(service, selection)
    result = export(service, args)
    base = root.home / "comparisons"
    folder = root.home / result["directory"]
    assert folder == base / args["evidence"]
    original = tree(folder)
    assert set(p.name for p in original) == {"comparison.json", "aligned.csv"}
    for kind in ("csv", "json"):
        file = folder / result[kind]["file"]
        body = file.read_bytes()
        assert len(body) == result[kind]["bytes"] and sha(body) == result[kind]["sha256"]
    raw = (folder / "comparison.json").read_bytes()
    doc = decode(raw)
    assert len(doc["rows"]) == 4 and sha(raw) == args["evidence"] and raw == encode(doc)
    assert "evidence" not in doc["comparison"]
    table = folder / "aligned.csv"
    assert table.read_bytes().endswith(b"\r\n")
    table.unlink()
    monkeypatch.setattr(alignment_export, "MAX_BYTES", sum(map(len, original.values())))
    monkeypatch.setattr(alignment_export, "MAX_DIRECTORIES", 1)
    assert export(service, args) == result and tree(folder) == original
    second = evidence(service, dict(selection, metric="loss"))
    with pytest.raises(Problem, match="COMPARISON_EXPORT_LIMIT"):
        export(service, second)
    monkeypatch.setattr(alignment_export, "MAX_DIRECTORIES", 32)
    with pytest.raises(Problem, match="COMPARISON_EXPORT_LIMIT"):
        export(service, second)
    assert not (base / second["evidence"]).exists()
    table.write_bytes(b"changed")
    with pytest.raises(Problem, match="REPORT_FILE_CHANGED"):
        export(service, args)
    assert table.read_bytes() == b"changed"


def test_refuse_unexpected_export_entries(service, selection, root):
    args = evidence(service, selection)
    folder = root.home / "comparisons"
    folder.mkdir(mode=0o700)
    other = folder / "external.txt"
    other.write_bytes(b"placeholder")
    with pytest.raises(Problem, match="REPORT_FILE_CHANGED"):
        export(service, args)
    assert list(folder.iterdir()) == [other] and other.read_bytes() == b"placeholder"


def test_no_following_export_link(service, selection, root, tmp_path):
    args = evidence(service, selection)
    unrelated = tmp_path / "unrelated"
    unrelated.mkdir(mode=0o700)
    try:
        (root.home / "comparisons").symlink_to(unrelated, target_is_directory=True)
    except OSError:
        pytest.skip("symlinks unavailable")
    with pytest.raises(Problem):
        export(service, args)
    assert not list(unrelated.iterdir())


def test_maximum_disjoint_steps_fit_transport_and_exact_full_files(service, root):
    def data(offset):
        return b"step,split,loss\n" + b"".join(
            f"{MAX_STEP - 16383 + 2 * i + offset},val,1.7976931348623157e308\n".encode()
            for i in range(8192)
        )

    ids = query(add(service, data(0)), add(service, data(1)), metric="loss")
    args = reviewed(service, ids)
    page = see(service, args, limit=100)
    comparison = page["comparison"]
    assert comparison["total"] == 16384 and not comparison["n"]
    assert comparison["last"] is comparison["high"] is comparison["low"] is None
    assert len(encode(page)) < client.MAX_FRAME - 1024 and len(page["items"]) == 100
    assert page["next"] == MAX_STEP - 16383 + 99
    result = export(service, dict(args, evidence=comparison["evidence"]))
    folder = root.home / result["directory"]
    rows = decode((folder / "comparison.json").read_bytes())["rows"]
    assert len(rows) == 16384 and rows[-1]["step"] == MAX_STEP
    assert len((folder / "aligned.csv").read_bytes().splitlines()) == 16385
