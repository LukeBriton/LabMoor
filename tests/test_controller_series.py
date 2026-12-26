"""Offline local ingestion against an actual service store, scheduler and backup."""

from __future__ import annotations

import base64
import hashlib
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from threading import Event

import pytest
from test_controller_decisions import approval, draft, project, queue, tree, write
from test_controller_decisions import root as root
from test_controller_decisions import service as service

from labmoor.controller import (
    backup,
    identity,
    operations,
    series,
    series_codec,
    series_store,
    series_worker,
    store,
    worker,
)
from labmoor.private import Problem, encode

TINY = b"step,split,loss\r\n0,val,1\r\n3,val,0.2"
LONG = b"step,split,loss,accuracy\r\n" + b"".join(
    f"{i},val,{i}.25,{'' if i % 7 == 0 else '0.5'}\r\n".encode() for i in range(5300)
)
JSON = b'{"split":"test","step":5,"uar":0.71}\n'


def sha(data):
    return hashlib.sha256(data).hexdigest()


def b64(data):
    return base64.b64encode(data).decode("ascii")


def manifest(data=TINY, fmt="csv"):
    return dict(label="本机验证 12", format=fmt, sha256=sha(data), size=len(data))


def create(service, data=TINY, fmt="csv"):
    return write(service, "series-create", **manifest(data, fmt))["series"]


def target(item):
    return dict(series=item["id"], revision=item["revision"])


def part(data):
    return data if len(data) <= series.CHUNK else data[: data.rindex(b"\n", 0, series.CHUNK) + 1]


def append(service, item, body):
    return write(service, "series-append", **target(item), offset=item["received"], data=b64(body))[
        "series"
    ]


def status(service, item):
    return operations.handle(service, "series-info", dict(series=item["id"]))


def finish(service):
    item, body = series_worker.take(service)
    summary = series_codec.summarize(series_codec.parse(body, item["format"]))
    series_worker.publish(service, item, body, summary)
    return status(service, item)["series"]


def test_reconnect_and_prove_source_ranges(root):
    first = part(LONG)
    with store.authority(root) as active:
        request = dict(request=identity.new_id(), **manifest(LONG))
        item = operations.handle(active, "series-create", request)["series"]
        block = dict(**target(item), offset=0, data=b64(first), request=identity.new_id())
        updated = operations.handle(active, "series-append", block)["series"]
        assert updated["received"] == len(first) and updated["rows"] == first.count(b"\n") - 1
        paused = write(active, "series-pause", **target(updated))["series"]
        assert paused["state"] == "PAUSED"
        with pytest.raises(Problem, match="SERIES_CONFLICT"):
            append(active, paused, part(LONG[len(first) :]))
    with store.authority(root) as active:
        assert operations.handle(active, "series-create", request)["series"] == item
        assert operations.handle(active, "series-append", block)["series"] == updated
        with pytest.raises(Problem, match="REQUEST_CONFLICT"):
            operations.handle(active, "series-append", dict(block, data=b64(TINY)))
        assert status(active, item) == dict(series=paused, summary=None)
        current = write(active, "series-resume", **target(paused))["series"]
        while current["received"] < len(LONG):
            current = append(active, current, part(LONG[current["received"] :]))
        assert current["state"] == "QUEUED" and current["rows"] == 5300
        with pytest.raises(Problem, match="SERIES_NOT_READY"):
            operations.handle(active, "series-data", dict(series=item["id"]))
        for op in ("cancel", "pause", "resume"):
            with pytest.raises(Problem, match="SERIES_CONFLICT"):
                write(active, "series-" + op, **target(current))
        ready = finish(active)
        assert ready["state"] == "READY" and len(ready["receipt"]) == 64
    with store.authority(root) as active:
        assert status(active, item)["series"] == ready
        args = dict(series=item["id"])
        result = operations.handle(
            active, "series-curve", dict(args, segment=0, split="val", metric="accuracy")
        )["curve"]
        assert result["missing"] == 758 and result["n"] == 4542 and result["method"] == "minmax"
        assert len(result["samples"]) <= 200
        body = b""
        while True:
            section = operations.handle(active, "series-source", dict(args, offset=len(body)))
            raw = base64.b64decode(section["data"], validate=True)
            assert sha(raw) == section["sha256"] and section["offset"] == len(body)
            body += raw
            if section["next"] is None:
                break
            assert section["next"] == len(body)
        assert body == LONG
        for offset in (0, 100, 5298):
            page = operations.handle(active, "series-data", dict(args, after=offset, limit=100))
            assert page["next"] == (None if offset == 5298 else offset + 100)
            for index, row in enumerate(page["items"], offset + 1):
                start = row["offset"]
                raw = LONG[start : start + row["length"]]
                assert sha(raw) == row["sha256"] and raw.endswith(b"\r\n")
                assert row["index"] == index == row["line"] - 1 == row["step"] + 1
        assert series_worker.take(active) is None


@pytest.mark.parametrize(
    "changes,reason",
    [
        (dict(label=" .. "), "INVALID_NAME"),
        (dict(label="x/y"), "INVALID_NAME"),
        (dict(label="**"), "INVALID_NAME"),
        (dict(format="py"), "SERIES_FORMAT"),
        (dict(size=True), "SERIES_LIMIT"),
        (dict(size=0), "SERIES_LIMIT"),
        (dict(size=2**20 + 1), "SERIES_LIMIT"),
        (dict(sha256="B" * 64), "SERIES_DIGEST"),
        (dict(path="private"), "INVALID_REQUEST"),
        (dict(project="0" * 32), "INVALID_REQUEST"),
    ],
)
def test_manifest_refusals_preserve_capacity(service, changes, reason):
    with pytest.raises(Problem, match=reason):
        write(service, "series-create", **{**manifest(), **changes})
    assert not operations.handle(service, "series-list", {})["items"]


@pytest.mark.parametrize(
    "changes,reason",
    [
        (dict(data=""), "SERIES_CHUNK"),
        (dict(data="***"), "SERIES_CHUNK"),
        (dict(data="AB=="), "SERIES_CHUNK"),
        (dict(data="é"), "SERIES_CHUNK"),
        (dict(data=b64(TINY[:-1])), "SERIES_CHUNK"),
        (dict(data=b64(TINY + b"\n")), "SERIES_CHUNK"),
        (dict(data=b64(TINY[:-1] + b"1")), "SERIES_DIGEST"),
        (dict(data=b64(b"a" * series.CHUNK + b"b")), "SERIES_CHUNK"),
        (dict(offset=1), "SERIES_CONFLICT"),
        (dict(offset=False), "INVALID_REQUEST"),
        (dict(revision=True), "INVALID_REQUEST"),
        (dict(revision=1), "SERIES_CONFLICT"),
    ],
)
def test_append_rejections_are_atomic(service, changes, reason):
    item = create(service)
    before = service.db.total_changes
    with pytest.raises(Problem, match=reason):
        write(
            service, "series-append", **{**target(item), "offset": 0, "data": b64(TINY), **changes}
        )
    assert service.db.total_changes == before
    assert status(service, item) == dict(series=item, summary=None)
    assert append(service, item, TINY)["state"] == "QUEUED"


def test_cross_chunk_order_release_and_duplicate(service):
    first = part(LONG)
    rest = b"0,val,1,0.2"
    data = first + rest
    current = append(service, create(service, data), first)
    with pytest.raises(Problem, match="SERIES_EXISTS"):
        create(service, data)
    with pytest.raises(Problem, match="SERIES_ORDER"):
        append(service, current, rest)
    assert status(service, current)["series"] == current
    before = series.budget(service.db)
    cancelled = write(service, "series-cancel", **target(current))["series"]
    assert cancelled["state"] == "CANCELLED"
    after = series.budget(service.db)
    assert after["used"] == before["used"] == len(first)
    assert before["reserved"] == len(rest) and after["reserved"] == 0
    assert after["available"] == before["available"] + len(rest)
    assert create(service, data)["id"] != current["id"]
    series_store.verify(service.db)


def _outcome(fn, *args, **kw):
    try:
        return fn(*args, **kw)
    except Problem as exc:
        return exc.code


def test_concurrent_limits_and_cursor_pages(service):
    def reserve(n):
        return _outcome(
            write, service, "series-create", **dict(manifest(str(n).encode()), size=2**20)
        )

    with ThreadPoolExecutor(max_workers=6) as pool:
        results = list(pool.map(reserve, range(12)))
    assert results.count("SERIES_LIMIT") == 4
    page = operations.handle(service, "series-list", dict(limit=3))
    assert page["budget"]["available"] == 0 and page["budget"]["reserved"] == 2**23
    last = page["items"][-1]
    write(service, "series-cancel", **target(last))
    assert reserve(12) != "SERIES_LIMIT"
    more = operations.handle(service, "series-list", dict(before=page["next"]))
    assert len(more["items"]) == 5 and more["next"] is None
    assert {i["id"] for i in more["items"] + page["items"]} == {
        result["series"]["id"] for result in results if isinstance(result, dict)
    }
    series_store.verify(service.db)


def test_concurrent_pause_or_append_and_idempotent_retry(service):
    first = part(LONG)
    item = create(service, LONG)
    params = dict(**target(item), offset=0, data=b64(first), request=identity.new_id())
    with ThreadPoolExecutor(max_workers=6) as pool:
        calls = [
            pool.submit(_outcome, operations.handle, service, "series-append", params)
            for _ in range(5)
        ]
        other = pool.submit(_outcome, write, service, "series-pause", **target(item))
    assert len({encode(call.result()) for call in calls}) == 1
    assert (other.result() == "SERIES_CONFLICT") != (calls[0].result() == "SERIES_CONFLICT")
    current = status(service, item)["series"]
    assert current["revision"] == 1
    assert current["received"] == (0 if current["state"] == "PAUSED" else len(first))
    assert service.db.execute("SELECT count(*) FROM events WHERE kind='SERIES'").fetchone()[0] == 2


def test_drain_waits_for_independent_verifier_and_preserves_partial(service):
    write(service, "pause")
    item = append(service, create(service), TINY)
    pending = create(service, LONG)
    assert series_worker.take(service) is None
    write(service, "drain")
    assert worker.claim(service) is None and store.mode(service.db) == "DRAINING"
    with pytest.raises(Problem, match="DRAINING"):
        create(service, JSON, "jsonl")
    with pytest.raises(Problem, match="DRAINING"):
        append(service, pending, part(LONG))
    paused = write(service, "series-pause", **target(pending))["series"]
    with pytest.raises(Problem, match="DRAINING"):
        write(service, "series-resume", **target(paused))
    assert finish(service)["id"] == item["id"]
    assert worker.claim(service) is None and store.mode(service.db) == "PAUSED"
    assert status(service, pending)["series"] == paused


def test_concurrent_publication_is_singleton(service):
    item = append(service, create(service), TINY)
    body = series_worker.take(service)[1]
    summary = series_codec.summarize(series_codec.parse(body, item["format"]))
    with ThreadPoolExecutor(max_workers=4) as pool:
        calls = [
            pool.submit(_outcome, series_worker.publish, service, item, body, summary)
            for _ in range(4)
        ]
    assert [c.result() for c in calls].count("SERIES_CHANGED") == 3
    assert status(service, item)["series"]["revision"] == 2
    assert (
        service.db.execute(
            "SELECT count(*) FROM measurement_steps WHERE operation='VERIFY'"
        ).fetchone()[0]
        == 1
    )
    series_store.verify(service.db)


def test_background_verification_releases_store_for_real_training(service, monkeypatch):
    item = append(service, create(service), TINY)
    task = queue(service, project(service), epochs=2)[0]
    ready, release, done = Event(), Event(), Event()
    original = series_codec.summarize
    publish = series_worker.publish

    def slow(points):
        ready.set()
        assert release.wait(30)
        return original(points)

    def published(*args):
        publish(*args)
        done.set()

    monkeypatch.setattr(series_codec, "summarize", slow)
    monkeypatch.setattr(series_worker, "publish", published)
    with worker.running(service):
        try:
            assert ready.wait(10)
            with service.ready:
                assert service.ready.wait_for(
                    lambda: (
                        operations.handle(service, "task", dict(task=task["id"]))["task"]["state"]
                        == "SUCCEEDED"
                    ),
                    timeout=20,
                )
            assert status(service, item)["series"] == item
            assert not done.is_set()
        finally:
            release.set()
        assert done.wait(10)
        assert status(service, item)["series"]["state"] == "READY"
    assert not service.failed.is_set()


def test_unclean_exit_preserves_queue_until_restart(root, monkeypatch):
    with store.authority(root) as active:
        item = append(active, create(active), TINY)
        with monkeypatch.context() as context:

            def fault(*args):
                raise OSError("synthetic fail before publication")

            context.setattr(series_worker, "publish", fault)
            with worker.running(active):
                assert active.failed.wait(8)
        assert status(active, item)["series"] == item
    assert store.offline(root)["service"] == "UNCONFIRMED"
    with store.authority(root) as active:
        assert status(active, item)["series"] == item
        assert finish(active)["revision"] == 2
        assert (
            active.db.execute("SELECT count(*) FROM events WHERE state='UNCLEAN_EXIT'").fetchone()[
                0
            ]
            == 1
        )
        assert series_worker.take(active) is None
    assert store.offline(root)["service"] == "STOPPED"


@pytest.mark.parametrize("role", ["read", "prepare", "execute", "submit"])
def test_grants_never_receive_operator_private_series(service, role):
    pid = project(service)
    extra = {}
    if role == "submit":
        extra = approval(draft(service, pid))
        write(service, "approve", **extra)
    grant = write(service, "grant", project=pid, role=role, seconds=600, **extra)["grant"]["id"]
    item = append(service, create(service), TINY)
    finish(service)
    for action in series.READS | series.WRITES:
        with pytest.raises(Problem, match="PERMISSION_DENIED"):
            operations.handle(service, action, dict(series=item["id"]), grant)
    events = operations.handle(service, "events", {}, grant)
    assert all(row["kind"] != "SERIES" for row in events["items"])
    assert any(row["kind"] == "SERIES" for row in operations.handle(service, "events", {})["items"])
    diagnostic = encode(operations.handle(service, "diagnostics", {}))
    for key in ("sha256", "id", "label"):
        assert encode(item[key]) not in diagnostic


def test_backup_roundtrip_restores_pending_as_paused_without_file_access(tmp_path, root):
    with store.authority(root) as active:
        append(active, create(active), TINY)
        ready = finish(active)
        partial = append(active, create(active, LONG), part(LONG))
        waiting = append(active, create(active, JSON, "jsonl"), JSON)
        cancelled = write(active, "series-cancel", **target(create(active, JSON + b" ", "jsonl")))[
            "series"
        ]
        budget = series.budget(active.db)
    before = tree(root.home)
    file = tmp_path / "本机资料.lmb"
    target_path = tmp_path / "备份验证"
    out = backup.export(root.home, file)
    assert out["counts"]["series"] == 4
    assert out["counts"]["series_queued"] == out["counts"]["series_ready"] == 1
    assert out["counts"]["series_bytes"] == budget["used"]
    assert out["counts"]["series_reserved"] == budget["reserved"]
    assert backup.verify(file, out["sha256"]) == out
    for dry in (True, False):
        result = backup.restore(target_path, file, out["sha256"], dry_run=dry)
        assert result["counts"]["series_paused"] == 1
        assert target_path.exists() != dry
    recovered = identity.load(target_path)
    with store.authority(recovered) as active:
        assert series_worker.take(active) is None
        assert series.budget(active.db) == budget
        assert not active.db.execute("SELECT 1 FROM requests").fetchall()
        for original in (ready, cancelled, waiting):
            assert status(active, original)["series"] == original
        paused = status(active, partial)["series"]
        assert paused["revision"] == partial["revision"] + 1 and paused["state"] == "PAUSED"
        assert series_store.snapshot(active.db, paused["id"])[1] == part(LONG)
        with pytest.raises(Problem, match="SERIES_CONFLICT"):
            write(active, "series-resume", **target(partial))
        write(active, "resume")
        assert finish(active)["id"] == waiting["id"]
        current = write(active, "series-resume", **target(paused))["series"]
        while current["received"] < len(LONG):
            current = append(active, current, part(LONG[current["received"] :]))
        assert finish(active)["sha256"] == sha(LONG)
    assert tree(root.home) == before
    assert store.offline(recovered)["service"] == "STOPPED"


@pytest.mark.parametrize(
    "statement",
    [
        "UPDATE measurement_steps SET content=X'00' WHERE operation='APPEND'",
        "UPDATE measurement_steps SET stamp='0' WHERE revision=0",
        "UPDATE measurement_steps SET operation='CANCEL' WHERE operation='VERIFY'",
        "UPDATE measurement_steps SET item=X'7b7d' WHERE operation='VERIFY'",
        "DELETE FROM measurement_steps WHERE revision=0",
        "DELETE FROM measurement_steps WHERE revision=1",
        "UPDATE measurements SET overview=X'7b7d'",
        "UPDATE measurements SET received=0",
        "UPDATE measurements SET rows=9",
        "UPDATE measurements SET label='changed'",
        "UPDATE measurements SET state='CANCELLED'",
        "UPDATE events SET actor='worker' WHERE kind='SERIES' AND state='QUEUED'",
        "DELETE FROM events WHERE kind='SERIES' AND state='READY'",
    ],
)
def test_altered_history_denied_to_read_restart_and_backup(root, tmp_path, statement):
    with store.authority(root) as active:
        item = append(active, create(active), TINY)
        finish(active)
        with closing(sqlite3.connect(root.db)) as db, db:
            assert db.execute(statement).rowcount == 1
        with pytest.raises(Problem):
            operations.handle(active, "series-source", dict(series=item["id"], offset=0))
    before = root.db.read_bytes()
    with pytest.raises(Problem), store.authority(root):
        pytest.fail("accepted altered series")
    file = tmp_path / "damaged.lmb"
    with pytest.raises(Problem):
        backup.export(root.home, file)
    assert not file.exists() and root.db.read_bytes() == before


def test_capacity_includes_cancelled_evidence_and_bounds_repeated_controls(service):
    item = create(service)
    for _ in range(50):
        item = write(service, "series-pause", **target(item))["series"]
        item = write(service, "series-resume", **target(item))["series"]
    assert item["revision"] == 100
    with pytest.raises(Problem, match="SERIES_LIMIT"):
        write(service, "series-pause", **target(item))
    assert append(service, item, TINY)["state"] == "QUEUED"
    for _ in range(127):
        cancelled = write(service, "series-cancel", **target(create(service, JSON, "jsonl")))[
            "series"
        ]
        assert cancelled["state"] == "CANCELLED"
    with pytest.raises(Problem, match="SERIES_LIMIT"):
        create(service, JSON, "jsonl")
    page = operations.handle(service, "series-list", dict(limit=50))
    assert len(page["items"]) == 50 and page["budget"]["count"] == 128
    assert page["budget"]["used"] == len(TINY) and not page["budget"]["reserved"]
    series_store.verify(service.db)


def test_late_mismatch_refuses_final_part_then_allows_exact_data(service):
    first = part(LONG)
    tail = part(LONG[len(first) :])
    expected = first + tail
    current = append(service, create(service, expected), first)
    wrong = tail.replace(b".25", b".24", 1)
    with pytest.raises(Problem, match="SERIES_DIGEST"):
        append(service, current, wrong)
    assert series_store.snapshot(service.db, current["id"]) == (current, first, None)
    assert append(service, current, tail)["state"] == "QUEUED"
    assert finish(service)["received"] == len(expected)


def test_late_storage_failure_rolls_back_receipt_event_and_prefix(service):
    item = create(service)
    service.db.execute(
        "CREATE TEMP TRIGGER synthetic_space_limit BEFORE INSERT ON requests "
        "BEGIN SELECT RAISE(ABORT,'synthetic space limit'); END"
    )
    with pytest.raises(sqlite3.IntegrityError, match="synthetic space limit"):
        append(service, item, TINY)
    assert series_store.snapshot(service.db, item["id"]) == (item, b"", None)
    assert series.budget(service.db)["reserved"] == len(TINY)
    assert service.db.execute("SELECT count(*) FROM events WHERE kind='SERIES'").fetchone()[0] == 1
    service.db.execute("DROP TRIGGER synthetic_space_limit")
    assert append(service, item, TINY)["state"] == "QUEUED"
