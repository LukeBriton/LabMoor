"""Review metadata is project-scoped. Requests never convey approval or operator powers."""

import pytest
from test_agent_controller import (
    AT,
    DRAFT,
    ENQUEUE,
    EXPIRES,
    GRANT,
    HIDDEN,
    PLAN,
    PROJECT,
    SOURCE,
    TASK,
    health,
    invoke,
)
from test_agent_controller import endpoint as endpoint

from labmoor.agent import contracts, controller
from labmoor.controller import REVIEW_SCHEMA, SCHEMA, SHARE_SCHEMA
from labmoor.private import Problem, encode

ASK = dict(ENQUEUE, revision=4, intent="REPLICATION")
MAX = 2**53 - 1


def review(status="REQUESTED", **changes):
    return (
        dict(
            plan=PLAN,
            project=PROJECT,
            digest=SOURCE,
            revision=5,
            at=AT,
            status=status,
            requested_at=AT if status != "DRAFT" else None,
            intent=ASK["intent"] if status != "DRAFT" else None,
            reason="SCOPE" if status in ("DECLINED", "WITHDRAWN") else None,
            expires=EXPIRES if status in ("APPROVED", "EXPIRED", "CONSUMED") else None,
            author=GRANT,
            secret=HIDDEN,
        )
        | changes
    )


def plan(status="REQUESTED", **changes):
    decision = review(status)
    return (
        dict(
            **DRAFT,
            id=PLAN,
            project=PROJECT,
            digest=SOURCE,
            source=SOURCE,
            created=AT,
            expires=decision["expires"],
            priority=5,
            after=None,
            state={"REQUESTED": "DRAFT", "EXPIRED": "APPROVED"}.get(status, status),
            review=decision,
            actor=GRANT,
            runtime=HIDDEN,
            continuation={"private": HIDDEN},
        )
        | changes
    )


def tools(role, schema):
    return {
        t["name"].removeprefix(controller.PREFIX): t for t in controller.menu(role, schema=schema)
    }


@pytest.mark.parametrize(
    "role,count", [("read", 7), ("prepare", 9), ("execute", 10), ("submit", 8)]
)
def test_current_and_previous_project_contracts_are_distinct(endpoint, role, count):
    permit = (
        {}
        if role != "submit"
        else dict(permit=dict(plan=PLAN, digest=SOURCE, approved_until=EXPIRES, approval=9))
    )
    endpoint.health = health(role=role, schema=SCHEMA, **permit)
    live = tools(role, SCHEMA)
    assert len(live) == count and list(live.values()) == controller.menu(role)
    assert controller.definitions(endpoint.home, GRANT, True) == list(live.values())
    assert len(encode(live)) < 60000
    assert ("request_review" in live) == (role in ("prepare", "execute"))
    assert set(live["plans"]["inputSchema"]["properties"]) == {
        "before",
        "limit",
        "review_state",
        "plan",
    }
    if "enqueue" in live:
        schema = live["enqueue"]["inputSchema"]
        assert contracts.matches(schema, ENQUEUE)
        assert contracts.matches(schema, dict(ENQUEUE, revision=MAX))
        assert not contracts.matches(schema, dict(ENQUEUE, revision=True))
    if "request_review" in live:
        assert not live["request_review"]["annotations"]["readOnlyHint"]
        assert not live["request_review"]["inputSchema"]["additionalProperties"]
    else:
        assert "NOT_SHARED" in str(invoke(endpoint, "request_review", ASK))
    for operator in ("approve", "review_close", "review_request", "withdraw", "decline"):
        assert "NOT_SHARED" in str(invoke(endpoint, operator, ASK))
    endpoint.health = health(role=role, schema=SHARE_SCHEMA, **permit)
    old = tools(role, SHARE_SCHEMA)
    assert controller.definitions(endpoint.home, GRANT, True) == list(old.values())
    assert "request_review" not in old
    assert set(old["plans"]["inputSchema"]["properties"]) == {"before", "limit"}
    assert "INVALID_ARGUMENTS" in str(invoke(endpoint, "plans", dict(plan=PLAN)))
    assert "NOT_SHARED" in str(invoke(endpoint, "request_review", ASK))
    if "enqueue" in old:
        assert "INVALID_ARGUMENTS" in str(invoke(endpoint, "enqueue", dict(ENQUEUE, revision=1)))
    assert {name for name, _ in endpoint.calls} == {"health"}
    endpoint.values["plans"] = dict(items=[plan()], next=None)
    old_row = invoke(endpoint, "plans")["structuredContent"]["items"][0]
    assert "review" not in old_row and old_row["state"] == "DRAFT"


def test_closed_inputs_and_old_or_malformed_protocol(endpoint):
    endpoint.health = health(schema=REVIEW_SCHEMA)
    for changes in (
        {"request": None},
        {"plan": "ABC"},
        {"digest": "bad"},
        {"revision": 0},
        {"revision": True},
        {"revision": MAX + 1},
        {"revision": 1.0},
        {"intent": HIDDEN},
        {"project": PROJECT},
        {"actor": GRANT},
        {"reason": "OTHER"},
        {"decision": "DECLINE"},
        {"path": HIDDEN},
    ):
        assert "INVALID_ARGUMENTS" in str(invoke(endpoint, "request_review", ASK | changes))
    for args in (
        {"review_state": "CLOSED"},
        {"review_state": None},
        {"plan": False},
        {"project": PROJECT},
    ):
        assert "INVALID_ARGUMENTS" in str(invoke(endpoint, "plans", args))
    for invalid in (
        None,
        True,
        SHARE_SCHEMA - 1,
        SCHEMA + 1,
        str(REVIEW_SCHEMA),
        float(REVIEW_SCHEMA),
    ):
        endpoint.health = health(schema=invalid)
        assert controller.definitions(endpoint.home, GRANT, True) == []
        assert invoke(endpoint, "request_review", ASK)["isError"]
    assert {action for action, _ in endpoint.calls} == {"health"}


@pytest.mark.parametrize(
    "status", ["DRAFT", "REQUESTED", "APPROVED", "EXPIRED", "CONSUMED", "DECLINED", "WITHDRAWN"]
)
def test_sanitized_filtered_review_is_bound_to_its_plan(endpoint, status):
    endpoint.health = health(schema=REVIEW_SCHEMA)
    endpoint.values["plans"] = dict(items=[plan(status)], next=None)
    args = dict(plan=PLAN, review_state=status)
    row = invoke(endpoint, "plans", args)["structuredContent"]["items"][0]
    assert row["review"]["status"] == status
    assert row["review"]["digest"] == row["digest"] and row["review"]["plan"] == row["id"]
    assert ("plans", dict(args, project=PROJECT)) in endpoint.calls
    assert "NOT_SHARED" in str(invoke(endpoint, "plans", dict(plan=TASK)))
    wrong = "DRAFT" if status != "DRAFT" else "REQUESTED"
    assert "NOT_SHARED" in str(invoke(endpoint, "plans", dict(review_state=wrong)))


def test_invalid_bindings_or_service_switch_never_disclose_a_completed_response(endpoint):
    endpoint.health = health(schema=REVIEW_SCHEMA)
    for bad in (
        dict(plan=TASK),
        dict(digest="0" * 64),
        dict(status="APPROVED"),
        dict(project=TASK),
        dict(revision=False),
        dict(intent=HIDDEN),
        dict(intent=None, requested_at=None),
        dict(expires=EXPIRES),
        dict(reason="DUPLICATE"),
        dict(reason=HIDDEN),
    ):
        endpoint.values["plans"] = dict(items=[plan(review=review() | bad)], next=None)
        result = invoke(endpoint, "plans")
        assert result["isError"] and TASK not in str(result) and PLAN not in str(result)
        endpoint.values["review-request"] = dict(review=review() | bad)
        result = invoke(endpoint, "request_review", ASK)
        assert result["isError"] and TASK not in str(result) and PLAN not in str(result)
    for changes in (dict(revision=ASK["revision"]), dict(intent="SWEEP")):
        endpoint.values["review-request"] = dict(review=review(**changes))
        assert "REVIEW_DAMAGED" in str(invoke(endpoint, "request_review", ASK))
    endpoint.health = [health(schema=REVIEW_SCHEMA), health(schema=SHARE_SCHEMA)]
    endpoint.values["review-request"] = dict(review=review())
    assert "GRANT_DENIED" in str(invoke(endpoint, "request_review", ASK))


def test_exact_request_forwarding_reviews_and_events_keep_frame_bound(endpoint):
    endpoint.health = health(schema=REVIEW_SCHEMA)
    endpoint.values["review-request"] = dict(review=review(), details=HIDDEN)
    result = invoke(endpoint, "request_review", ASK)["structuredContent"]["review"]
    assert ("review-request", ASK) in endpoint.calls and result["status"] == "REQUESTED"
    assert set(result) == set(controller.REVIEW["properties"])
    for code in (
        "REVIEW_CHANGED",
        "REVIEW_CLOSED",
        "REVIEW_REQUIRED",
        "REVIEW_CONFLICT",
        "REVIEW_DAMAGED",
    ):
        endpoint.values["review-request"] = Problem(code)
        assert invoke(endpoint, "request_review", ASK)["content"][0]["text"] == code
    items = []
    for i in range(20):
        key = f"{i:032x}"
        items.append(
            plan(
                id=key,
                seeds=list(range(999991, 999999)),
                rates=[999, 1000],
                after=TASK,
                review=review(plan=key, revision=MAX - i),
            )
        )
    endpoint.values["plans"] = dict(items=items, next=MAX)
    page = invoke(endpoint, "plans", dict(limit=20))["structuredContent"]
    assert len(page["items"]) == 20 and page["items"][0]["review"]["revision"] == MAX
    events = [
        dict(
            seq=i,
            at=AT,
            project=PROJECT,
            task=None,
            kind=kind,
            state=state,
            actor=GRANT,
            subject=HIDDEN,
        )
        for i, (kind, state) in enumerate(
            [
                ("REVIEW_REQUESTED", "REQUESTED"),
                ("REVIEW_DECLINED", "DECLINED"),
                ("APPROVAL_WITHDRAWN", "WITHDRAWN"),
            ],
            1,
        )
    ]
    endpoint.values["events"] = dict(items=events, next=3, more=False)
    data = invoke(endpoint, "events")["structuredContent"]["items"]
    assert [(r["kind"], r["state"]) for r in data] == [(r["kind"], r["state"]) for r in events]
