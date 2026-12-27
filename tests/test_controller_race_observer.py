"""An observation grant follows one approval even when the plan is approved twice."""

from contextlib import closing
from unittest.mock import patch

import pytest
from test_controller_decisions import project, write
from test_controller_decisions import root as root
from test_controller_decisions import service as service
from test_controller_plan_watch import complete, copy_ledger
from test_controller_racing import detail, launch
from test_controller_reviews import grant

from labmoor.controller import identity, operations, race_history, records, store, worker
from labmoor.private import Problem, digest, encode


def params(receipt, **changes):
    data = dict(
        request=identity.new_id(),
        project=receipt["project"],
        race=receipt["id"],
        digest=receipt["digest"],
        seconds=600,
        role="race",
    )
    return dict(data, **changes)


def authorize(service, receipt):
    body = params(receipt)
    result = operations.handle(service, "grant", body)
    assert result == operations.handle(service, "grant", body)
    item = result["grant"]
    assert item["role"] == "race" and item["search"] == {
        "race": receipt["id"],
        "digest": receipt["digest"],
    }
    return item["id"]


def observer(service, token, action="race-status", **args):
    return operations.handle(service, action, args, token)


def test_same_preview_is_not_a_shared_search_and_revoke_is_independent(service):
    key = project(service, "Sensitive cohort")
    first, second = launch(service, key), launch(service, key)
    assert first["digest"] == second["digest"] and first["id"] != second["id"]
    left, right = (authorize(service, receipt) for receipt in (first, second))
    another = authorize(service, first)
    before = service.db.total_changes
    view = observer(service, left)["search"]
    assert view == observer(service, another)["search"]
    assert view["search_ref"] != observer(service, right)["search"]["search_ref"]
    assert observer(service, left, "health")["search_ref"] == view["search_ref"]
    assert view["format"] == "race-observer-1" and view["goal"] is None
    assert view["evidence"] == digest({k: v for k, v in view.items() if k != "evidence"})
    assert view["state"] == "ACTIVE" and view["rounds"][0]["decision"]["outcome"] == "WAIT"
    assert service.db.total_changes == before
    assert (
        operations.handle(service, "diagnostics", {})["diagnostics"]["active_grants"]["race"] == 3
    )
    raw = detail(service, first)
    for private in (
        "Sensitive cohort",
        key,
        left,
        right,
        first["id"],
        first["digest"],
        first["plans"][0],
        raw["rounds"][0]["trials"][0]["id"],
    ):
        assert private.encode() not in encode(view)
    write(service, "revoke", grant=left)
    with pytest.raises(Problem, match="GRANT_REVOKED"):
        observer(service, left)
    assert observer(service, another)["search"] == view
    assert detail(service, second)["state"] == "ACTIVE"
    store.verify(service.db)


def test_one_private_replay_per_request_is_never_reused_between_pages(service):
    first = launch(service, project(service), epochs=[2, 3])
    token = authorize(service, first)
    args = dict(index=1, seed=2, rate=20, limit=1)
    with patch.object(race_history, "detail", wraps=race_history.detail) as replay:
        for index, (action, spec) in enumerate(
            [("health", {}), ("race-status", {}), ("race-curve", args)], 1
        ):
            observer(service, token, action, **spec)
            assert replay.call_count == index
    while task := worker.claim(service):
        complete(service, task)
    page = observer(service, token, "race-curve", **args)["curve"]
    assert page["next"] == 1
    with service.transaction(write=True) as db:
        db.execute("UPDATE race_rounds SET prior=? WHERE stage=2", ("2" * 64,))
    with pytest.raises(Problem, match="GRANT_DENIED"):
        observer(service, token, "race-curve", after=page["next"], **args)


def test_replayed_round_decisions_and_paginated_curves_match_task_history(service):
    receipt = launch(service, project(service), epochs=[3, 5], metric="val_loss")
    token = authorize(service, receipt)
    with pytest.raises(Problem, match="INVALID_REQUEST"):
        observer(service, token, "race-curve", index=2, rate=80, seed=2)
    original = {}
    while item := worker.claim(service):
        original[(item["epochs"], item["rate"], item["seed"])] = complete(service, item)
    snapshot = observer(service, token)["search"]
    assert snapshot["state"] == "COMPLETE"
    assert snapshot["used_trials"] == snapshot["max_trials"] == 6
    assert snapshot["used_work"] == snapshot["max_work"] == 22
    assert len(snapshot["rounds"]) == 2
    for stage, full in zip(snapshot["rounds"], detail(service, receipt)["rounds"], strict=True):
        assert stage["decision"] == full["decision"]
        assert stage["finished"] == stage["total"]
        for t in stage["trials"]:
            spec = dict(index=stage["index"], rate=t["rate"], seed=t["seed"])
            one = observer(service, token, "race-curve", **spec, limit=2)["curve"]
            two = observer(service, token, "race-curve", **spec, after=one["next"])["curve"]
            assert one["next"] == 2 and two["next"] is None
            evidence = original[(stage["epochs"], t["rate"], t["seed"])]
            assert t["value"] == evidence[-1]["val_loss"]
            assert one["points"] + two["points"] == [
                dict(epoch=p["epoch"], value=p["val_loss"]) for p in evidence
            ]
            assert one["search_ref"] == two["search_ref"] == snapshot["search_ref"]
    store.verify(service.db)


def test_invalid_selectors_and_other_roles_never_get_search_access(service):
    key = project(service)
    receipt = launch(service, key)
    other = project(service, "Other")
    before = service.db.total_changes
    for invalid in (
        dict(project=other),
        dict(digest="f" * 64),
        dict(race=identity.new_id()),
        dict(metric="accuracy"),
        dict(seconds=True),
        dict(seconds=59),
        dict(seconds=86401),
        dict(digest="z"),
        dict(approved_until=""),
        dict(plan=receipt["plans"][0]),
    ):
        with pytest.raises(Problem):
            operations.handle(service, "grant", params(receipt, **invalid))
    assert service.db.total_changes == before
    token = authorize(service, receipt)
    for role in ("read", "prepare", "execute", "operator"):
        other_token = grant(service, key, role) if role != "operator" else role
        with pytest.raises(Problem, match="PERMISSION_DENIED"):
            observer(service, other_token)
    for action in (
        "plans",
        "watch-status",
        "projects",
        "compare",
        "tasks",
        "race",
        "races",
        "race-start",
        "events",
        "grant",
        "race-close",
        "stop",
    ):
        with pytest.raises(Problem, match="PERMISSION_DENIED"):
            observer(service, token, action)
    for invalid in (
        dict(index=True),
        dict(rate=70),
        dict(seed=4),
        dict(limit=0),
        dict(after=1),
        dict(metric="accuracy"),
        dict(project=key),
    ):
        with pytest.raises(Problem, match="INVALID_REQUEST"):
            observer(
                service, token, "race-curve", **dict(dict(index=1, seed=2, rate=80), **invalid)
            )
    with pytest.raises(Problem, match="INVALID_REQUEST"):
        observer(service, token, project=key)
    store.verify(service.db)


@pytest.mark.parametrize("damage", ["missing", "extra", "other", "digest", "expiry", "round"])
def test_changed_scope_cannot_become_a_read_or_another_race(service, damage):
    key = project(service)
    first, second = launch(service, key), launch(service, key)
    token = authorize(service, first)
    with closing(copy_ledger(service)) as db:
        if damage == "missing":
            db.execute("DELETE FROM grant_races WHERE grant_id=?", (token,))
        elif damage == "extra":
            db.execute(
                "INSERT INTO grant_watches VALUES(?,?,?,?,?)",
                (token, first["plans"][0], "a" * 64, "f1", 700),
            )
        elif damage == "other":
            db.execute("UPDATE grant_races SET race=? WHERE grant_id=?", (second["id"], token))
        elif damage == "digest":
            db.execute("UPDATE grant_races SET digest=? WHERE grant_id=?", ("b" * 64, token))
        elif damage == "expiry":
            db.execute("UPDATE grants SET expires='2099-01-01T00:00:00+00:00' WHERE id=?", (token,))
        else:
            db.execute("UPDATE race_rounds SET prior=? WHERE race=?", ("7" * 64, first["id"]))
        for action in ("tasks", "race-status", "health"):
            with pytest.raises(Problem, match="GRANT_DENIED"):
                records.authorize(db, service, token, action)
        with pytest.raises(Problem):
            store.verify(db)
