"""Real SQLite snapshots of operator-owned grids, variants and permanent evidence."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest
from test_controller_continuation import finish
from test_controller_decisions import approval, draft, project, queue, tree, write
from test_controller_decisions import root as root
from test_controller_decisions import service as service
from test_controller_reviews import close, current, grant, request_review, target

from labmoor.controller import backup, grid_history, identity, operations, store
from labmoor.private import Problem, decode, digest, encode


def catalog(service, **params):
    return operations.handle(service, "templates", params)


def save(service, plan, name="参数 01", *, previous=None):
    args = (
        dict(name=name)
        if previous is None
        else dict(template=previous["id"], head=previous["head"])
    )
    return write(service, "template-save", **target(current(service, plan)), **args)["template"]


def select(row):
    return dict(template=row["id"], version=row["version"], digest=row["digest"], head=row["head"])


def make(service, row, **options):
    return write(service, "template-apply", **{**select(row), **options})["plan"]


def counters(service):
    return tuple(
        service.db.execute(f"SELECT count(*) FROM {table}").fetchone()[0]
        for table in ("grid_templates", "plans", "events", "requests", "tasks")
    )


def test_history_pins_both_selected_version_and_current_head(service):
    key = project(service)
    original = draft(service, key, seeds=[7, 11], priority=7)
    marker = target(current(service, original))
    req = dict(**marker, name="学习率", request=identity.new_id())
    first = operations.handle(service, "template-save", req)["template"]
    core = {k: v for k, v in first.items() if k not in ("head", "head_version", "digest")}
    assert first["head"] == first["digest"] == digest(core)
    assert first["format"] == "grid-template-1" and first["version"] == 1
    assert first["previous"] is None and first["revision"] == marker["revision"]
    assert catalog(service)["items"] == [first]
    args = dict(**select(first), rates=[50, 100], priority=4, request=identity.new_id())
    result = operations.handle(service, "template-apply", args)
    fresh = result["plan"]
    assert fresh["id"] != original["id"] and fresh["project"] == key
    assert fresh["template"] == dict(
        id=first["id"],
        version=1,
        digest=first["digest"],
        head=first["head"],
        changed=["rates", "priority"],
    )
    assert fresh["seeds"] == [7, 11] and fresh["epochs"] == original["epochs"]
    assert fresh["rates"] == [50, 100] and fresh["priority"] == 4
    assert current(service, fresh)["status"] == "DRAFT"
    assert "template" not in original and "continuation" not in fresh
    with pytest.raises(Problem, match="APPROVAL_REQUIRED"):
        write(service, "enqueue", **approval(fresh))
    write(service, "approve", **approval(fresh))
    successor = save(service, fresh, previous=first)
    assert successor["previous"] == first["digest"]
    assert successor["head_version"] == successor["version"] == 2
    assert catalog(service)["items"] == [successor]
    rows = catalog(service, template=first["id"])["items"]
    assert rows == [
        successor,
        dict(first, head=successor["digest"], head_version=2),
    ]
    before = counters(service)
    with pytest.raises(Problem, match="TEMPLATE_CHANGED"):
        make(service, first)
    with pytest.raises(Problem, match="TEMPLATE_CHANGED"):
        save(service, original, previous=first)
    with pytest.raises(Problem, match="TEMPLATE_UNCHANGED"):
        save(service, fresh, previous=successor)
    assert operations.handle(service, "template-save", req) == dict(template=first)
    assert operations.handle(service, "template-apply", args) == result
    with pytest.raises(Problem, match="REQUEST_CONFLICT"):
        operations.handle(service, "template-apply", dict(args, epochs=4))
    assert before == counters(service)
    variant = make(service, rows[1], seeds=[11, 7])
    assert variant["rates"] == first["rates"] and variant["template"]["changed"] == ["seeds"]
    assert variant["template"]["head"] == successor["digest"]
    assert current(service, fresh)["status"] == "APPROVED"
    assert operations.handle(service, "diagnostics", {})["diagnostics"]["storage"]["templates"] == 1
    assert len(write(service, "enqueue", **approval(fresh))["tasks"]) == 4
    store.verify(service.db)


def test_closed_and_dependent_plans_do_not_transfer_authority(service):
    key = project(service)
    (parent,) = queue(service, key)
    source = draft(service, key, after=parent["id"], epochs=5)
    pending = request_review(service, source)
    closed = close(service, pending)
    first = save(service, source)
    assert "after" not in first and first["revision"] == closed["revision"]
    issued = make(service, first)
    assert issued["after"] is None and issued["expires"] is None
    assert current(service, source) == closed
    assert current(service, issued)["status"] == "DRAFT"
    assert issued["template"]["changed"] == []
    approved = write(service, "approve", **approval(issued))
    assert approved["plan"]["template"] == issued["template"]
    write(service, "cancel", task=parent["id"])
    (job,) = write(service, "enqueue", **approval(issued))["tasks"]
    finished = finish(service, job)
    assert len(finished["points"]) == 5
    child = write(service, "continuation", task=job["id"], epochs=8)["plan"]
    with pytest.raises(Problem, match="TEMPLATE_SOURCE"):
        save(service, child, name="invalid")
    assert counters(service)[0] == 1
    store.verify(service.db)


def test_stale_decisions_names_and_projects_never_retarget(service):
    p1, p2 = project(service), project(service, "另一个项目")
    one, two = draft(service, p1), draft(service, p2, epochs=3)
    old = current(service, one)
    request_review(service, one)
    with pytest.raises(Problem, match="REVIEW_CHANGED"):
        write(service, "template-save", **target(old), name="stale")
    with pytest.raises(Problem, match="INPUT_CHANGED"):
        write(service, "template-save", **dict(target(old), digest="a" * 64), name="changed")
    first, second = save(service, one), save(service, two)
    assert first["id"] != second["id"] and first["name"] == second["name"]
    before = counters(service)
    with pytest.raises(Problem, match="TEMPLATE_SOURCE"):
        save(service, two, previous=first)
    with pytest.raises(Problem, match="TEMPLATE_EXISTS"):
        save(service, one)
    with pytest.raises(Problem, match="INVALID_NAME"):
        save(service, one, "../private")
    with pytest.raises(Problem, match="INVALID_REQUEST"):
        write(
            service, "template-save", **target(current(service, one)), name="a", head=first["head"]
        )
    assert catalog(service, project=p2, template=first["id"]) == dict(items=[], next=None)
    assert (
        catalog(service, project="1" * 32)
        == catalog(service, template="a" * 32)
        == dict(items=[], next=None)
    )
    assert counters(service) == before


@pytest.mark.parametrize(
    ("change", "error"),
    [
        (dict(version=True), "INVALID_REQUEST"),
        (dict(version=2), "TEMPLATE_UNKNOWN"),
        (dict(version=0), "INVALID_REQUEST"),
        (dict(head="b" * 64), "TEMPLATE_CHANGED"),
        (dict(digest="c" * 64), "TEMPLATE_CHANGED"),
        (dict(template="e" * 32), "TEMPLATE_UNKNOWN"),
        (dict(project="e" * 32), "INVALID_REQUEST"),
        (dict(after="x"), "INVALID_REQUEST"),
        (dict(continuation={}), "INVALID_REQUEST"),
        (dict(source="c" * 64), "INVALID_REQUEST"),
        (dict(seeds=[1, 1]), "INVALID_GRID"),
        (dict(rates=[]), "INVALID_GRID"),
        (dict(seeds=[-1]), "INVALID_SEED"),
        (dict(rates=[0]), "INVALID_RATE"),
        (dict(epochs=201), "INVALID_EPOCHS"),
        (dict(priority=False), "INVALID_REQUEST"),
        (dict(seeds=list(range(8)), rates=[1, 2, 3]), "INVALID_GRID"),
    ],
)
def test_override_validation_is_atomic(service, change, error):
    first = save(service, draft(service, project(service)))
    before = counters(service)
    with pytest.raises(Problem, match=error):
        make(service, first, **change)
    assert counters(service) == before


def test_versions_and_project_filter_are_applied_before_cursor(service):
    p, other = project(service), project(service, "other")
    a = draft(service, p)
    b = draft(service, p, epochs=5)
    elsewhere = draft(service, other)
    first = save(service, a)
    entries = [save(service, a, name=str(i)) for i in range(9)]
    for i in range(3):
        save(service, elsewhere, name=str(i))
    top = save(service, b, previous=first)
    before = counters(service)
    seen = []
    args = dict(project=p, limit=3)
    while True:
        page = catalog(service, **args)
        seen.extend(page["items"])
        if page["next"] is None:
            break
        args["before"] = page["next"]
    assert seen == [top, *reversed(entries)]
    first_page = catalog(service, template=first["id"], limit=1)
    older = catalog(service, template=first["id"], limit=1, before=first_page["next"])
    assert first_page["items"] == [top] and older["next"] is None
    assert older["items"][0]["digest"] == first["digest"]
    assert counters(service) == before


def test_simultaneous_append_and_replayed_application_are_serialized(service):
    p = project(service)
    original = save(service, draft(service, p))
    options = [draft(service, p, epochs=n) for n in (4, 5)]
    barrier = Barrier(2, timeout=15)

    def append(plan):
        params = target(current(service, plan))
        barrier.wait()
        try:
            return write(
                service, "template-save", **params, template=original["id"], head=original["head"]
            )["template"]
        except Problem as exc:
            return exc.code

    with ThreadPoolExecutor(max_workers=2) as workers:
        results = list(workers.map(append, options))
        assert results.count("TEMPLATE_CHANGED") == 1
        (head,) = catalog(service)["items"]
        assert head in results and head["version"] == 2
        request = dict(**select(head), request=identity.new_id())
        before = counters(service)

        def duplicate(_):
            barrier.wait()
            return operations.handle(service, "template-apply", request)

        a, b = workers.map(duplicate, range(2))
    assert a == b
    assert tuple(x - y for x, y in zip(counters(service), before, strict=True)) == (0, 1, 1, 1, 0)
    store.verify(service.db)


def test_each_capacity_boundary_keeps_reads_available(service, monkeypatch):
    monkeypatch.setattr(grid_history, "LIMIT", 2)
    monkeypatch.setattr(grid_history, "TOTAL", 3)
    monkeypatch.setattr(grid_history, "VERSIONS", 2)
    p = project(service)
    a, b = draft(service, p), draft(service, p, epochs=3)
    first = save(service, a)
    second = save(service, b, previous=first)
    with pytest.raises(Problem, match="TEMPLATE_LIMIT"):
        save(service, a, previous=second)
    another = save(service, b, name="b")
    before = counters(service)
    with pytest.raises(Problem, match="TEMPLATE_LIMIT"):
        save(service, a, previous=another)
    monkeypatch.setattr(grid_history, "TOTAL", 4)
    with pytest.raises(Problem, match="TEMPLATE_LIMIT"):
        save(service, a, name="c")
    assert catalog(service)["items"] == [another, second]
    assert counters(service) == before
    assert make(service, second)["epochs"] == 3


def test_save_rolls_back_after_event_interruption(service, monkeypatch):
    plan = draft(service, project(service))
    prior = counters(service)
    original = store.event

    def interrupt(*args, **kwargs):
        original(*args, **kwargs)
        raise OSError("synthetic interruption")

    with monkeypatch.context() as patch:
        patch.setattr(store, "event", interrupt)
        with pytest.raises(OSError):
            save(service, plan)
    assert counters(service) == prior
    assert save(service, plan)["version"] == 1


@pytest.mark.parametrize("role", ["prepare", "read", "execute", "submit"])
def test_project_scope_cannot_read_or_write_template_metadata(service, role):
    p = project(service)
    original = draft(service, p)
    row = save(service, original)
    other = make(service, row)
    write(service, "approve", **approval(other))
    view = target(current(service, other))
    actor = grant(service, p, role, **(view if role == "submit" else {}))
    before = counters(service)
    for action, args in [
        ("templates", {}),
        ("template-save", dict(**view, name="a", request=identity.new_id())),
        ("template-apply", dict(**select(row), request=identity.new_id())),
    ]:
        with pytest.raises(Problem, match="PERMISSION_DENIED"):
            operations.handle(service, action, args, actor)
    (item,) = operations.handle(service, "plans", dict(plan=other["id"]), actor)["items"]
    assert "template" not in item and item["rates"] == other["rates"]
    activity = operations.handle(service, "events", {}, actor)
    assert b"TEMPLATE_SAVED" not in encode(activity)
    assert row["id"].encode() not in encode([item, activity])
    assert counters(service) == before
    if role in ("execute", "submit"):
        request = dict(**view, request=identity.new_id())
        response = operations.handle(service, "enqueue", request, actor)
        assert operations.handle(service, "enqueue", request, actor) == response
        assert row["id"].encode() not in encode(response)
    store.verify(service.db)


@pytest.mark.parametrize(
    "damage",
    [
        "DELETE FROM grid_templates",
        "UPDATE grid_templates SET body=x'00'",
        "UPDATE grid_templates SET stamp='bad'",
        "UPDATE grid_templates SET version=2",
        "UPDATE grid_templates SET name='changed'",
        "UPDATE events SET stamp='bad' WHERE kind='TEMPLATE_SAVED'",
        "UPDATE events SET actor='other' WHERE kind='TEMPLATE_SAVED'",
        "UPDATE events SET kind='OTHER' WHERE kind='TEMPLATE_SAVED'",
    ],
)
def test_inconsistent_history_blocks_live_selection_and_backup(root, tmp_path, damage):
    with store.authority(root) as active:
        row = save(active, draft(active, project(active)))
        fresh = make(active, row)
        with active.transaction(write=True) as db:
            db.execute(damage)
        before = counters(active)
        with pytest.raises(Problem, match="TEMPLATE_DAMAGED"):
            catalog(active)
        with pytest.raises(Problem, match="TEMPLATE_DAMAGED"):
            make(active, row)
        # The next draft seals the preceding event stamp, checked before its template.
        expected = "REVIEW_DAMAGED" if "events SET stamp" in damage else "TEMPLATE_DAMAGED"
        with pytest.raises(Problem, match=expected):
            write(active, "approve", **approval(fresh))
        assert counters(active) == before
    with pytest.raises(Problem), store.authority(root):
        pytest.fail("damaged history opened")
    dest = tmp_path / "blocked.lmb"
    with pytest.raises(Problem):
        backup.export(root.home, dest)
    assert not dest.exists()


@pytest.mark.parametrize("action", ["template-apply", "template-save"])
def test_resealed_response_cannot_change_saved_identity(service, action):
    plan = draft(service, project(service))
    if action == "template-apply":
        params = select(save(service, plan))
    else:
        params = dict(**target(current(service, plan)), name="a")
    args = dict(**params, request=identity.new_id())
    operations.handle(service, action, args)
    with service.transaction(write=True) as db:
        row = db.execute("SELECT * FROM requests WHERE request=?", (args["request"],)).fetchone()
        response = decode(row["response"])
        next(iter(response.values()))["epochs"] = 200
        stamp = digest([row["actor"], row["request"], row["args_digest"], response])
        db.execute(
            "UPDATE requests SET response=?,stamp=? WHERE request=?",
            (encode(response), stamp, args["request"]),
        )
    with pytest.raises(Problem, match="TEMPLATE_DAMAGED"):
        operations.handle(service, action, args)
    with pytest.raises(Problem, match="TEMPLATE_DAMAGED"):
        store.verify(service.db)


def test_repeated_restore_preserves_pinned_variant_without_authority(root, tmp_path):
    with store.authority(root) as active:
        p = project(active)
        first = save(active, draft(active, p))
        second = save(active, draft(active, p, epochs=9), previous=first)
        old = catalog(active, template=first["id"])["items"][-1]
        fresh = make(active, old, rates=[15])
        pending = request_review(active, fresh)
        write(active, "approve", **target(pending))
        latest = save(active, fresh, previous=second)
        grant(active, p, "execute")
        rows = catalog(active, template=first["id"])
        assert rows["items"][0] == latest
    for index in (1, 2):
        before = tree(root.home)
        path = tmp_path / f"模版 {index}.lmb"
        dest = tmp_path / f"恢复 {index}"
        archive = backup.export(root.home, path)
        assert archive["counts"]["templates"] == 1 and archive["counts"]["template_versions"] == 3
        assert backup.verify(path, archive["sha256"]) == archive
        for dry in (True, False):
            outcome = backup.restore(dest, path, archive["sha256"], dry_run=dry)
            assert outcome["revoked"] == outcome["reset_approvals"] == int(index == 1)
            assert dest.exists() != dry
        assert tree(root.home) == before
        root = identity.load(dest)
        with store.authority(root) as active:
            assert counters(active)[:2] == (3, 3) and counters(active)[3:] == (0, 0)
            assert catalog(active, template=first["id"]) == rows
            (saved,) = operations.handle(active, "plans", {"plan": fresh["id"]})["items"]
            assert saved["template"] == fresh["template"]
            assert saved["template"]["head"] == second["digest"]
            assert saved["review"]["status"] != "APPROVED"
            with pytest.raises(Problem):
                write(active, "enqueue", **approval(fresh))
            assert operations.handle(active, "health", {})["mode"] == "PAUSED"
            store.verify(active.db)
