"""Several independent approved observations. All SSH and remote data here are synthetic."""

import time
from dataclasses import replace
from datetime import timedelta
from unittest.mock import patch

import pytest
from test_research_access import local_result, target
from test_workbench_http import action, auth, call, live

from labmoor import inventory, state, transport
from labmoor.execution import codec
from labmoor.private import Problem, decode, digest, encode
from labmoor.research import actions, records, survey, workspace
from labmoor.research.exposure import ref
from labmoor.workbench.service import Service


def inventory_set(home):
    first = target(home)
    nodes = [first]
    for alias in ("second", "third"):
        node = replace(first, id=alias, name=alias.title(), alias=alias, address=alias + ".invalid")
        inventory.save(home, node, node.profile)
        nodes.append(node)
    for node in nodes:
        workspace.associate(
            home,
            node.id,
            dict(root="/fixture", catalog={}, resources={}, aliases={}, environments={}),
        )
    return [ref("node", node.id) for node in nodes]


def receive(argv, payload, timeout, *, request_limit):
    if argv[-1] == survey.command():
        req = decode(payload)
        assert req["target"]["root"] == "/fixture"
        node = dict(
            uid=101,
            boot=codec.identifier(),
            machine=digest("machine"),
            python=[1, 76, 0, 1, 0o100755],
            pidfd=True,
            system=[3, 12, 0],
            arch="x86_64",
        )
        data = dict(
            at=int(time.time()),
            node=node,
            storage=dict(ok=False, error="EACCES", detail={}),
            environments={},
            resources={},
            catalog={},
        )
        raw = encode(dict(request=digest(req), data=data, error=None)) + b"\n"
        return None, transport.Capture(raw, b"", 0, "OK", sent=True)
    return local_result(argv, payload, timeout, request_limit=request_limit)


def accept(item):
    return dict(id=item["id"], digest=item["digest"])


def two_phases(app, keys, op="observe"):
    return app.handle("review-nodes", dict(operation=op, hosts=keys))


@pytest.fixture
def cluster(tmp_path):
    home = tmp_path.resolve() / "local"
    keys = inventory_set(home)
    with patch.object(transport, "_run", side_effect=receive) as remote:
        yield home, keys, remote


def test_loopback_independent_decisions_and_single_consumption(cluster):
    home, keys, remote = cluster
    selected = keys[::-1]
    with live(home) as app:
        token = auth(app)
        decision = action(app, token, "review-nodes", operation="refresh", hosts=selected)
        assert remote.call_count == 0
        assert [r["host"] for r in decision["rows"]] == selected
        assert all(r["actions"] == ["observe", "survey"] for r in decision["rows"])
        assert all(r["expires"] == decision["expires"] for r in decision["rows"])
        assert not any(value in encode(decision) for value in (b"fixture", b".invalid", b"worker"))
        result = action(app, token, "approve-nodes", **accept(decision))
        assert result == dict(rows=[dict(host=k, error=None) for k in selected])
        assert remote.call_count == 6
        assert call(
            app, body=dict(action="approve-nodes", args=accept(decision)), bearer=token
        ) == (400, dict(error="APPROVAL_CLOSED"))
        data = action(app, token, "index")
        assert all(n["state"] == "FRESH" and n["survey_fresh"] for n in data["nodes"])
    with records.transaction(home) as db:
        entries = [
            decode(row[0])["review"]
            for row in db.execute("SELECT body FROM research_decisions ORDER BY rowid")
        ]
        calls = [
            decode(row[0]) for row in db.execute("SELECT intent FROM research_calls ORDER BY rowid")
        ]
        assert len(entries) == 3 and len(calls) == 6
        assert len({c["grant"] for c in calls}) == 3
        assert (
            db.execute("SELECT count(*) FROM research_grants WHERE revoked IS NOT NULL").fetchone()[
                0
            ]
            == 3
        )
        for i, row in enumerate(entries):
            assert row["batch"] == dict(
                id=decision["id"], position=i, order=[digest(r["request"]) for r in entries]
            )
            assert [c["host"] for c in calls[2 * i : 2 * i + 2]] == [row["request"]["host"]] * 2
            assert [c["operation"] for c in calls[2 * i : 2 * i + 2]] == ["observe", "survey"]


def test_invalid_selection_and_mismatched_actions_never_reach_transport(cluster):
    home, keys, remote = cluster
    app = Service(home)
    for which in ([], keys[:1] * 2, keys + ["extra"], keys[:1] + [None], keys[0], ["unknown"]):
        with pytest.raises(Problem):
            two_phases(app, which)
    for op in ("launch", "sync", "cancel", "measure", "follow", "status", "shell", 3):
        with pytest.raises(Problem):
            two_phases(app, keys, op)
    with pytest.raises(Problem):
        app.handle("review-nodes", dict(operation="observe", hosts=keys, extra=True))
    for action_name in ("approve", "approve-nodes"):
        review = (
            two_phases(app, keys)
            if action_name == "approve"
            else app.handle("review", dict(operation="observe", params=dict(host=keys[0])))
        )
        with pytest.raises(Problem, match="APPROVAL_MISMATCH"):
            app.handle(action_name, accept(review))
    item = two_phases(app, keys)
    with pytest.raises(Problem, match="APPROVAL_CLOSED"):
        app.handle("approve-nodes", dict(accept(item), digest=digest("changed")))
    with pytest.raises(Problem, match="APPROVAL_CLOSED"):
        app.handle("approve-nodes", accept(item))
    item = two_phases(app, keys)
    app.reviews[item["id"]][0]["members"].reverse()
    with pytest.raises(Problem, match="APPROVAL_MISMATCH"):
        app.handle("approve-nodes", accept(item))
    assert remote.call_count == 0


def test_timeout_does_not_retry_or_skip_other_approved_hosts(cluster):
    home, keys, remote = cluster
    app = Service(home)
    item = two_phases(app, keys)

    def timeout(*args, **kwargs):
        if remote.call_count == 2:
            return None, transport.Capture(b"", b"", None, "SSH_TIMEOUT", sent=True)
        return receive(*args, **kwargs)

    remote.side_effect = timeout
    got = app.handle("approve-nodes", accept(item))
    assert [r["error"] for r in got["rows"]] == [None, "SSH_TIMEOUT", None]
    assert remote.call_count == 3
    states = {n["key"]: n["state"] for n in app.handle("index", {})["nodes"]}
    assert [states[k] for k in keys] == ["FRESH", "UNREACHABLE", "FRESH"]


def test_changed_host_settings_require_new_decision(cluster):
    home, keys, remote = cluster
    app = Service(home)
    item = two_phases(app, keys[:2])
    workspace.associate(
        home,
        "worker",
        dict(root="/different", catalog={}, resources={}, aliases={}, environments={}),
    )
    result = app.handle("approve-nodes", accept(item))
    assert [r["error"] for r in result["rows"]] == ["REVIEW_REQUIRED", None]
    assert remote.call_count == 1


def test_policy_checked_for_each_host_and_expiry_stops_later_reads(cluster):
    home, keys, remote = cluster
    seen = []

    def authorize(review):
        seen.append(review["request"]["host"])
        if len(seen) == 1:
            return actions.approved(review, "workbench")
        return actions.Decision(
            "private-policy",
            digest(review),
            digest("sample"),
            (state.now() + timedelta(minutes=5)).isoformat(),
        )

    app = Service(home, authorize)
    item = two_phases(app, keys)

    def after_request(*args, **kwargs):
        saved["expires"] = item["expires"]
        return receive(*args, **kwargs)

    saved = {}
    remote.side_effect = after_request
    now = codec.now
    with patch.object(codec, "now", side_effect=lambda: saved.get("expires", now())):
        result = app.handle("approve-nodes", accept(item))
    assert seen == ["worker", "second"]
    assert [r["error"] for r in result["rows"]] == ["OPERATOR_REQUIRED", None, "APPROVAL_EXPIRED"]
    assert remote.call_count == 1
